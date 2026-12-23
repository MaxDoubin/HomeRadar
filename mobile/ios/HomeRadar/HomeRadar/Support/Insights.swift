import Foundation

// Pure, unit-tested copy helpers ported from `frontend/src/insights.js`
// (`explainAlert`, `letterGrade`, `gradeVerdict`, `overviewHeadline`,
// `deviceTypeLabel`) plus a few small presentation helpers. Nothing here
// touches UIKit/SwiftUI, so all of it is testable without a UI.

// MARK: - Severity

/// The three severities the backend sends: info, warning, critical. The
/// older high/medium/low names are tolerated as aliases.
enum AlertSeverity: Equatable {
    case critical
    case warning
    case info

    static func from(_ raw: String) -> AlertSeverity {
        switch raw.lowercased() {
        case "critical", "high":
            return .critical
        case "warning", "medium":
            return .warning
        default:
            return .info
        }
    }

    var label: String {
        switch self {
        case .critical: return "Critical"
        case .warning: return "Warning"
        case .info: return "Info"
        }
    }

    /// SF Symbol name so severity is not conveyed by colour alone.
    var symbolName: String {
        switch self {
        case .critical: return "exclamationmark.octagon.fill"
        case .warning: return "exclamationmark.triangle.fill"
        case .info: return "info.circle.fill"
        }
    }
}

// MARK: - Alert explanations

struct AlertExplanation: Equatable {
    let kind: String
    let meaning: String
    let action: String
    let simulated: Bool
    let canBlock: Bool
    let canTrust: Bool
}

private struct AlertGuide {
    let kind: String
    let pattern: String
    let meaning: String
    let action: String
}

private let alertGuides: [AlertGuide] = [
    AlertGuide(
        kind: "new_device",
        pattern: "new device",
        meaning: "A device your family hasn't approved just joined your network. It could be a guest's phone or a new gadget, or someone who shouldn't be there.",
        action: "Recognize it? Mark it as yours. If not, block it: websites and most apps stop working on it while it uses Home Radar. To take it off your Wi-Fi completely, change your Wi-Fi password."
    ),
    AlertGuide(
        kind: "deauth",
        pattern: "deauth",
        meaning: "Someone nearby is sending signals that knock devices off your Wi-Fi. Attackers often do this first, to trick devices into reconnecting to a fake network.",
        action: "Use WPA3 (or WPA2) with a strong Wi-Fi password, and turn on \"Protected Management Frames\" in your router settings if it has them. That setting protects the devices that support it."
    ),
    AlertGuide(
        kind: "malicious",
        pattern: "suspicious connection|malicious|threat",
        meaning: "One of your devices contacted an internet address that's on a known threat list. That can mean malware, a hacked smart gadget, or a dangerous ad.",
        action: "Block the device if you don't recognize this activity, then update it and run a malware scan."
    ),
    AlertGuide(
        kind: "blocked",
        pattern: "blocked dns request|blocked a dangerous website",
        meaning: "A device tried to open a website on a list of known malware, phishing or scam sites. Home Radar refused to look it up, so nothing was loaded.",
        action: "You don't need to do anything right now. If it keeps happening, check that device for apps or browser extensions you don't recognize."
    ),
    AlertGuide(
        kind: "anomaly",
        pattern: "anomaly|unusual",
        meaning: "This device is acting differently than it normally does, with far more traffic or far more websites than usual.",
        action: "Often harmless, like a big update or a new app. If it keeps happening or you don't recognize the device, block it."
    ),
    AlertGuide(
        kind: "exposure",
        pattern: "expos|open port|port scan",
        meaning: "A device on your network is reachable in a way that's riskier than it needs to be.",
        action: "Update the device and turn off features you don't use, like remote access."
    ),
]

private let fallbackGuide = AlertGuide(
    kind: "general",
    pattern: "",
    meaning: "Home Radar noticed something on your network worth a quick look.",
    action: "Check the details, then mark it resolved once you're comfortable."
)

private func matches(_ text: String, pattern: String) -> Bool {
    text.range(of: pattern, options: [.regularExpression, .caseInsensitive]) != nil
}

/// Local plain-English explanation of an alert, keyed off its title.
func explainAlert(_ alert: Alert) -> AlertExplanation {
    let guide = alertGuides.first(where: { matches(alert.title, pattern: $0.pattern) }) ?? fallbackGuide
    let hasDevice = alert.deviceId != nil
    return AlertExplanation(
        kind: guide.kind,
        meaning: guide.meaning,
        action: guide.action,
        simulated: matches(alert.description ?? "", pattern: "simulated"),
        canBlock: hasDevice && guide.kind != "blocked" && guide.kind != "deauth",
        canTrust: hasDevice && (guide.kind == "new_device" || guide.kind == "anomaly")
    )
}

