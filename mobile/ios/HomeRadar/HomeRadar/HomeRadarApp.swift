import Combine
import Foundation
import SwiftUI
import UserNotifications

@main
struct HomeRadarApp: App {
    @StateObject private var session = AppSession()

    init() {
        // BGTaskScheduler launch handlers must be registered before the app
        // finishes launching.
        BackgroundMonitor.register()
    }

    var body: some Scene {
        WindowGroup {
            RootView()
                .environmentObject(session)
        }
    }
}

// MARK: - DashboardState

/// The live, websocket-driven state Overview/Devices/Alerts all render off
/// of. Replaced wholesale on every snapshot push -- there is no incremental
/// merge, since the server always sends a full snapshot.
struct DashboardState: Equatable {
    var deviceCount: Int
    var openAlertCount: Int
    /// Nil until the first snapshot or REST `/dashboard` reports one.
    var securityScore: Int?
    var devices: [Device]
    var alerts: [Alert]
    var grade: GradeInfo? = nil
    var threatsBlocked: Int? = nil
    var trackersBlocked: Int? = nil

    static let empty = DashboardState(
        deviceCount: 0,
        openAlertCount: 0,
        securityScore: nil,
        devices: [],
        alerts: [],
        grade: nil,
        threatsBlocked: nil,
        trackersBlocked: nil
    )
}

// MARK: - AppSession

/// The single shared app-wide session: owns the appliance connection (via
/// `ConnectionStore`), the REST client, the dashboard websocket, and the
/// latest live `DashboardState`. Every screen's ViewModel reads from this
/// instance rather than opening its own connection.
@MainActor
final class AppSession: ObservableObject {
    @Published private(set) var isConnected: Bool
    @Published private(set) var dashboardState: DashboardState = .empty
    @Published private(set) var socketState: DashboardSocketState = .disconnected
    /// When the dashboard state was last refreshed (coarse: not every frame).
    @Published private(set) var lastUpdated: Date?
    /// True when the REST prime failed and no live frame has arrived yet.
    @Published private(set) var restFailed = false
    /// Shown on the Connect screen after the appliance revoked this phone's token.
    @Published private(set) var pairingNotice: String?
    /// Per-phone alert notification preference (default on).
    @Published private(set) var notificationsEnabled: Bool
    /// Per-phone opt-in background polling preference (default off).
    @Published private(set) var backgroundMonitoringEnabled: Bool

    let connectionStore: ConnectionStore
    let preferences: PhonePreferences
    let client: HomeRadarClient
    let socket: DashboardSocket
    let notifier: LocalAlertNotifier
    private let notificationDelegate = ForegroundNotificationDelegate()

    init(
        connectionStore: ConnectionStore = ConnectionStore(),
        preferences: PhonePreferences = PhonePreferences()
    ) {
        self.connectionStore = connectionStore
        self.preferences = preferences

        let client = HomeRadarClient(baseAddress: connectionStore.address ?? "", token: connectionStore.token)
        self.client = client
        self.socket = DashboardSocket(client: client)
        self.isConnected = connectionStore.hasCredentials

        // Per-phone preferences load here so they apply from launch,
        // whether or not the Settings tab is ever opened.
        self.notificationsEnabled = preferences.notificationsEnabled
        self.backgroundMonitoringEnabled = preferences.backgroundMonitoringEnabled
        let notifier = LocalAlertNotifier(address: connectionStore.address)
        notifier.notificationsEnabled = preferences.notificationsEnabled
        self.notifier = notifier
        UNUserNotificationCenter.current().delegate = notificationDelegate

        socket.onSnapshot = { [weak self] snapshot in
            guard let self else { return }
            Task { @MainActor in
                self.apply(snapshot: snapshot)
            }
        }
        socket.onStateChange = { [weak self] state in
            guard let self else { return }
            Task { @MainActor in
                if self.socketState != state {
                    self.socketState = state
                }
            }
        }
        socket.onUnauthorized = { [weak self] in
            guard let self else { return }
            Task { @MainActor in
                self.handleUnpaired()
            }
        }
    }

    // MARK: - State updates

    private func apply(snapshot: SnapshotMessage) {
        let state = DashboardState(
            deviceCount: snapshot.status.deviceCount,
            openAlertCount: snapshot.status.openAlertCount,
            securityScore: snapshot.status.securityScore,
            devices: snapshot.devices,
            alerts: snapshot.alerts,
            grade: snapshot.extras.grade,
            threatsBlocked: snapshot.extras.threatsBlocked,
            trackersBlocked: snapshot.extras.trackersBlocked
        )
        setDashboardState(state)
        if restFailed { restFailed = false }
        notifier.process(alerts: snapshot.alerts)
    }

