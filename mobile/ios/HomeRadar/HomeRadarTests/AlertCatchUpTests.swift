import XCTest
@testable import HomeRadar

/// NOTE: written by inspection; NOT compiled or run (no Swift toolchain in
/// the authoring environment). Run in Xcode before trusting.
final class AlertCatchUpTests: XCTestCase {
    private func alert(_ id: Int, resolved: Int = 0) -> Alert {
        Alert(id: id, deviceId: nil, severity: "warning", title: "Alert \(id)", description: nil,
              isResolved: resolved, createdAt: "2026-07-28T00:00:00.000000+00:00")
    }

    private func makeDefaults() -> UserDefaults {
        let name = "AlertCatchUpTests-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: name)!
        defaults.removePersistentDomain(forName: name)
        return defaults
    }

    func testNoStoredStateSeedsWithoutNotifying() {
        let result = AlertCatchUp.evaluate(alerts: [alert(3), alert(7)], lastSeen: nil)
        XCTAssertTrue(result.isSeed)
        XCTAssertTrue(result.toNotify.isEmpty)
        XCTAssertEqual(result.newLastSeen, 7)
    }

    func testSeedWithNoAlertsStoresZero() {
        let result = AlertCatchUp.evaluate(alerts: [], lastSeen: nil)
        XCTAssertEqual(result.newLastSeen, 0)
        XCTAssertTrue(result.isSeed)
    }

    func testStoredStateNotifiesNewerAlertsOldestFirst() {
        let result = AlertCatchUp.evaluate(alerts: [alert(9), alert(5), alert(8)], lastSeen: 5)
        XCTAssertFalse(result.isSeed)
        XCTAssertEqual(result.toNotify.map { $0.id }, [8, 9])
        XCTAssertEqual(result.newLastSeen, 9)
    }

    func testResolvedAndOldAlertsAreNotAnnounced() {
        let result = AlertCatchUp.evaluate(alerts: [alert(4), alert(6, resolved: 1)], lastSeen: 5)
        XCTAssertTrue(result.toNotify.isEmpty)
        XCTAssertEqual(result.newLastSeen, 6)
    }

    func testLastSeenNeverMovesBackwards() {
        let result = AlertCatchUp.evaluate(alerts: [alert(2)], lastSeen: 10)
        XCTAssertEqual(result.newLastSeen, 10)
    }

    func testStoreKeysByNormalizedAddress() {
        let store = AlertSeenStore(defaults: makeDefaults())
        store.setLastSeenAlertId(12, for: "http://Box.local:8000/")
        XCTAssertEqual(store.lastSeenAlertId(for: "box.local:8000"), 12)
        XCTAssertNil(store.lastSeenAlertId(for: "192.168.1.5:8000"))
        store.clear(for: "BOX.local:8000")
        XCTAssertNil(store.lastSeenAlertId(for: "box.local:8000"))
    }

    func testPhonePreferencesDefaultsAndPersistence() {
        let defaults = makeDefaults()
        let prefs = PhonePreferences(defaults: defaults)
        XCTAssertTrue(prefs.notificationsEnabled, "notifications default on")
        XCTAssertFalse(prefs.backgroundMonitoringEnabled, "background monitoring is opt-in")
        prefs.notificationsEnabled = false
        prefs.backgroundMonitoringEnabled = true
        let reloaded = PhonePreferences(defaults: defaults)
        XCTAssertFalse(reloaded.notificationsEnabled)
        XCTAssertTrue(reloaded.backgroundMonitoringEnabled)
    }
}
