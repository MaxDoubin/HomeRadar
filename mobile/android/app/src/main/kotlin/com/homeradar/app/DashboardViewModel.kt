package com.homeradar.app

import android.app.Application
import android.net.ConnectivityManager
import android.net.Network
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.ProcessLifecycleOwner
import androidx.lifecycle.viewModelScope
import com.homeradar.app.connect.ConnectionStore
import com.homeradar.app.connect.PhonePrefs
import com.homeradar.app.notify.AlertNotifier
import com.homeradar.core.model.Alert
import com.homeradar.core.model.Dashboard
import com.homeradar.core.model.Device
import com.homeradar.core.model.DevicePolicy
import com.homeradar.core.model.Health
import com.homeradar.core.model.ProtectionStatus
import com.homeradar.core.model.ServerGrade
import com.homeradar.core.model.SnapshotMessage
import com.homeradar.core.model.parseServerGrade
import com.homeradar.core.net.DashboardSocket
import com.homeradar.core.net.ErrorContext
import com.homeradar.core.net.HomeRadarApiException
import com.homeradar.core.net.HomeRadarClient
import com.homeradar.core.net.friendlyErrorMessage
import com.homeradar.core.net.isFrameStale
import com.homeradar.core.net.isNotFound
import com.homeradar.core.net.isUnauthorized
import com.homeradar.core.net.nextBackoffMillis
import com.homeradar.core.net.normalizeApplianceAddress
import com.homeradar.core.state.AlertCatchUp
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.firstOrNull
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** Whether the app has a saved appliance address + pairing token yet. */
sealed interface ConnectionState {
    data object Loading : ConnectionState
    data object NotConnected : ConnectionState
    data class Connected(val baseUrl: String) : ConnectionState
}

/** How far along the first load is; the Overview never shows a score before data exists. */
enum class LoadPhase { CONNECTING, READY, UNREACHABLE }

/** A one-shot message for the snackbar, optionally with an Undo that restores a device's authorization. */
data class UiMessage(val text: String, val undoDeviceId: Int? = null, val undoState: Int? = null)

/** Everything the Overview/Devices/Alerts tabs read. */
data class DashboardUiState(
    val phase: LoadPhase = LoadPhase.CONNECTING,
    val deviceCount: Int = 0,
    val openAlertCount: Int = 0,
    /** Null means unknown (no data yet), never 0. */
    val securityScore: Int? = null,
    val serverGrade: ServerGrade? = null,
    val threatsBlocked: Int? = null,
    val trackersBlocked: Int? = null,
    val devices: List<Device> = emptyList(),
    val alerts: List<Alert> = emptyList(),
    val socketConnected: Boolean = false,
    /** Wall-clock time of the last data (frame or REST) we received. */
    val lastUpdatedMillis: Long? = null,
    val health: Health? = null,
    /** Null hides the Protection card (not loaded yet, or the appliance is too old to have it). */
    val protection: ProtectionStatus? = null,
    val applianceAddress: String? = null,
    /** Friendly text for why the appliance can't be reached, while [phase] is UNREACHABLE. */
    val unreachableReason: String? = null,
    /** Device IDs with an authorization change in flight, for a per-row spinner. */
    val updatingDeviceIds: Set<Int> = emptySet(),
    /** Alert IDs currently being resolved, for a per-row spinner. */
    val resolvingAlertIds: Set<Int> = emptySet(),
    /** Policies loaded on demand when a device row is expanded. */
    val policies: Map<Int, DevicePolicy> = emptyMap(),
    /** False once the appliance answered 404 for the policy route (old appliance): hide Pause. */
    val policySupported: Boolean = true,
)

/**
 * Owns the one shared [HomeRadarClient] + [DashboardSocket] for the whole app. Live data comes
 * from the websocket; REST primes the UI on connect/resume, and also does the alert catch-up
 * that powers notifications. Writes (block/trust/resolve/pause) are one-off REST calls.
 */
class DashboardViewModel(application: Application) : AndroidViewModel(application) {

    private val connectionStore = ConnectionStore(application)
    private val phonePrefs = PhonePrefs(application)
    private val alertCatchUp = AlertCatchUp(phonePrefs)