    /// Assigns the state only when it actually changed, so identical 3-second
    /// frames don't re-render every screen. `lastUpdated` is refreshed on a
    /// change or at most every ~10 seconds.
    private func setDashboardState(_ newState: DashboardState) {
        let now = Date()
        if newState != dashboardState {
            dashboardState = newState
            lastUpdated = now
        } else if let last = lastUpdated {
            if now.timeIntervalSince(last) >= 10 { lastUpdated = now }
        } else {
            lastUpdated = now
        }
    }

    private static func state(from dashboard: Dashboard) -> DashboardState {
        DashboardState(
            deviceCount: dashboard.status.deviceCount,
            openAlertCount: dashboard.status.openAlertCount,
            securityScore: dashboard.status.securityScore,
            devices: dashboard.devices,
            alerts: dashboard.alerts,
            grade: dashboard.extras.grade,
            threatsBlocked: dashboard.extras.threatsBlocked,
            trackersBlocked: dashboard.extras.trackersBlocked
        )
    }

    // MARK: - Connection lifecycle

    /// Called after a successful `POST /pair/claim` to persist the new
    /// connection and point the shared client/socket at it. The very first
    /// alert list seen afterwards only seeds the seen state (no notifications).
    func completeConnection(address: String, token: String) {
        connectionStore.save(address: address, token: token)
        client.baseAddress = address
        client.token = token
        notifier.reset(switchingTo: address)
        pairingNotice = nil
        dashboardState = .empty
        lastUpdated = nil
        restFailed = false
        isConnected = true
        if notificationsEnabled {
            Task { _ = await notifier.requestAuthorization() }
        }
    }

    /// Route REST failures here: a 401 means the appliance unpaired this phone.
    func handle(_ error: Error) {
        if error.isUnauthorized { handleUnpaired() }
    }

    /// The appliance revoked this phone's token: back to pairing, keeping the address.
    func handleUnpaired() {
        socket.stop()
        connectionStore.clearToken()
        client.token = nil
        notifier.reset()
        dashboardState = .empty
        lastUpdated = nil
        restFailed = false
        socketState = .disconnected
        pairingNotice = "This phone was unpaired from Home Radar. Pair again to keep getting alerts."
        isConnected = false
    }

    /// Forgets the saved appliance connection entirely (Settings ->
    /// "Forget This Appliance"), dropping back to the Connect flow.
    func disconnect() {
        pairingNotice = nil
        socket.stop()
        notifier.reset()
        notifier.configure(address: nil)
        BackgroundMonitor.cancel()
        connectionStore.clear()
        client.baseAddress = ""
        client.token = nil
        dashboardState = .empty
        lastUpdated = nil
        restFailed = false
        socketState = .disconnected
        isConnected = false
    }

    /// Opens the shared dashboard websocket. No-op if not connected or
    /// already running.
    func startLiveUpdates() {
        guard isConnected else { return }
        socket.start()
    }

    /// Closes the shared dashboard websocket. Call when the app backgrounds.
    func stopLiveUpdates() {
        socket.stop()
    }

    /// Foreground / launch: open the socket and do a REST catch-up that
    /// primes the dashboard and notifies about alerts that arrived while the
    /// app was away.
    func resume() {
        guard isConnected else { return }
        socket.start()
        Task { await refreshFromAppliance() }
    }

    /// The Retry button on the unreachable state.
    func retryConnection() {
        guard isConnected else { return }
        restFailed = false
        socket.stop()
        socket.start()
        Task { await refreshFromAppliance() }
    }

    /// Fetches `/dashboard` (to prime the UI before the first socket frame)
    /// and the full unresolved alert list (for the notification catch-up).
    func refreshFromAppliance() async {
        guard isConnected else { return }
        do {
            let dashboard = try await client.dashboard()
            guard isConnected else { return }
            if dashboardState.securityScore == nil {
                setDashboardState(Self.state(from: dashboard))
            }
            if restFailed { restFailed = false }
            let alerts = try await client.alerts(unresolvedOnly: true)
            guard isConnected else { return }
            notifier.process(alerts: alerts)
        } catch {
            handle(error)
            if isConnected && dashboardState.securityScore == nil {
                restFailed = true
            }
        }
    }

    /// Queue the next background refresh if the person opted in.
    func scheduleBackgroundRefreshIfNeeded() {
        guard isConnected, backgroundMonitoringEnabled else { return }
        BackgroundMonitor.schedule()
    }

    // MARK: - Per-phone preferences

    func setNotificationsEnabled(_ enabled: Bool) {
        preferences.notificationsEnabled = enabled
        notificationsEnabled = enabled
        notifier.notificationsEnabled = enabled
    }

    func setBackgroundMonitoringEnabled(_ enabled: Bool) {
        preferences.backgroundMonitoringEnabled = enabled
        backgroundMonitoringEnabled = enabled
        if enabled {
            BackgroundMonitor.schedule()
        } else {
            BackgroundMonitor.cancel()
        }
    }
}
