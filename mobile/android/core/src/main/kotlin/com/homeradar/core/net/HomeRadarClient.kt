package com.homeradar.core.net

import com.homeradar.core.model.Alert
import com.homeradar.core.model.AlertResolveResult
import com.homeradar.core.model.Dashboard
import com.homeradar.core.model.Device
import com.homeradar.core.model.DevicePolicy
import com.homeradar.core.model.Health
import com.homeradar.core.model.HomeRadarJson
import com.homeradar.core.model.PairClaimResult
import com.homeradar.core.model.ProtectionStatus
import com.homeradar.core.model.Settings
import com.homeradar.core.model.Status
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import java.util.concurrent.TimeUnit

private val JSON_MEDIA_TYPE = "application/json; charset=utf-8".toMediaType()

/** POST /scan runs synchronously across the whole subnet; OkHttp's 10s default is too short. */
const val SCAN_READ_TIMEOUT_SECONDS: Long = 60

/**
 * Thin REST client for the HomeRadar appliance's FastAPI backend. Every
 * request is built through OkHttp and executed synchronously inside
 * `withContext(Dispatchers.IO)`, so callers get suspend functions without
 * this module needing a separate coroutines-okhttp dependency.
 */
class HomeRadarClient(
    private val baseUrl: String,
    private val tokenProvider: TokenProvider,
    private val httpClient: OkHttpClient = OkHttpClient(),
) {
    private fun url(path: String): String = baseUrl.trimEnd('/') + path

    internal val scanHttpClient: OkHttpClient by lazy {
        httpClient.newBuilder().readTimeout(SCAN_READ_TIMEOUT_SECONDS, TimeUnit.SECONDS).build()
    }

    /** The single attach-point for auth on every outgoing request. */
    private fun Request.Builder.attachAuth(): Request.Builder {
        tokenProvider.currentToken()?.takeIf { it.isNotBlank() }?.let {
            header(AUTH_HEADER_NAME, it)
        }
        return this
    }

    /**
     * Builds the authenticated WebSocket upgrade request. The token is carried
     * in the same header as REST requests so it never appears in URLs or logs.
     */
    internal fun webSocketRequest(path: String = "/ws"): Request =
        Request.Builder()
            .url(buildWsUrl(baseUrl, path))
            .attachAuth()
            .build()

    private suspend fun execute(request: Request, client: OkHttpClient = httpClient): Response =
        withContext(Dispatchers.IO) { client.newCall(request).execute() }

    private suspend fun executeForBody(request: Request, client: OkHttpClient = httpClient): String {
        execute(request, client).use { response ->
            val body = response.body?.string().orEmpty()
            if (!response.isSuccessful) {
                throw HomeRadarApiException(response.code, body)
            }
            return body
        }
    }

    suspend fun getStatus(): Status {
        val request = Request.Builder().url(url("/status")).attachAuth().build()
        return HomeRadarJson.decodeFromString(executeForBody(request))
    }

    suspend fun getDashboard(): Dashboard {
        val request = Request.Builder().url(url("/dashboard")).attachAuth().build()
        return HomeRadarJson.decodeFromString(executeForBody(request))
    }

    suspend fun getDevices(): List<Device> {
        val request = Request.Builder().url(url("/devices")).attachAuth().build()
        return HomeRadarJson.decodeFromString(executeForBody(request))
    }

    suspend fun patchDeviceAuthorization(id: Int, state: Int): Device {
        val payload = buildJsonObject { put("state", state) }
        val body = HomeRadarJson.encodeToString(payload).toRequestBody(JSON_MEDIA_TYPE)
        val request = Request.Builder()
            .url(url("/devices/$id/authorization"))
            .patch(body)
            .attachAuth()
            .build()
        return HomeRadarJson.decodeFromString(executeForBody(request))
    }

    suspend fun getAlerts(unresolvedOnly: Boolean = false): List<Alert> {
        val request = Request.Builder()
            .url(url("/alerts?unresolved_only=$unresolvedOnly"))
            .attachAuth()
            .build()
        return HomeRadarJson.decodeFromString(executeForBody(request))
    }

    suspend fun patchAlertResolved(id: Int, resolved: Boolean = true): AlertResolveResult {
        val payload = buildJsonObject { put("resolved", resolved) }
        val body = HomeRadarJson.encodeToString(payload).toRequestBody(JSON_MEDIA_TYPE)
        val request = Request.Builder()
            .url(url("/alerts/$id"))
            .patch(body)
            .attachAuth()
            .build()
        return HomeRadarJson.decodeFromString(executeForBody(request))
    }

    /** GET /health: appliance health card on the Overview. */
    suspend fun getHealth(): Health {
        val request = Request.Builder().url(url("/health")).attachAuth().build()
        return HomeRadarJson.decodeFromString(executeForBody(request))
    }

    /** GET /protection/status: the Protection card on the Overview. Older appliances answer 404. */
    suspend fun getProtectionStatus(): ProtectionStatus {
        val request = Request.Builder().url(url("/protection/status")).attachAuth().build()
        return HomeRadarJson.decodeFromString(executeForBody(request))
    }

    suspend fun getDevicePolicy(id: Int): DevicePolicy {
        val request = Request.Builder().url(url("/devices/$id/policy")).attachAuth().build()
        return HomeRadarJson.decodeFromString(executeForBody(request))
    }

    /** PUT /devices/{id}/policy replaces the whole policy, so callers pass back what they read. */
    suspend fun putDevicePolicy(id: Int, policy: DevicePolicy): DevicePolicy {
        val payload = buildJsonObject {
            put("internet_enabled", policy.internet_enabled)
            put("block_start", policy.block_start?.let { JsonPrimitive(it) } ?: JsonNull)
            put("block_end", policy.block_end?.let { JsonPrimitive(it) } ?: JsonNull)
            put("blocked_domains", JsonArray(policy.blocked_domains.map { JsonPrimitive(it) }))
            put("allowed_domains", JsonArray(policy.allowed_domains.map { JsonPrimitive(it) }))
        }
        val body = HomeRadarJson.encodeToString(payload).toRequestBody(JSON_MEDIA_TYPE)
        val request = Request.Builder().url(url("/devices/$id/policy")).put(body).attachAuth().build()
        return HomeRadarJson.decodeFromString(executeForBody(request))
    }

    suspend fun getSettings(): Settings {
        val request = Request.Builder().url(url("/settings")).attachAuth().build()
        return HomeRadarJson.decodeFromString(executeForBody(request))
    }

    /**
     * Partial update of appliance settings. Keys map 1:1 onto the backend's
     * `SettingsUpdate` Pydantic model field names; omit a key to leave that
     * field unchanged. Supported value types: String, Boolean, Int, Double,
     * Long, or null.
     */
    suspend fun patchSettings(update: Map<String, Any?>): Settings {
        val payload = buildJsonObject {
            update.forEach { (key, value) -> put(key, value.toJsonPrimitiveOrNull()) }
        }
        val body = HomeRadarJson.encodeToString(payload).toRequestBody(JSON_MEDIA_TYPE)
        val request = Request.Builder()
            .url(url("/settings"))
            .patch(body)
            .attachAuth()
            .build()
        return HomeRadarJson.decodeFromString(executeForBody(request))
    }

    suspend fun postScan(): JsonElement {
        val body = "".toRequestBody(null)
        val request = Request.Builder()
            .url(url("/scan"))
            .post(body)
            .attachAuth()
            .build()
        return HomeRadarJson.parseToJsonElement(executeForBody(request, scanHttpClient))
    }

    suspend fun claimPairingCode(code: String): PairClaimResult {
        val payload = buildJsonObject { put("code", code) }
        val body = HomeRadarJson.encodeToString(payload).toRequestBody(JSON_MEDIA_TYPE)
        val request = Request.Builder()
            .url(url("/pair/claim"))
            .post(body)
            .attachAuth()
            .build()
        return HomeRadarJson.decodeFromString(executeForBody(request))
    }
}

private fun Any?.toJsonPrimitiveOrNull(): JsonElement = when (this) {
    null -> JsonNull
    is JsonElement -> this
    is String -> JsonPrimitive(this)
    is Boolean -> JsonPrimitive(this)
    is Int -> JsonPrimitive(this)
    is Long -> JsonPrimitive(this)
    is Double -> JsonPrimitive(this)
    else -> JsonPrimitive(this.toString())
}

/** Thrown when the appliance returns a non-2xx response. */
class HomeRadarApiException(val code: Int, val bodyText: String) :
    Exception("HomeRadar API error $code: $bodyText")

/** True when the appliance rejected this phone's pairing token (it was revoked or never valid). */
val Throwable.isUnauthorized: Boolean
    get() = this is HomeRadarApiException && code == 401

/** True when the appliance has no such route or item (e.g. an older appliance without a newer endpoint). */
val Throwable.isNotFound: Boolean
    get() = this is HomeRadarApiException && code == 404
