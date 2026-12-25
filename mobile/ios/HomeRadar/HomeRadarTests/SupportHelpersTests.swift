import XCTest
@testable import HomeRadar

/// NOTE: written by inspection; NOT compiled or run.
final class SupportHelpersTests: XCTestCase {
    // MARK: - isPrivateLanHost

    func testPrivateIPv4Ranges() {
        for host in ["192.168.1.20:8000", "10.0.0.5", "172.16.0.1", "172.31.255.1", "169.254.1.1", "127.0.0.1:8000", "http://192.168.0.2:8000/"] {
            XCTAssertTrue(isPrivateLanHost(host), host)
        }
    }

    func testPublicIPv4IsNotPrivate() {
        for host in ["8.8.8.8", "172.32.0.1", "172.15.0.1", "192.169.1.1", "1.2.3", "300.1.1.1"] {
            XCTAssertFalse(isPrivateLanHost(host), host)
        }
    }

    func testHostnames() {
        XCTAssertTrue(isPrivateLanHost("homeradar.local:8000"))
        XCTAssertTrue(isPrivateLanHost("homeradar"))
        XCTAssertTrue(isPrivateLanHost("localhost:8000"))
        XCTAssertFalse(isPrivateLanHost("example.com"))
        XCTAssertFalse(isPrivateLanHost("https://my.public.host:8000"))
        XCTAssertFalse(isPrivateLanHost(""))
    }

    func testIPv6() {
        XCTAssertTrue(isPrivateLanHost("[fe80::1]:8000"))
        XCTAssertTrue(isPrivateLanHost("fe80::1%en0"))
        XCTAssertTrue(isPrivateLanHost("[fd12:3456::1]:8000"))
        XCTAssertTrue(isPrivateLanHost("::1"))
        XCTAssertFalse(isPrivateLanHost("[2001:db8::1]:8000"))
    }

    func testPublicHostConfirmationRule() {
        XCTAssertTrue(needsPublicHostConfirmation("example.com:8000"))
        XCTAssertFalse(needsPublicHostConfirmation("192.168.1.2:8000"))
        XCTAssertFalse(needsPublicHostConfirmation("https://example.com"))
    }

    func testExtractHost() {
        XCTAssertEqual(extractHost(from: " HTTP://User@Box.Local:8000/path "), "box.local")
        XCTAssertEqual(extractHost(from: "[FD00::1]:8000"), "fd00::1")
    }

    // MARK: - Host formatting (Bonjour)

    func testNormalizedStripsZoneAndBracketsIPv6() {
        XCTAssertEqual(HostFormatting.normalized("fe80::1%en0"), "[fe80::1]")
        XCTAssertEqual(HostFormatting.normalized("fd00::1"), "[fd00::1]")
        XCTAssertEqual(HostFormatting.normalized("192.168.1.5"), "192.168.1.5")
        XCTAssertEqual(HostFormatting.normalized("homeradar.local"), "homeradar.local")
    }

    func testPreferredPrefersIPv4ThenNameThenIPv6() {
        XCTAssertEqual(HostFormatting.preferred(from: ["fe80::1%en0", "192.168.1.5", "box.local"]), "192.168.1.5")
        XCTAssertEqual(HostFormatting.preferred(from: ["fe80::1%en0", "box.local"]), "box.local")
        XCTAssertEqual(HostFormatting.preferred(from: ["fe80::1%en0"]), "[fe80::1]")
        XCTAssertNil(HostFormatting.preferred(from: []))
    }

    // MARK: - FriendlyError

