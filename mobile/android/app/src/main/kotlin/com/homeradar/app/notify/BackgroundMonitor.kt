package com.homeradar.app.notify

import android.content.Context
import android.util.Log
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.homeradar.app.connect.ConnectionStore
import com.homeradar.app.connect.PhonePrefs
import com.homeradar.core.net.HomeRadarClient
import com.homeradar.core.net.normalizeApplianceAddress
import com.homeradar.core.state.AlertCatchUp
import kotlinx.coroutines.flow.firstOrNull
import java.util.concurrent.TimeUnit

/** Schedules (or cancels) the opt-in background poll. WorkManager's minimum period is 15 minutes. */
object BackgroundMonitor {
    private const val UNIQUE_NAME = "homeradar_alert_poll"

    fun apply(context: Context, enabled: Boolean) {
        val workManager = WorkManager.getInstance(context.applicationContext)
        if (!enabled) {
            workManager.cancelUniqueWork(UNIQUE_NAME)
            return
        }
        val request = PeriodicWorkRequestBuilder<AlertPollWorker>(15, TimeUnit.MINUTES)
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .build()
        workManager.enqueueUniquePeriodicWork(UNIQUE_NAME, ExistingPeriodicWorkPolicy.KEEP, request)
    }
}

/**
 * Polls `GET /alerts?unresolved_only=true`, diffs against the persisted per-appliance last-seen
 * id, and posts notifications for anything newer. The very first poll for an address only seeds.
 */
class AlertPollWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {

    override suspend fun doWork(): Result {
        val prefs = PhonePrefs(applicationContext)
        if (!prefs.backgroundMonitoringEnabledNow()) return Result.success()

        val store = ConnectionStore(applicationContext)
        val address = store.addressFlow.firstOrNull()
        if (address.isNullOrBlank()) return Result.success()
        store.warmUp()
        if (store.currentToken().isNullOrBlank()) return Result.success()

        return try {
            val baseUrl = normalizeApplianceAddress(address)
            val alerts = HomeRadarClient(baseUrl, store).getAlerts(unresolvedOnly = true)
            val fresh = AlertCatchUp(prefs).process(baseUrl, alerts)
            AlertNotifier.notifyNewAlerts(applicationContext, fresh, prefs.notificationsEnabledNow())
            Result.success()
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (e: Exception) {
            // Unreachable appliance or a 401: nothing to do until the next period.
            Log.i("AlertPollWorker", "poll skipped: ${e.javaClass.simpleName}")
            Result.success()
        }
    }
}