/// Everything the Alerts screen needs to render one alert. Server-provided
/// `explanation` / `recommended_action` win over the local copy.
struct AlertPresentation: Equatable {
    let id: Int
    let severity: AlertSeverity
    let title: String
    let deviceName: String?
    let timeLabel: String?
    let meaning: String
    let action: String
    let details: String?
    let canBlock: Bool
    let canTrust: Bool
    let simulated: Bool

    static func make(alert: Alert, deviceName: String?, now: Date = Date()) -> AlertPresentation {
        let local = explainAlert(alert)
        return AlertPresentation(
            id: alert.id,
            severity: AlertSeverity.from(alert.severity),
            title: alert.title,
            deviceName: deviceName,
            timeLabel: RelativeTime.label(forTimestamp: alert.createdAt, now: now),
            meaning: alert.explanation ?? local.meaning,
            action: alert.recommendedAction ?? local.action,
            details: nonBlank(alert.description),
            canBlock: local.canBlock,
            canTrust: local.canTrust,
            simulated: local.simulated
        )
    }
}

// MARK: - Grades and headline

private let gradeCutoffs: [(Int, String)] = [
    (97, "A+"), (93, "A"), (90, "A-"),
    (87, "B+"), (83, "B"), (80, "B-"),
    (77, "C+"), (73, "C"), (70, "C-"),
    (67, "D+"), (63, "D"), (60, "D-"),
]

/// Same cutoffs as `letterGrade` in `frontend/src/insights.js`.
func letterGrade(_ score: Int) -> String {
    for (cutoff, grade) in gradeCutoffs where score >= cutoff {
        return grade
    }
    return "F"
}

func gradeVerdict(_ grade: String) -> String {
    let initial = grade.uppercased().first ?? " "
    switch initial {
    case "A": return "Your home network is in great shape."
    case "B": return "Solid, with a few things worth reviewing."
    case "C": return "Needs attention: a few risks to fix."
    default: return "Action needed. Start with the alerts below."
    }
}

enum HeadlineTone: Equatable {
    case good
    case warn
    case danger
}

/// Tone for a letter grade: A/B good, C warn, anything lower danger.
func gradeTone(_ grade: String) -> HeadlineTone {
    let initial = grade.uppercased().first ?? " "
    switch initial {
    case "A", "B": return .good
    case "C": return .warn
    default: return .danger
    }
}

struct OverviewHeadline: Equatable {
    let tone: HeadlineTone
    let text: String
}

/// "3 alerts need" style phrase; a non-breaking space keeps number and noun together.
func plural(_ count: Int, _ word: String, _ pluralWord: String? = nil) -> String {
    let chosen = count == 1 ? word : (pluralWord ?? "\(word)s")
    return "\(count)\u{00a0}\(chosen)"
}

func overviewHeadline(alerts: [Alert], devices: [Device], score: Int?, openAlerts: Int?) -> OverviewHeadline {
    let threats = alerts.contains(where: { AlertSeverity.from($0.severity) == .critical })
    let pending = devices.filter { $0.isAuthorized == 0 }.count
    // The status count covers every open alert; fall back to the list we were given.
    let open = openAlerts.map { max($0, alerts.count) } ?? alerts.count
    let strong = (score ?? 100) >= 80
    let lead = strong ? "Your home is protected." : "Home Radar is protecting your home."
    if threats {
        return OverviewHeadline(
            tone: .danger,
            text: "Home Radar caught something. \(plural(open, "alert needs", "alerts need")) you."
        )
    }
    if open > 0 {
        return OverviewHeadline(tone: .warn, text: "\(lead) \(plural(open, "alert needs", "alerts need")) your review.")
    }
    if pending > 0 {
        return OverviewHeadline(tone: .warn, text: "\(lead) \(plural(pending, "device needs", "devices need")) your review.")
    }
    if !strong {
        return OverviewHeadline(tone: .warn, text: "\(lead) A few changes would make it safer.")
    }
    return OverviewHeadline(tone: .good, text: "Your home is protected. Nothing needs you right now.")
}

