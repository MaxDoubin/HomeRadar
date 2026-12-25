import Foundation

/// Result of comparing the appliance's unresolved alerts against what this
/// phone has already seen.
struct AlertCatchUpResult: Equatable {
    /// Alerts to notify about, oldest first. Empty when seeding.
    let toNotify: [Alert]
    /// The value to persist as the new `lastSeenAlertId`.
    let newLastSeen: Int
    /// True when there was no stored state, so the current alerts were only
    /// recorded, never announced.
    let isSeed: Bool
}

/// Pure diff behind local alert notifications.
///
/// Alert ids increase monotonically, so "new" means `id > lastSeenAlertId`.
/// With no stored state (first pairing, or after a reset) the current maximum
/// id is recorded WITHOUT notifying, so pairing with an appliance that already
/// has open alerts never causes a notification storm. With stored state, every
/// newer unresolved alert is reported, even if it appeared while the app was
/// not running (a relaunch never silently baselines).
enum AlertCatchUp {
    /// More new alerts than this collapse into one summary notification.
    static let burstLimit = 3

    static func evaluate(alerts: [Alert], lastSeen: Int?) -> AlertCatchUpResult {
        let highest = alerts.map { $0.id }.max() ?? 0
        guard let lastSeen else {
            return AlertCatchUpResult(toNotify: [], newLastSeen: highest, isSeed: true)
        }
        let fresh = alerts
            .filter { $0.id > lastSeen && $0.isResolved == 0 }
            .sorted { $0.id < $1.id }
        return AlertCatchUpResult(toNotify: fresh, newLastSeen: max(lastSeen, highest), isSeed: false)
    }
}

/// Persists `lastSeenAlertId` per appliance address in `UserDefaults`.
struct AlertSeenStore {
    private let defaults: UserDefaults
    private static let keyPrefix = "org.homeradar.app.lastSeenAlertId."

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
    }

    /// Lowercased, scheme-less, no trailing slash, so `http://Box:8000/` and
    /// `box:8000` share one record.
    static func normalize(_ address: String) -> String {
        var text = address.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        for scheme in ["http://", "https://"] where text.hasPrefix(scheme) {
            text = String(text.dropFirst(scheme.count))
        }
        while text.hasSuffix("/") {
            text.removeLast()
        }
        return text
    }

    static func key(for address: String) -> String {
        keyPrefix + normalize(address)
    }

    func lastSeenAlertId(for address: String) -> Int? {
        defaults.object(forKey: Self.key(for: address)) as? Int
    }

    func setLastSeenAlertId(_ id: Int, for address: String) {
        defaults.set(id, forKey: Self.key(for: address))
    }

    func clear(for address: String) {
        defaults.removeObject(forKey: Self.key(for: address))
    }
}

/// Per-phone preferences. These live only on this phone and are never
/// written to the appliance's own `notifications_enabled` setting.
final class PhonePreferences {
    static let notificationsKey = "org.homeradar.app.pref.notificationsEnabled"
    static let backgroundMonitoringKey = "org.homeradar.app.pref.backgroundMonitoringEnabled"

    private let defaults: UserDefaults

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
    }

    /// Alert notifications on this phone. Defaults to on.
    var notificationsEnabled: Bool {
        get { (defaults.object(forKey: Self.notificationsKey) as? Bool) ?? true }
        set { defaults.set(newValue, forKey: Self.notificationsKey) }
    }

    /// Opt-in background polling. Defaults to off.
    var backgroundMonitoringEnabled: Bool {
        get { (defaults.object(forKey: Self.backgroundMonitoringKey) as? Bool) ?? false }
        set { defaults.set(newValue, forKey: Self.backgroundMonitoringKey) }
    }
}
