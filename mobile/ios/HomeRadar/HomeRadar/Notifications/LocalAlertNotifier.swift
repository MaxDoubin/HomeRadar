// TODO(v2, needs Apple Developer Program credentials + APNs push
// certificate): register for remote notifications and wire an APNs
// device-token upload endpoint here. Today alerts reach the phone as LOCAL
// notifications posted by (a) the live websocket while the app is open,
// (b) a catch-up fetch on launch/foreground, and (c) the opt-in background
// refresh poll (see BackgroundMonitor). There is no true push to a killed app.

import Foundation
import UserNotifications

/// Turns alert lists (websocket snapshots, REST catch-up, background polls)
/// into local notifications.
///
/// "Already seen" is persisted per appliance address (`AlertSeenStore`), so a
/// relaunch notifies for alerts that arrived while the app was closed, and a
/// first pairing seeds the seen state without notifying. Whether a
/// notification is actually *presented* is gated on `notificationsEnabled`;
/// the seen state advances either way so re-enabling never produces a backlog.
final class LocalAlertNotifier {
    /// Per-phone preference (default on). Set from `PhonePreferences`.
    var notificationsEnabled: Bool = true

    private(set) var address: String?
    private let store: AlertSeenStore
    private let center: UNUserNotificationCenter

    init(
        address: String? = nil,
        store: AlertSeenStore = AlertSeenStore(),
        center: UNUserNotificationCenter = .current()
    ) {
        self.address = address
        self.store = store
        self.center = center
    }

    /// Points the notifier at an appliance without touching stored state.
    func configure(address: String?) {
        self.address = address
    }

    /// Forgets what this phone has seen for the current appliance (and, when
    /// switching, for the new one too) and clears already-delivered alert
    /// notifications. Call on forget / unpair / new pairing.
    func reset(switchingTo newAddress: String? = nil) {
        if let address, !address.isEmpty {
            store.clear(for: address)
        }
        if let newAddress {
            store.clear(for: newAddress)
            address = newAddress
        }
        center.removeAllDeliveredNotifications()
        center.removeAllPendingNotificationRequests()
    }

    /// Diffs `alerts` against the persisted last-seen id, posts notifications
    /// for new ones (if enabled), and advances the stored id. Returns the
    /// alerts that were new.
    @discardableResult
    func process(alerts: [Alert]) -> [Alert] {
        guard let address, !address.isEmpty else { return [] }
        let result = AlertCatchUp.evaluate(alerts: alerts, lastSeen: store.lastSeenAlertId(for: address))
        store.setLastSeenAlertId(result.newLastSeen, for: address)
        guard notificationsEnabled, !result.toNotify.isEmpty else { return result.toNotify }
        post(result.toNotify)
        return result.toNotify
    }

    /// Fetches unresolved alerts over REST and processes them. Used on
    /// launch/foreground and by the background refresh task.
    func catchUp(using client: HomeRadarClient) async throws {
        let alerts = try await client.alerts(unresolvedOnly: true)
        process(alerts: alerts)
    }

    private func post(_ alerts: [Alert]) {
        if alerts.count > AlertCatchUp.burstLimit {
            let content = UNMutableNotificationContent()
            content.title = "Home Radar"
            content.body = "\(alerts.count) new alerts on your network. Open Home Radar to review them."
            content.sound = .default
            let request = UNNotificationRequest(
                identifier: "homeradar.alert.summary.\(alerts.last?.id ?? 0)",
                content: content,
                trigger: nil
            )
            center.add(request)
            return
        }
        for alert in alerts {
            fire(for: alert)
        }
    }

    private func fire(for alert: Alert) {
        let content = UNMutableNotificationContent()
        content.title = "Home Radar alert"
        content.body = alert.title
        content.sound = .default

        let request = UNNotificationRequest(
            identifier: "homeradar.alert.\(alert.id)",
            content: content,
            trigger: nil
        )
        center.add(request)
    }

    /// Requests OS notification authorization. Called after pairing and when
    /// the user turns notifications or background monitoring on -- never
    /// unconditionally at app launch. Returns whether authorization was granted.
    func requestAuthorization() async -> Bool {
        do {
            return try await center.requestAuthorization(options: [.alert, .sound, .badge])
        } catch {
            return false
        }
    }
}

/// Lets alert banners show while the app is in the foreground (iOS hides
/// them by default).
final class ForegroundNotificationDelegate: NSObject, UNUserNotificationCenterDelegate {
    func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        willPresent notification: UNNotification,
        withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void
    ) {
        completionHandler([.banner, .sound])
    }
}