    private var client: HomeRadarClient? = null
    private var socket: DashboardSocket? = null
    private var reconnectJob: Job? = null
    private var primeJob: Job? = null

    /** The last address we know is paired, kept even while the socket is torn down while backgrounded. */
    private var lastBaseUrl: String? = null

    private val _connectionState = MutableStateFlow<ConnectionState>(ConnectionState.Loading)
    val connectionState: StateFlow<ConnectionState> = _connectionState.asStateFlow()

    private val _uiState = MutableStateFlow(DashboardUiState())
    val uiState: StateFlow<DashboardUiState> = _uiState.asStateFlow()

    /** Shown on the pairing screen after the appliance revoked this phone's token. */
    private val _pairingNotice = MutableStateFlow<String?>(null)
    val pairingNotice: StateFlow<String?> = _pairingNotice.asStateFlow()

    private val _events = MutableSharedFlow<UiMessage>(extraBufferCapacity = 4)
    val events: SharedFlow<UiMessage> = _events.asSharedFlow()

    /** Per-phone prefs for Settings. */
    val prefs: PhonePrefs get() = phonePrefs

    private val connectivityManager =
        application.getSystemService(ConnectivityManager::class.java)
    private var networkCallback: ConnectivityManager.NetworkCallback? = null

    private val processLifecycleObserver = object : DefaultLifecycleObserver {
        override fun onStart(owner: LifecycleOwner) {
            // Foregrounded again: reopen the socket, re-prime, and catch up on alerts we missed.
            lastBaseUrl?.let { baseUrl ->
                if (socket == null) startSocket(baseUrl)
                prime()
            }
        }

        override fun onStop(owner: LifecycleOwner) {
            // Backgrounded: stop pinging the appliance; the opt-in WorkManager poll takes over.
            teardownSocket()
        }
    }

    init {
        ProcessLifecycleOwner.get().lifecycle.addObserver(processLifecycleObserver)
        viewModelScope.launch {
            connectionStore.addressFlow.collect { address -> refreshConnectionState(address) }
        }
    }

    /** Call after `ConnectScreen` finishes pairing (address+token are both now saved). */
    fun refresh() {
        _pairingNotice.value = null
        viewModelScope.launch {
            refreshConnectionState(connectionStore.addressFlow.firstOrNull())
        }
    }

    /** The shared client for one-off REST calls (Settings screen, "scan network" action). */
    fun requireClient(): HomeRadarClient =
        client ?: error("requireClient() called before a connection was established")

    fun errorText(error: Throwable, context: ErrorContext = ErrorContext.GENERAL): String =
        friendlyErrorMessage(error, context)

    private fun emit(message: UiMessage) {
        _events.tryEmit(message)
    }

    /** Retry from the "Can't reach your appliance" state. */
    fun retry() {
        val baseUrl = lastBaseUrl ?: return
        _uiState.value = _uiState.value.copy(phase = if (_uiState.value.lastUpdatedMillis == null) LoadPhase.CONNECTING else LoadPhase.READY)
        if (socket == null) startSocket(baseUrl) else socket?.recycle()
        prime()
    }

    /**
     * Fetch REST /dashboard (primes the UI before the first websocket frame), the full unresolved
     * alert list (for catch-up notifications), /health and /protection/status. Safe to call repeatedly.
     */
    private fun prime() {
        val homeRadarClient = client ?: return
        val baseUrl = lastBaseUrl ?: return
        primeJob?.cancel()
        primeJob = viewModelScope.launch {
            try {
                applyDashboard(homeRadarClient.getDashboard())
            } catch (e: Exception) {
                if (e.isUnauthorized) return@launch handleUnpaired()
                if (_uiState.value.lastUpdatedMillis == null) {
                    _uiState.value = _uiState.value.copy(
                        phase = LoadPhase.UNREACHABLE,
                        unreachableReason = friendlyErrorMessage(e),
                    )
                }
            }
            try {
                val unresolved = homeRadarClient.getAlerts(unresolvedOnly = true)
                notifyFresh(alertCatchUp.process(baseUrl, unresolved))
            } catch (e: Exception) {
                if (e.isUnauthorized) return@launch handleUnpaired()
            }
            try {
                _uiState.value = _uiState.value.copy(health = homeRadarClient.getHealth())
            } catch (e: Exception) {
                // /health is optional on older appliances: just hide the card.
                _uiState.value = _uiState.value.copy(health = null)
            }
            try {
                _uiState.value = _uiState.value.copy(protection = homeRadarClient.getProtectionStatus())
            } catch (e: Exception) {
                if (e.isUnauthorized) return@launch handleUnpaired()
                // Older appliances have no /protection/status (404): hide the card. Any other
                // failure keeps what we last showed rather than flickering it away.
                if (e.isNotFound) _uiState.value = _uiState.value.copy(protection = null)
            }
        }
    }

