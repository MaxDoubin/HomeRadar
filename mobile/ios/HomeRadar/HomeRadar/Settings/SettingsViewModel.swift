import Combine
import Foundation

@MainActor
final class SettingsViewModel: ObservableObject {
    @Published var householdName: String = ""
    @Published var digestEmail: String = ""
    @Published var dnsUpstream: String = ""
    /// Per-phone preference mirrored from `AppSession` (never the appliance flag).
    @Published private(set) var notificationsEnabled: Bool
    /// Per-phone opt-in mirrored from `AppSession`.
    @Published private(set) var backgroundMonitoringEnabled: Bool
    /// Read-only: DNS filtering is switched on the appliance itself.
    @Published private(set) var dnsEnabled: Bool = false
    @Published private(set) var health: Health?

    @Published private(set) var isLoading = false
    @Published var errorMessage: String?
    @Published var statusMessage: String?

    private let session: AppSession
    private var cancellables: Set<AnyCancellable> = []

    init(session: AppSession) {
        self.session = session
        self.notificationsEnabled = session.notificationsEnabled
        self.backgroundMonitoringEnabled = session.backgroundMonitoringEnabled

        session.$notificationsEnabled
            .receive(on: DispatchQueue.main)
            .sink { [weak self] value in
                guard let self else { return }
                if self.notificationsEnabled != value { self.notificationsEnabled = value }
            }
            .store(in: &cancellables)

        session.$backgroundMonitoringEnabled
            .receive(on: DispatchQueue.main)
            .sink { [weak self] value in
                guard let self else { return }
                if self.backgroundMonitoringEnabled != value { self.backgroundMonitoringEnabled = value }
            }
            .store(in: &cancellables)
    }

    func load() async {
        isLoading = true
        errorMessage = nil
        defer { isLoading = false }
        do {
            let settings = try await session.client.settings()
            apply(settings)
        } catch {
            session.handle(error)
            errorMessage = FriendlyError.message(for: error)
        }
        // Health is a bonus card: a failure here just hides it.
        if let loaded = try? await session.client.health() {
            health = loaded
        }
    }

    /// Applies appliance-side settings only. The appliance's own
    /// `notifications_enabled` flag is deliberately ignored: notification
    /// preferences are per phone.
    private func apply(_ settings: Settings) {
        householdName = settings.householdName
        digestEmail = settings.digestEmail
        dnsUpstream = settings.dnsUpstream
        dnsEnabled = settings.dnsEnabled
    }

    func save() async {
        errorMessage = nil
        statusMessage = nil
        // notificationsEnabled is left nil: phone state is never written to the appliance.
        let update = SettingsUpdateRequest(
            householdName: householdName,
            digestEmail: digestEmail,
            dnsUpstream: dnsUpstream
        )
        do {
            let settings = try await session.client.updateSettings(update)
            apply(settings)
            statusMessage = "Saved."
        } catch {
            session.handle(error)
            errorMessage = FriendlyError.message(for: error)
        }
    }

    /// Turns this phone's alert notifications on or off. Turning on asks iOS
    /// for permission and stays off if the person declines.
    func setNotificationsEnabled(_ enabled: Bool) async {
        errorMessage = nil
        guard enabled else {
            session.setNotificationsEnabled(false)
            return
        }
        let granted = await session.notifier.requestAuthorization()
        session.setNotificationsEnabled(granted)
        if !granted {
            errorMessage = "Enable notifications for HomeRadar in iOS Settings to receive alerts."
        }
    }

    /// Opt-in background polling. Needs notification permission to be useful.
    func setBackgroundMonitoringEnabled(_ enabled: Bool) async {
        errorMessage = nil
        guard enabled else {
            session.setBackgroundMonitoringEnabled(false)
            return
        }
        let granted = await session.notifier.requestAuthorization()
        if granted {
            session.setNotificationsEnabled(true)
            session.setBackgroundMonitoringEnabled(true)
        } else {
            session.setBackgroundMonitoringEnabled(false)
            errorMessage = "Enable notifications for HomeRadar in iOS Settings to use background monitoring."
        }
    }

    func forgetAppliance() {
        session.disconnect()
    }
}