    func testDetailParsesStringAndList() {
        XCTAssertEqual(FriendlyError.detail(from: #"{"detail": "Invalid code"}"#), "Invalid code")
        let list = #"{"detail": [{"loc": ["body", "digest_email"], "msg": "value is not a valid email address", "type": "x"}]}"#
        XCTAssertEqual(FriendlyError.detail(from: list), "digest email: value is not a valid email address")
        XCTAssertNil(FriendlyError.detail(from: "not json"))
        XCTAssertNil(FriendlyError.detail(from: nil))
    }

    func testStatusMessages() {
        XCTAssertTrue(FriendlyError.message(status: 400, body: nil, context: .pairing).contains("Five wrong tries"))
        XCTAssertEqual(FriendlyError.message(status: 400, body: #"{"detail": "Bad thing"}"#), "Bad thing")
        XCTAssertTrue(FriendlyError.message(status: 401, body: nil).contains("isn't paired"))
        XCTAssertTrue(FriendlyError.message(status: 422, body: #"{"detail": "Use a 24-hour time"}"#).contains("24-hour"))
        XCTAssertTrue(FriendlyError.message(status: 429, body: nil).contains("5 minutes"))
        XCTAssertTrue(FriendlyError.message(status: 503, body: nil).contains("problem"))
    }

    func testTransportErrors() {
        XCTAssertTrue(FriendlyError.message(for: URLError(.timedOut)).contains("too long"))
        XCTAssertTrue(FriendlyError.message(for: URLError(.cannotConnectToHost)).contains("Can't reach"))
        XCTAssertTrue(FriendlyError.message(for: HomeRadarClient.ClientError.http(status: 429, body: nil)).contains("Too many"))
    }

    // MARK: - Insights port

    private func makeAlert(_ title: String, severity: String = "info", deviceId: Int? = 1, description: String? = nil) -> Alert {
        Alert(id: 1, deviceId: deviceId, severity: severity, title: title, description: description,
              isResolved: 0, createdAt: "2026-07-28T00:00:00.000000+00:00")
    }

    func testSeverityAliases() {
        XCTAssertEqual(AlertSeverity.from("critical"), .critical)
        XCTAssertEqual(AlertSeverity.from("HIGH"), .critical)
        XCTAssertEqual(AlertSeverity.from("warning"), .warning)
        XCTAssertEqual(AlertSeverity.from("medium"), .warning)
        XCTAssertEqual(AlertSeverity.from("low"), .info)
        XCTAssertEqual(AlertSeverity.from("info"), .info)
        XCTAssertEqual(AlertSeverity.from("???"), .info)
    }

    func testExplainAlertKindsAndFlags() {
        let newDevice = explainAlert(makeAlert("New device joined"))
        XCTAssertEqual(newDevice.kind, "new_device")
        XCTAssertTrue(newDevice.canBlock)
        XCTAssertTrue(newDevice.canTrust)
        let deauth = explainAlert(makeAlert("Deauth flood"))
        XCTAssertEqual(deauth.kind, "deauth")
        XCTAssertFalse(deauth.canBlock)
        let blocked = explainAlert(makeAlert("Blocked DNS request"))
        XCTAssertFalse(blocked.canBlock)
        let general = explainAlert(makeAlert("Something odd", deviceId: nil, description: "Simulated"))
        XCTAssertEqual(general.kind, "general")
        XCTAssertFalse(general.canBlock)
        XCTAssertTrue(general.simulated)
    }

    func testPresentationPrefersServerCopy() {
        let plain = AlertPresentation.make(alert: makeAlert("New device"), deviceName: "Echo")
        XCTAssertTrue(plain.meaning.hasPrefix("A device your family"))
        XCTAssertEqual(plain.deviceName, "Echo")
        let server = Alert(id: 2, deviceId: 1, severity: "critical", title: "New device", description: nil,
                           isResolved: 0, createdAt: "", explanation: "Server why", recommendedAction: "Server do")
        let item = AlertPresentation.make(alert: server, deviceName: nil)
        XCTAssertEqual(item.meaning, "Server why")
        XCTAssertEqual(item.action, "Server do")
        XCTAssertNil(item.timeLabel)
    }

    func testLetterGradeCutoffsMatchWebApp() {
        XCTAssertEqual(letterGrade(100), "A+")
        XCTAssertEqual(letterGrade(97), "A+")
        XCTAssertEqual(letterGrade(93), "A")
        XCTAssertEqual(letterGrade(90), "A-")
        XCTAssertEqual(letterGrade(83), "B")
        XCTAssertEqual(letterGrade(67), "D+")
        XCTAssertEqual(letterGrade(60), "D-")
        XCTAssertEqual(letterGrade(59), "F")
        XCTAssertEqual(letterGrade(0), "F")
    }

    func testGradeVerdictAndTone() {
        XCTAssertEqual(gradeVerdict("A-"), "Your home network is in great shape.")
        XCTAssertEqual(gradeVerdict("C"), "Needs attention: a few risks to fix.")
        XCTAssertEqual(gradeVerdict("F"), "Action needed. Start with the alerts below.")
        XCTAssertEqual(gradeTone("B+"), .good)
        XCTAssertEqual(gradeTone("C-"), .warn)
        XCTAssertEqual(gradeTone("D"), .danger)
    }

    func testOverviewHeadline() {
        let critical = makeAlert("x", severity: "critical")
        XCTAssertEqual(overviewHeadline(alerts: [critical], devices: [], score: 90, openAlerts: 1).tone, .danger)
        XCTAssertEqual(overviewHeadline(alerts: [makeAlert("x")], devices: [], score: 90, openAlerts: 3).tone, .warn)
        let pending = Device(id: 1, isAuthorized: 0)
        XCTAssertEqual(overviewHeadline(alerts: [], devices: [pending], score: 90, openAlerts: 0).tone, .warn)
        XCTAssertEqual(overviewHeadline(alerts: [], devices: [], score: 70, openAlerts: 0).tone, .warn)
        let calm = overviewHeadline(alerts: [], devices: [], score: 95, openAlerts: 0)
        XCTAssertEqual(calm.tone, .good)
        XCTAssertEqual(calm.text, "Your home is protected. Nothing needs you right now.")
    }

    func testOverviewSummaryPrefersServerGrade() {
        let state = DashboardState(deviceCount: 0, openAlertCount: 0, securityScore: 95, devices: [], alerts: [],
                                   grade: GradeInfo(letter: "B", reasons: ["r"]))
        XCTAssertEqual(makeOverviewSummary(state: state)?.letter, "B")
        XCTAssertEqual(makeOverviewSummary(state: state)?.reasons, ["r"])
        var local = state
        local.grade = nil
        XCTAssertEqual(makeOverviewSummary(state: local)?.letter, "A")
        XCTAssertNil(makeOverviewSummary(state: .empty))
    }

    func testScoreDisplayNeverShowsZeroForUnknown() {
        XCTAssertEqual(computeScoreDisplay(score: 80, socketState: .disconnected, restFailed: true), .value(80))
        XCTAssertEqual(computeScoreDisplay(score: nil, socketState: .connecting, restFailed: false), .connecting)
        XCTAssertEqual(computeScoreDisplay(score: nil, socketState: .disconnected, restFailed: true), .unreachable)
        XCTAssertEqual(computeScoreDisplay(score: nil, socketState: .connected, restFailed: true), .connecting)
    }

    func testAccessibilityLabel() {
        XCTAssertEqual(scoreAccessibilityLabel(score: 67), "Household security score 67 out of 100, needs attention")
        XCTAssertEqual(scoreAccessibilityLabel(score: nil), "Household security score unknown")
    }

    func testDeviceTypeLabel() {
        XCTAssertEqual(deviceTypeLabel("smart_tv"), "Smart TV")
        XCTAssertEqual(deviceTypeLabel("iot"), "IoT")
        XCTAssertEqual(deviceTypeLabel(""), "Unknown")
        XCTAssertEqual(deviceTypeLabel(nil), "Unknown")
    }

    func testRelativeTimeLabels() {
        let now = Date()
        XCTAssertEqual(RelativeTime.label(for: now.addingTimeInterval(-10), now: now), "just now")
        XCTAssertEqual(RelativeTime.label(for: now.addingTimeInterval(-300), now: now), "5 min ago")
        XCTAssertEqual(RelativeTime.label(for: now.addingTimeInterval(-7200), now: now), "2 h ago")
        XCTAssertEqual(RelativeTime.label(for: now.addingTimeInterval(-3 * 86_400), now: now), "3 d ago")
        XCTAssertNil(RelativeTime.label(forTimestamp: "garbage"))
    }

    func testPluralUsesNonBreakingSpace() {
        XCTAssertEqual(plural(1, "alert needs", "alerts need"), "1\u{00a0}alert needs")
        XCTAssertEqual(plural(2, "device"), "2\u{00a0}devices")
    }
}