    private fun applyDashboard(dashboard: Dashboard) {
        val s = dashboard.status
        _uiState.value = _uiState.value.copy(
            phase = LoadPhase.READY,
            deviceCount = s.device_count,
            openAlertCount = s.open_alert_count,
            securityScore = s.security_score,
            serverGrade = parseServerGrade(s.grade),
            threatsBlocked = s.threats_blocked,
            trackersBlocked = s.trackers_blocked,
            devices = dashboard.devices,
            alerts = dashboard.alerts,
            lastUpdatedMillis = System.currentTimeMillis(),
            unreachableReason = null,
        )
    }

    private suspend fun notifyFresh(fresh: List<Alert>) {
        if (fresh.isEmpty()) return
        AlertNotifier.notifyNewAlerts(getApplication(), fresh, phonePrefs.notificationsEnabledNow())
    }

    /**
     * Set a device's authorization (0=pending, 1=trusted, 2=blocked). Reports failures in plain
     * English; [undoable] adds an Undo that restores the previous state.
     */
    fun setDeviceAuthorization(deviceId: Int, state: Int, undoable: Boolean = false) {
        val homeRadarClient = client ?: return
        if (deviceId in _uiState.value.updatingDeviceIds) return
        val before = _uiState.value.devices.firstOrNull { it.id == deviceId }
        _uiState.value = _uiState.value.copy(updatingDeviceIds = _uiState.value.updatingDeviceIds + deviceId)
        viewModelScope.launch {
            try {
                val updated = homeRadarClient.patchDeviceAuthorization(deviceId, state)
                _uiState.value = _uiState.value.copy(
                    devices = _uiState.value.devices.map { if (it.id == deviceId) updated else it },
                )
                if (undoable && before != null) {
                    val verb = if (state == 2) "Blocked" else "Updated"
                    emit(UiMessage("$verb ${com.homeradar.core.insights.deviceName(before)}", deviceId, before.is_authorized))
                }
            } catch (e: Exception) {
                onApiError(e)
                emit(UiMessage(friendlyErrorMessage(e)))
            } finally {
                _uiState.value = _uiState.value.copy(updatingDeviceIds = _uiState.value.updatingDeviceIds - deviceId)
            }
        }
    }

    /** Resolve (or unresolve) an alert. */
    fun setAlertResolved(alertId: Int, resolved: Boolean = true) {
        val homeRadarClient = client ?: return
        if (alertId in _uiState.value.resolvingAlertIds) return
        _uiState.value = _uiState.value.copy(resolvingAlertIds = _uiState.value.resolvingAlertIds + alertId)
        viewModelScope.launch {
            try {
                val result = homeRadarClient.patchAlertResolved(alertId, resolved)
                _uiState.value = _uiState.value.copy(
                    alerts = _uiState.value.alerts.map {
                        if (it.id == alertId) it.copy(is_resolved = if (result.is_resolved) 1 else 0) else it
                    },
                )
            } catch (e: Exception) {
                onApiError(e)
                emit(UiMessage(friendlyErrorMessage(e)))
            } finally {
                _uiState.value = _uiState.value.copy(resolvingAlertIds = _uiState.value.resolvingAlertIds - alertId)
            }
        }
    }

