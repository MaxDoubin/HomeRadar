import SwiftUI

/// Top-level content switch: shows the Connect flow whenever no saved
/// appliance address+token exists, otherwise the 4-tab authenticated app.
struct RootView: View {
    @EnvironmentObject private var session: AppSession

    var body: some View {
        Group {
            if session.isConnected {
                TabbedRootView(session: session)
            } else {
                ConnectView()
            }
        }
    }
}

/// The 4-tab authenticated app: Overview, Devices, Alerts, Settings.
///
/// Opens the shared dashboard websocket while visible, closes it when the
/// app backgrounds (queueing a background refresh if the person opted in),
/// and reopens it -- plus a REST catch-up -- on foreground. Overview/
/// Devices/Alerts all render off the one shared live `DashboardState`.
///
/// View models are created exactly once here (`@StateObject`), not rebuilt
/// every time a parent body is re-evaluated.
private struct TabbedRootView: View {
    private let session: AppSession
    @Environment(\.scenePhase) private var scenePhase

    @StateObject private var overviewViewModel: OverviewViewModel
    @StateObject private var devicesViewModel: DevicesViewModel
    @StateObject private var alertsViewModel: AlertsViewModel
    @StateObject private var settingsViewModel: SettingsViewModel

    @MainActor
    init(session: AppSession) {
        self.session = session
        _overviewViewModel = StateObject(wrappedValue: OverviewViewModel(session: session))
        _devicesViewModel = StateObject(wrappedValue: DevicesViewModel(session: session))
        _alertsViewModel = StateObject(wrappedValue: AlertsViewModel(session: session))
        _settingsViewModel = StateObject(wrappedValue: SettingsViewModel(session: session))
    }

    var body: some View {
        TabView {
            OverviewView(viewModel: overviewViewModel)
                .tabItem { Label("Overview", systemImage: "gauge") }

            DevicesListView(viewModel: devicesViewModel)
                .tabItem { Label("Devices", systemImage: "network") }

            AlertsView(viewModel: alertsViewModel)
                .tabItem { Label("Alerts", systemImage: "exclamationmark.triangle") }

            SettingsView(viewModel: settingsViewModel)
                .tabItem { Label("Settings", systemImage: "gear") }
        }
        .onAppear {
            session.resume()
        }
        .onChange(of: scenePhase) { newPhase in
            switch newPhase {
            case .background:
                session.stopLiveUpdates()
                session.scheduleBackgroundRefreshIfNeeded()
            case .active:
                session.resume()
            default:
                break
            }
        }
    }
}
