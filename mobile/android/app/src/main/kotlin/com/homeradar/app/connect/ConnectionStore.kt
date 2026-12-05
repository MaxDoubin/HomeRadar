package com.homeradar.app.connect

import android.content.Context
import android.content.SharedPreferences
import android.util.Log
import androidx.datastore.preferences.core.booleanPreferencesKey
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.intPreferencesKey
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import com.homeradar.core.net.TokenProvider
import com.homeradar.core.state.SeenAlertStore
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.withContext
import java.security.KeyStore

internal val Context.connectionDataStore by preferencesDataStore(name = "homeradar_connection")
private val ADDRESS_KEY = stringPreferencesKey("appliance_address")

private const val ENCRYPTED_PREFS_FILE_NAME = "homeradar_secure_prefs"
private const val TOKEN_KEY = "pairing_token"
private const val TAG = "ConnectionStore"

/**
 * Owns the persisted pairing state:
 *  - the plain appliance address ("homeradar.local:8000"), in DataStore Preferences
 *  - the secret pairing token, in an EncryptedSharedPreferences file
 *
 * Creating EncryptedSharedPreferences touches the Android Keystore, which can be slow and can
 * fail permanently (restore onto another device, OS update, biometric reset). So creation is
 * guarded: on failure the prefs file and master key are deleted and the phone is treated as
 * unpaired (MOB-09). Call [warmUp] from a background dispatcher before the first read.
 */
class ConnectionStore(context: Context) : TokenProvider {

    private val appContext = context.applicationContext

    private val securePrefs: SharedPreferences? by lazy { createSecurePrefs() }

    private fun createSecurePrefs(): SharedPreferences? {
        repeat(2) { attempt ->
            try {
                val masterKey = MasterKey.Builder(appContext)
                    .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
                    .build()
                return EncryptedSharedPreferences.create(
                    appContext,
                    ENCRYPTED_PREFS_FILE_NAME,
                    masterKey,
                    EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
                    EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
                )
            } catch (e: Exception) {
                // GeneralSecurityException / IOException are the documented ones; Keystore also
                // throws assorted runtime exceptions. Wipe and retry once, then give up.
                Log.w(TAG, "Secure storage unusable (attempt ${attempt + 1}); resetting", e)
                resetSecureStorage()
            }
        }
        return null
    }

    /** True when secure storage had to be wiped; the UI then explains why pairing is needed again. */
    @Volatile
    var storageWasReset: Boolean = false
        private set

    private fun resetSecureStorage() {
        storageWasReset = true
        runCatching { appContext.deleteSharedPreferences(ENCRYPTED_PREFS_FILE_NAME) }
        runCatching {
            KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
                .deleteEntry(MasterKey.DEFAULT_MASTER_KEY_ALIAS)
        }
    }

    /** Opens secure storage off the main thread. */
    suspend fun warmUp() {
        withContext(Dispatchers.IO) { securePrefs }
    }

    /** Blocking Keystore-backed read; always call from a background thread (OkHttp's are). */
    override fun currentToken(): String? = try {
        securePrefs?.getString(TOKEN_KEY, null)
    } catch (e: Exception) {
        // An invalidated Keystore key surfaces on read, not on create: treat as unpaired.
        Log.w(TAG, "Token unreadable; treating phone as unpaired", e)
        null
    }

    suspend fun saveToken(token: String) = withContext(Dispatchers.IO) {
        securePrefs?.edit()?.putString(TOKEN_KEY, token)?.commit()
        Unit
    }

    suspend fun clearToken() = withContext(Dispatchers.IO) {
        securePrefs?.edit()?.remove(TOKEN_KEY)?.commit()
        Unit
    }

    /** Emits the saved address (or null if never set) every time it changes. */
    val addressFlow: Flow<String?> =
        appContext.connectionDataStore.data.map { prefs -> prefs[ADDRESS_KEY] }.distinctUntilChanged()

    suspend fun saveAddress(address: String) {
        appContext.connectionDataStore.edit { prefs -> prefs[ADDRESS_KEY] = address }
    }

    suspend fun clearAddress() {
        appContext.connectionDataStore.edit { prefs -> prefs.remove(ADDRESS_KEY) }
    }
}

/**
 * Per-phone preferences (never the appliance-wide `notifications_enabled`) plus the persisted
 * last-seen alert id per appliance address.
 */
class PhonePrefs(context: Context) : SeenAlertStore {

    private val store = context.applicationContext.connectionDataStore

    val notificationsEnabled: Flow<Boolean> = store.data.map { it[NOTIFICATIONS_KEY] ?: true }
    val backgroundMonitoringEnabled: Flow<Boolean> = store.data.map { it[BACKGROUND_KEY] ?: false }

    suspend fun notificationsEnabledNow(): Boolean = notificationsEnabled.first()
    suspend fun backgroundMonitoringEnabledNow(): Boolean = backgroundMonitoringEnabled.first()

    suspend fun setNotificationsEnabled(enabled: Boolean) {
        store.edit { it[NOTIFICATIONS_KEY] = enabled }
    }

    suspend fun setBackgroundMonitoringEnabled(enabled: Boolean) {
        store.edit { it[BACKGROUND_KEY] = enabled }
    }

    override suspend fun lastSeenId(address: String): Int? = store.data.first()[seenKey(address)]

    override suspend fun saveLastSeenId(address: String, id: Int) {
        store.edit { it[seenKey(address)] = id }
    }

    override suspend fun reset(address: String) {
        store.edit { it.remove(seenKey(address)) }
    }

    private fun seenKey(address: String) = intPreferencesKey("last_seen_alert_" + address.trim().lowercase())

    private companion object {
        val NOTIFICATIONS_KEY = booleanPreferencesKey("phone_notifications_enabled")
        val BACKGROUND_KEY = booleanPreferencesKey("phone_background_monitoring_enabled")
    }
}