    /** Load a device's internet policy (for the Pause button). A 404 means this appliance can't do it. */
    fun loadPolicy(deviceId: Int) {
        val homeRadarClient = client ?: return
        viewModelScope.launch {
            try {
                val policy = homeRadarClient.getDevicePolicy(deviceId)
                _uiState.value = _uiState.value.copy(policies = _uiState.value.policies + (deviceId to policy))
            } catch (e: Exception) {
                onApiError(e)
                if (e is HomeRadarApiException && e.code == 404 &&
                    com.homeradar.core.net.parseApiDetail(e.bodyText) == "Not Found") {
                    // FastAPI's own "Not Found" means the route is missing (a real device 404 says "Device not found").
                    _uiState.value = _uiState.value.copy(policySupported = false)
                }
            }
        }
    }

    /** Pause or resume a device's internet access via PUT /devices/{id}/policy. */
    fun setInternetPaused(deviceId: Int, paused: Boolean) {
        val homeRadarClient = client ?: return
        viewModelScope.launch {
            try {
                val current = _uiState.value.policies[deviceId] ?: homeRadarClient.getDevicePolicy(deviceId)
                val updated = homeRadarClient.putDevicePolicy(deviceId, current.copy(internet_enabled = !paused))
                _uiState.value = _uiState.value.copy(policies = _uiState.value.policies + (deviceId to updated))
                val name = _uiState.value.devices.firstOrNull { it.id == deviceId }
                    ?.let { com.homeradar.core.insights.deviceName(it) } ?: "Device"
                emit(UiMessage(if (paused) "Paused internet for $name" else "Internet back on for $name"))
            } catch (e: Exception) {
                onApiError(e)
                emit(UiMessage(friendlyErrorMessage(e)))
            }
        }
    }

    /** Route any REST failure here: a 401 means the appliance unpaired this phone. */
    fun onApiError(error: Throwable) {
        if (error.isUnauthorized) handleUnpaired()
    }

    /** User-initiated "Sign out of this phone": forget the appliance and return to the pairing screen. */
    fun forgetAppliance() {
        _pairingNotice.value = null
        val address = lastBaseUrl
        disconnect()
        viewModelScope.launch {
            connectionStore.clearToken()
            address?.let { phonePrefs.reset(it) }
            connectionStore.clearAddress()
        }
    }

    private fun handleUnpaired() {
        _pairingNotice.value = "This phone was unpaired from Home Radar. Pair again to keep getting alerts."
        val address = lastBaseUrl
        disconnect()
        // Keep the saved address so re-pairing only needs a new code.
        viewModelScope.launch {
            connectionStore.clearToken()
            address?.let { phonePrefs.reset(it) }
        }
    }

    private fun disconnect() {
        lastBaseUrl = null
        primeJob?.cancel()
        teardownSocket()
        client = null
        _uiState.value = DashboardUiState()
        _connectionState.value = ConnectionState.NotConnected
    }

    /** Confirms over REST that a refused websocket upgrade really means a revoked token. */
    private suspend fun tokenConfirmedRevoked(): Boolean {
        val homeRadarClient = client ?: return false
        return try {
            homeRadarClient.getDevices()
            false
        } catch (e: Exception) {
            e.isUnauthorized
        }
    }

    private suspend fun refreshConnectionState(address: String?) {
        // Keystore work happens off the main thread, and a failure just means "unpaired".
        val token = withContext(Dispatchers.IO) {
            connectionStore.warmUp()
            connectionStore.currentToken()
        }
        if (address.isNullOrBlank() || token.isNullOrBlank()) {
            if (connectionStore.storageWasReset && _pairingNotice.value == null && !address.isNullOrBlank()) {
                _pairingNotice.value = "Secure storage on this phone was reset. Pair again to keep getting alerts."
            }
            lastBaseUrl = null
            teardownSocket()
            client = null
            _connectionState.value = ConnectionState.NotConnected
            return
        }

        val baseUrl = normalizeApplianceAddress(address)
        if (baseUrl == lastBaseUrl && client != null) return
        lastBaseUrl = baseUrl
        _connectionState.value = ConnectionState.Connected(baseUrl)
        _uiState.value = DashboardUiState(applianceAddress = baseUrl)
        client = HomeRadarClient(baseUrl, connectionStore)
        if (socket == null) startSocket(baseUrl)
        prime()
    }

