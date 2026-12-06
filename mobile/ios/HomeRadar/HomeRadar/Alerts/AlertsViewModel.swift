import Combine
import Foundation

@MainActor
final class AlertsViewModel: ObservableObject {
    @Published private(set) var alerts: [Alert] = []
    @Published private(set) var devices: [Device] = []
    /// Total open alerts on the appliance; the list is capped (about 25).
    @Published private(set) var openAlertCount: Int = 0
    @Published var errorMessage: String?
    @Published var statusMessage: String?
    @Published private(set) var busyAlertIDs: Set<Int> = []

    private let session: AppSession
    private var cancellables: Set<AnyCancellable> = []

    init(session: AppSession) {
        self.session = session

        session.$dashboardState
            .receive(on: DispatchQueue.main)
            .sink { [weak self] state in
                guard let self else { return }
                if self.alerts != state.alerts { self.alerts = state.alerts }
                if self.devices != state.devices { self.devices = state.devices }
                if self.openAlertCount != state.openAlertCount { self.openAlertCount = state.openAlertCount }
            }
            .store(in: &cancellables)
    }

    /// "Showing 25 of 40" when the open-alert total exceeds the list we hold.
    var showingLabel: String? {
        guard openAlertCount > alerts.count, !alerts.isEmpty else { return nil }
        return "Showing \(alerts.count) of \(openAlertCount)"
    }

    func deviceName(for alert: Alert) -> String? {
        guard let deviceId = alert.deviceId else { return nil }
        return devices.first(where: { $0.id == deviceId })?.friendlyName
    }

    func presentation(for alert: Alert) -> AlertPresentation {
        AlertPresentation.make(alert: alert, deviceName: deviceName(for: alert))
    }

    func resolve(alertID: Int) async {
        busyAlertIDs.insert(alertID)
        errorMessage = nil
        statusMessage = nil
        defer { busyAlertIDs.remove(alertID) }

        do {
            let result = try await session.client.resolveAlert(id: alertID, resolved: true)
            if result.isResolved {
                alerts.removeAll { $0.id == alertID }
            }
        } catch {
            session.handle(error)
            errorMessage = FriendlyError.message(for: error)
        }
    }

    /// Blocks (state 2) or trusts (state 1) the device an alert is about.
    func setAuthorization(for alert: Alert, state: Int) async {
        guard let deviceId = alert.deviceId else { return }
        busyAlertIDs.insert(alert.id)
        errorMessage = nil
        statusMessage = nil
        defer { busyAlertIDs.remove(alert.id) }

        let name = deviceName(for: alert) ?? "That device"
        do {
            _ = try await session.client.updateDeviceAuthorization(id: deviceId, state: state)
            statusMessage = state == DeviceAuthorizationState.blocked.rawValue
                ? "\(name) is blocked."
                : "\(name) is marked as yours."
        } catch {
            session.handle(error)
            errorMessage = FriendlyError.message(for: error)
        }
    }
}
