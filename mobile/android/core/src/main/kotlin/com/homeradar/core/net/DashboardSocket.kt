package com.homeradar.core.net

import com.homeradar.core.model.DecodeLog
import com.homeradar.core.model.HomeRadarJson
import com.homeradar.core.model.SnapshotMessage
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.serialization.decodeFromString
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import java.util.concurrent.TimeUnit

/** Pure exponential backoff schedule for websocket reconnect attempts. */
const val INITIAL_BACKOFF_MILLIS: Long = 2_500
const val MAX_BACKOFF_MILLIS: Long = 15_000

fun nextBackoffMillis(previousMillis: Long): Long {
    if (previousMillis < INITIAL_BACKOFF_MILLIS) return INITIAL_BACKOFF_MILLIS
    val doubled = previousMillis * 2
    return if (doubled > MAX_BACKOFF_MILLIS) MAX_BACKOFF_MILLIS else doubled
}

/** The appliance pushes a frame about every 3 s; this long without one means the link is dead. */
const val STALE_FRAME_THRESHOLD_MILLIS: Long = 10_000

/** OkHttp pings keep half-open connections from lingering (MOB-15). */
const val SOCKET_PING_INTERVAL_SECONDS: Long = 10

/** Pure staleness check used by the watchdog loop. */
fun isFrameStale(
    lastActivityMillis: Long,
    nowMillis: Long,
    thresholdMillis: Long = STALE_FRAME_THRESHOLD_MILLIS,
): Boolean = nowMillis - lastActivityMillis > thresholdMillis

fun newSocketHttpClient(): OkHttpClient =
    OkHttpClient.Builder().pingInterval(SOCKET_PING_INTERVAL_SECONDS, TimeUnit.SECONDS).build()

/** Close code the appliance sends when this phone's pairing token is missing or revoked. */
const val TOKEN_REJECTED_CLOSE_CODE: Int = 4401

/** Why one websocket connection ended or failed to open. */
data class SocketDisconnect(val closeCode: Int? = null, val httpStatus: Int? = null) {
    /** The appliance definitively rejected this phone's pairing token. */
    val tokenRejected: Boolean
        get() = closeCode == TOKEN_REJECTED_CLOSE_CODE || httpStatus == 401

    /**
     * The upgrade was refused before the socket opened. The appliance rejects a
     * bad token by closing with 4401 before accepting, which surfaces here as
     * HTTP 403, so callers should confirm over REST before unpairing.
     */
    val handshakeRefused: Boolean
        get() = httpStatus == 403
}

/** Build the real dashboard WebSocket path without embedding credentials. */
fun buildWsUrl(baseUrl: String, path: String = "/ws"): String =
    baseUrl.trimEnd('/') + path

/**
 * Listens to dashboard snapshots. The pairing token is attached as a WebSocket
 * upgrade header so it never appears in URLs, access logs, or crash reports.
 */
class DashboardSocket(
    private val baseUrl: String,
    private val tokenProvider: TokenProvider,
    private val httpClient: OkHttpClient = newSocketHttpClient(),
    private val clock: () -> Long = System::currentTimeMillis,
) : WebSocketListener() {

    private val _snapshots = MutableStateFlow<SnapshotMessage?>(null)
    val snapshots: StateFlow<SnapshotMessage?> = _snapshots.asStateFlow()

    private val _connected = MutableStateFlow(false)
    val connected: StateFlow<Boolean> = _connected.asStateFlow()

    /** Time the socket last opened or received any frame; drives the staleness watchdog. */
    private val _lastActivityMillis = MutableStateFlow<Long?>(null)
    val lastActivityMillis: StateFlow<Long?> = _lastActivityMillis.asStateFlow()

    /** Time the last decodable snapshot arrived; null until one has. */
    private val _lastFrameMillis = MutableStateFlow<Long?>(null)
    val lastFrameMillis: StateFlow<Long?> = _lastFrameMillis.asStateFlow()

    // A StateFlow can't signal a failed reconnect (false -> false isn't an emission),
    // so every lost or refused connection is also emitted here.
    private val _disconnects = MutableSharedFlow<SocketDisconnect>(
        extraBufferCapacity = 4,
        onBufferOverflow = BufferOverflow.DROP_OLDEST,
    )
    val disconnects: SharedFlow<SocketDisconnect> = _disconnects.asSharedFlow()

    private var webSocket: WebSocket? = null

    @Volatile
    private var closedByClient = false

    /** Bumped on every connect/recycle/close so late callbacks from an abandoned socket are ignored. */
    @Volatile
    private var generation = 0

    /** Drops the current connection without reporting a disconnect and opens a fresh one. */
    fun recycle(path: String = "/ws") {
        _connected.value = false
        connect(path)
    }

    /** Opens a connection, abandoning any previous one (its late callbacks are ignored). */
    fun connect(path: String = "/ws") {
        closedByClient = false
        val myGeneration = ++generation
        webSocket?.cancel()
        val outer = this
        val request = Request.Builder().url(buildWsUrl(baseUrl, path)).apply {
            tokenProvider.currentToken()?.takeIf { it.isNotBlank() }?.let {
                header(AUTH_HEADER_NAME, it)
            }
        }.build()
        webSocket = httpClient.newWebSocket(
            request,
            object : WebSocketListener() {
                override fun onOpen(webSocket: WebSocket, response: Response) {
                    if (myGeneration == generation) outer.onOpen(webSocket, response)
                }

                override fun onMessage(webSocket: WebSocket, text: String) {
                    if (myGeneration == generation) outer.onMessage(webSocket, text)
                }

                override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                    if (myGeneration == generation) outer.onClosing(webSocket, code, reason)
                }

                override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                    if (myGeneration == generation) outer.onClosed(webSocket, code, reason)
                }

                override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                    if (myGeneration == generation) outer.onFailure(webSocket, t, response)
                }
            },
        )
    }

    fun close() {
        closedByClient = true
        generation++
        webSocket?.close(NORMAL_CLOSURE_CODE, null)
        webSocket = null
        _connected.value = false
    }

    override fun onOpen(webSocket: WebSocket, response: Response) {
        _lastActivityMillis.value = clock()
        _connected.value = true
    }

    override fun onMessage(webSocket: WebSocket, text: String) {
        // Any frame proves the link is alive, even one we can't decode.
        val now = clock()
        _lastActivityMillis.value = now
        try {
            _snapshots.value = HomeRadarJson.decodeFromString<SnapshotMessage>(text)
            _lastFrameMillis.value = now
        } catch (e: Exception) {
            DecodeLog.dropped("snapshot frame", e.message?.take(120))
        }
    }

    override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
        // Complete a server-initiated close (e.g. 4401 token revoked) so onClosed fires.
        webSocket.close(NORMAL_CLOSURE_CODE, null)
    }

    override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
        _connected.value = false
        if (!closedByClient) _disconnects.tryEmit(SocketDisconnect(closeCode = code))
    }

    override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
        _connected.value = false
        if (!closedByClient) _disconnects.tryEmit(SocketDisconnect(httpStatus = response?.code))
    }

    private companion object {
        const val NORMAL_CLOSURE_CODE = 1000
    }
}