    private fun startSocket(baseUrl: String) {
        teardownSocket()
        val newSocket = DashboardSocket(baseUrl, connectionStore)
        socket = newSocket
        registerNetworkCallback(newSocket)
        // One parent job, so teardownSocket() stops every collector for this socket together.
        reconnectJob = viewModelScope.launch {
            var backoff = 0L
            launch { collectSnapshots(newSocket) { backoff = 0L } }
            launch {
                newSocket.connected.collect { connected ->
                    _uiState.value = _uiState.value.copy(socketConnected = connected)
                }
            }
            // Staleness watchdog: a socket that is "open" but silent for ~10 s is half-dead.
            launch {
                while (true) {
                    delay(2_000)
                    val last = newSocket.lastActivityMillis.value
                    if (newSocket.connected.value && last != null && isFrameStale(last, System.currentTimeMillis())) {
                        newSocket.recycle()
                    }
                }
            }
            // Subscribed before connect() so the first failure can't be missed.
            launch(start = CoroutineStart.UNDISPATCHED) {
                newSocket.disconnects.collect { event ->
                    if (event.tokenRejected || (event.handshakeRefused && tokenConfirmedRevoked())) {
                        handleUnpaired()
                        return@collect
                    }
                    if (_uiState.value.lastUpdatedMillis == null && _uiState.value.phase != LoadPhase.READY) {
                        _uiState.value = _uiState.value.copy(
                            phase = LoadPhase.UNREACHABLE,
                            unreachableReason = friendlyErrorMessage(java.net.ConnectException()),
                        )
                    }
                    backoff = nextBackoffMillis(backoff)
                    delay(backoff)
                    newSocket.connect()
                }
            }
            newSocket.connect()
        }
    }

    /** Reconnect promptly when the phone gets a network (Wi-Fi came back, left a dead zone). */
    private fun registerNetworkCallback(target: DashboardSocket) {
        unregisterNetworkCallback()
        val manager = connectivityManager ?: return
        val callback = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                viewModelScope.launch {
                    if (socket === target && !target.connected.value) {
                        target.recycle()
                        prime()
                    }
                }
            }
        }
        try {
            manager.registerDefaultNetworkCallback(callback)
            networkCallback = callback
        } catch (_: Exception) {
            // Callback limit reached or permission missing: reconnect-by-backoff still works.
        }
    }

    private fun unregisterNetworkCallback() {
        val callback = networkCallback ?: return
        networkCallback = null
        try {
            connectivityManager?.unregisterNetworkCallback(callback)
        } catch (_: Exception) {
        }
    }

    private suspend fun collectSnapshots(socket: DashboardSocket, onFrame: () -> Unit) {
        val baseUrl = lastBaseUrl
        socket.snapshots.collect { snapshot ->
            if (snapshot != null) {
                onFrame()
                applySnapshot(snapshot)
                if (baseUrl != null) notifyFresh(alertCatchUp.process(baseUrl, snapshot.alerts))
            }
        }
    }

    private fun applySnapshot(snapshot: SnapshotMessage) {
        val s = snapshot.status
        _uiState.value = _uiState.value.copy(
            phase = LoadPhase.READY,
            deviceCount = s.device_count,
            openAlertCount = s.open_alert_count,
            securityScore = s.security_score ?: _uiState.value.securityScore,
            serverGrade = parseServerGrade(s.grade) ?: _uiState.value.serverGrade,
            threatsBlocked = s.threats_blocked ?: _uiState.value.threatsBlocked,
            trackersBlocked = s.trackers_blocked ?: _uiState.value.trackersBlocked,
            devices = snapshot.devices,
            alerts = snapshot.alerts,
            lastUpdatedMillis = System.currentTimeMillis(),
            unreachableReason = null,
        )
    }

    private fun teardownSocket() {
        unregisterNetworkCallback()
        reconnectJob?.cancel()
        reconnectJob = null
        socket?.close()
        socket = null
        _uiState.value = _uiState.value.copy(socketConnected = false)
    }

    override fun onCleared() {
        super.onCleared()
        ProcessLifecycleOwner.get().lifecycle.removeObserver(processLifecycleObserver)
        teardownSocket()
    }
}