/// Household grade card content. Uses the server's grade when present,
/// otherwise grades the score locally.
struct OverviewSummary: Equatable {
    let letter: String
    let verdict: String
    let headline: OverviewHeadline
    let reasons: [String]
}

func makeOverviewSummary(state: DashboardState) -> OverviewSummary? {
    guard let score = state.securityScore else { return nil }
    let letter = nonBlank(state.grade?.letter) ?? letterGrade(score)
    return OverviewSummary(
        letter: letter,
        verdict: gradeVerdict(letter),
        headline: overviewHeadline(
            alerts: state.alerts,
            devices: state.devices,
            score: score,
            openAlerts: state.openAlertCount
        ),
        reasons: state.grade?.reasons ?? []
    )
}

// MARK: - Score display

enum ScoreDisplay: Equatable {
    case value(Int)
    case connecting
    case unreachable
}

/// A missing score is never shown as a red 0: it is either "Connecting..."
/// or, when the REST prime failed and no live frame arrived, unreachable.
func computeScoreDisplay(score: Int?, socketState: DashboardSocketState, restFailed: Bool) -> ScoreDisplay {
    if let score { return .value(score) }
    if restFailed && socketState != .connected { return .unreachable }
    return .connecting
}

func scoreStatusWord(_ score: Int) -> String {
    if score >= 85 { return "looking strong" }
    if score >= 65 { return "needs attention" }
    return "action recommended"
}

func scoreAccessibilityLabel(score: Int?) -> String {
    guard let score else { return "Household security score unknown" }
    return "Household security score \(score) out of 100, \(scoreStatusWord(score))"
}

// MARK: - Device labels

func deviceTypeLabel(_ type: String?) -> String {
    let raw = (type?.isEmpty == false ? type : nil) ?? "unknown"
    let words = raw.split(separator: "_").map { word -> String in
        switch word {
        case "iot": return "IoT"
        case "tv": return "TV"
        case "nas": return "NAS"
        default: return String(word)
        }
    }
    let label = words.joined(separator: " ")
    guard let first = label.first else { return "Unknown" }
    return first.uppercased() + label.dropFirst()
}

/// Colour band for a 0-100 trust score: "good", "fair", or "poor".
func trustBand(_ score: Int) -> String {
    if score >= 80 { return "good" }
    if score >= 60 { return "fair" }
    return "poor"
}

// MARK: - Relative time

enum RelativeTime {
    /// "just now", "5 min ago", "2 h ago", "3 d ago".
    static func label(for date: Date, now: Date = Date()) -> String {
        let seconds = max(0, Int(now.timeIntervalSince(date)))
        if seconds < 45 { return "just now" }
        if seconds < 3600 { return "\(max(1, seconds / 60)) min ago" }
        if seconds < 86_400 { return "\(seconds / 3600) h ago" }
        let days = seconds / 86_400
        if days < 60 { return "\(days) d ago" }
        return "over 2 months ago"
    }

    /// Nil when the raw timestamp cannot be parsed.
    static func label(forTimestamp raw: String, now: Date = Date()) -> String? {
        guard let date = HomeRadarDateParsing.parse(raw) else { return nil }
        return label(for: date, now: now)
    }
}

// MARK: - Health card

struct HealthSummary: Equatable {
    let isOK: Bool
    let headline: String
    let warnings: [String]
    let detailLines: [String]

    init(_ health: Health, now: Date = Date()) {
        let ok = (health.status?.lowercased() == "healthy") && health.warnings.isEmpty
        isOK = ok
        headline = ok ? "Appliance is healthy" : "Appliance needs attention"
        warnings = health.warnings

        var lines: [String] = []
        if let percent = health.disk?.freePercent {
            lines.append("Disk space: \(Int(percent.rounded()))% free")
        }
        if let dns = health.dns {
            if dns.enabled == true {
                lines.append(dns.listening == false ? "DNS filtering: on, but not listening" : "DNS filtering: on")
            } else if dns.enabled == false {
                lines.append("DNS filtering: off")
            }
        }
        if let raw = health.lastBlocklistUpdate, let label = RelativeTime.label(forTimestamp: raw, now: now) {
            lines.append("Blocklists updated \(label)")
        }
        if let raw = health.lastDeviceSeen, let label = RelativeTime.label(forTimestamp: raw, now: now) {
            lines.append("Last device activity \(label)")
        }
        if let count = health.backupCount {
            lines.append(count == 1 ? "1 backup saved" : "\(count) backups saved")
        }
        detailLines = lines
    }
}
