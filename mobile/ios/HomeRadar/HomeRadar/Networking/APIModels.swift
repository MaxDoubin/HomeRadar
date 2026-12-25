import Foundation
import os

// MARK: - Date parsing

/// Backend timestamps are ISO-8601 with fractional seconds and a `+00:00`
/// offset, e.g. `"2026-07-28T12:34:56.789012+00:00"` -- NOT a `Z` suffix. A
/// plain `ISO8601DateFormatter()` (default options) fails to parse the
/// fractional-second component and returns `nil`. Every call site that
/// needs a `Date` from a raw timestamp string should go through
/// `HomeRadarDateParsing.parse(_:)` rather than constructing its own
/// formatter, and must treat a `nil` result as "unparsable" -- display
/// "unknown" (or the raw string) instead of force-unwrapping.
enum HomeRadarDateParsing {
    private static let formatter: ISO8601DateFormatter = {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return formatter
    }()

    /// Fallback formatter for timestamps that arrive without a fractional
    /// seconds component (defensive -- the documented contract always
    /// includes fractional seconds, but this keeps a same-shaped string
    /// missing microseconds from crashing/failing to display entirely).
    private static let wholeSecondFormatter: ISO8601DateFormatter = {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime]
        return formatter
    }()

    static func parse(_ raw: String) -> Date? {
        formatter.date(from: raw) ?? wholeSecondFormatter.date(from: raw)
    }
}

// MARK: - Lenient decoding helpers

private let decodeLog = Logger(subsystem: "org.homeradar.app", category: "decoding")

/// Consumes one JSON value of any shape without looking at it. Used to
/// advance an unkeyed container past an element that failed to decode.
private struct DiscardedValue: Decodable {
    init(from decoder: Decoder) throws {}
}

/// Decodes a JSON array one element at a time. An element that fails to
/// decode (a "garbage row") is dropped and logged instead of failing the
/// whole array -- and with it the whole websocket frame or REST response.
struct LossyArray<Element: Decodable>: Decodable {
    let elements: [Element]
    let droppedCount: Int

    init(from decoder: Decoder) throws {
        var container = try decoder.unkeyedContainer()
        var good: [Element] = []
        var dropped = 0
        while !container.isAtEnd {
            do {
                good.append(try container.decode(Element.self))
            } catch {
                dropped += 1
                // A failed decode does not advance the container; consume
                // the bad element explicitly or this loop would never end.
                if (try? container.decode(DiscardedValue.self)) == nil { break }
            }
        }
        elements = good
        droppedCount = dropped
        if dropped > 0 {
            decodeLog.warning("Dropped \(dropped) malformed row(s) while decoding a list")
        }
    }
}

extension KeyedDecodingContainer {
    /// Decodes `key` if present and well-typed; nil for absent, null, or a
    /// value of the wrong type. Never throws.
    func lenient<T: Decodable>(_ type: T.Type, _ key: Key) -> T? {
        guard contains(key) else { return nil }
        return try? decode(type, forKey: key)
    }
}

/// A string with surrounding whitespace removed; nil when nothing is left.
func nonBlank(_ value: String?) -> String? {
    guard let trimmed = value?.trimmingCharacters(in: .whitespacesAndNewlines), !trimmed.isEmpty else {
        return nil
    }
    return trimmed
}

/// A coding key for objects whose key names are not known up front.
struct DynamicCodingKey: CodingKey {
    var stringValue: String
    var intValue: Int? { nil }
    init?(stringValue: String) { self.stringValue = stringValue }
    init?(intValue: Int) { return nil }
}

private func firstString(in object: KeyedDecodingContainer<DynamicCodingKey>, keys: [String]) -> String? {
    for name in keys {
        guard let key = DynamicCodingKey(stringValue: name) else { continue }
        if let value = try? object.decodeIfPresent(String.self, forKey: key) {
            if let text = nonBlank(value) { return text }
        }
    }
    return nil
}

private func firstNumber(in object: KeyedDecodingContainer<DynamicCodingKey>, keys: [String]) -> Int? {
    for name in keys {
        guard let key = DynamicCodingKey(stringValue: name) else { continue }
        if let value = try? object.decodeIfPresent(Int.self, forKey: key) { return value }
        if let value = try? object.decodeIfPresent(Double.self, forKey: key) { return Int(value.rounded()) }
    }
    return nil
}

// MARK: - Trust factors

/// One line of "why this trust score / grade": free-form text plus an
/// optional signed point value.
struct TrustFactor: Equatable {
    let label: String
    let points: Int?

    var displayText: String {
        guard let points else { return label }
        let sign = points >= 0 ? "+" : ""
        return "\(label): \(sign)\(points)"
    }
}

/// Decodes one factor that may be a plain string, or an object with any of
/// `label|name|reason|text|description` and optionally `delta|points|impact`.
struct FlexibleFactor: Decodable {
    let factor: TrustFactor?

    init(from decoder: Decoder) throws {
        if let object = try? decoder.container(keyedBy: DynamicCodingKey.self) {
            let label = firstString(in: object, keys: ["label", "name", "reason", "text", "description"])
            let points = firstNumber(in: object, keys: ["delta", "points", "impact"])
            if let label {
                factor = TrustFactor(label: label, points: points)
            } else {
                factor = nil
            }
        } else if let text = try? decoder.singleValueContainer().decode(String.self), let label = nonBlank(text) {
            factor = TrustFactor(label: label, points: nil)
        } else {
            factor = nil
        }
    }
}

/// Reads factors under the first of `keys` that yields any. Accepts an array
/// of strings/objects, or a `{label: points}` map (the shape of
/// `GET /devices/{id}/trust`).
private func decodeFactors(in object: KeyedDecodingContainer<DynamicCodingKey>, keys: [String]) -> [TrustFactor] {
    for name in keys {
        guard let key = DynamicCodingKey(stringValue: name), object.contains(key) else { continue }
        if let list = try? object.decode(LossyArray<FlexibleFactor>.self, forKey: key) {
            let factors = list.elements.compactMap { $0.factor }
            if !factors.isEmpty { return factors }
        }
        if let map = try? object.decode([String: Double].self, forKey: key) {
            let factors = factorsFromMap(map)
            if !factors.isEmpty { return factors }
        }
    }
    return []
}

func factorsFromMap(_ map: [String: Double]) -> [TrustFactor] {
    let factors = map.map { TrustFactor(label: $0.key, points: Int($0.value.rounded())) }
    return factors.sorted { lhs, rhs in
        let left = abs(lhs.points ?? 0)
        let right = abs(rhs.points ?? 0)
        if left != right { return left > right }
        return lhs.label < rhs.label
    }
}

/// `trust` object on a device (or the body of `GET /devices/{id}/trust`).
struct TrustInfo: Decodable, Equatable {
    var score: Int?
    var factors: [TrustFactor]

    init(score: Int? = nil, factors: [TrustFactor] = []) {
        self.score = score
        self.factors = factors
    }

    init(from decoder: Decoder) throws {
        let object = try decoder.container(keyedBy: DynamicCodingKey.self)
        score = firstNumber(in: object, keys: ["score"])
        factors = decodeFactors(in: object, keys: ["factors", "reasons"])
    }
}

// MARK: - Grade and summary extras

/// Optional server-side household grade: a bare letter string, or an object
/// with `letter|grade` and `reasons|breakdown|factors`.
struct GradeInfo: Decodable, Equatable {
    var letter: String?
    var reasons: [String]

    init(letter: String?, reasons: [String] = []) {
        self.letter = letter
        self.reasons = reasons
    }

    init(from decoder: Decoder) throws {
        if let object = try? decoder.container(keyedBy: DynamicCodingKey.self) {
            letter = firstString(in: object, keys: ["letter", "grade"])
            reasons = decodeFactors(in: object, keys: ["reasons", "breakdown", "factors"]).map { $0.displayText }
        } else {
            let single = try decoder.singleValueContainer()
            letter = nonBlank(try single.decode(String.self))
            reasons = []
        }
    }
}

private enum SummaryExtrasKeys: String, CodingKey {
    case grade
    case threatsBlocked = "threats_blocked"
    case trackersBlocked = "trackers_blocked"
}

/// The optional fields other overhaul groups add to Status / Snapshot /
/// Dashboard. All absent on an older appliance.
struct SummaryExtras: Equatable {
    var grade: GradeInfo?
    var threatsBlocked: Int?
    var trackersBlocked: Int?

    init(grade: GradeInfo? = nil, threatsBlocked: Int? = nil, trackersBlocked: Int? = nil) {
        self.grade = grade
        self.threatsBlocked = threatsBlocked
        self.trackersBlocked = trackersBlocked
    }

    /// Never fails: anything missing or malformed just stays nil.
    init(decoding decoder: Decoder) {
        self.init()
        if let container = try? decoder.container(keyedBy: SummaryExtrasKeys.self) {
            grade = container.lenient(GradeInfo.self, .grade)
            threatsBlocked = container.lenient(Int.self, .threatsBlocked)
            trackersBlocked = container.lenient(Int.self, .trackersBlocked)
        }
    }

    /// Keeps this value's fields, filling gaps from `other`.
    func filled(with other: SummaryExtras) -> SummaryExtras {
        SummaryExtras(
            grade: grade ?? other.grade,
            threatsBlocked: threatsBlocked ?? other.threatsBlocked,
            trackersBlocked: trackersBlocked ?? other.trackersBlocked
        )
    }
}

// MARK: - GET /status

struct Status: Decodable, Equatable {
    let deviceCount: Int
    let openAlertCount: Int
    /// Nil when the appliance has not reported a score.
    let securityScore: Int?
    let dnsEnabled: Bool
    let blocklistDomains: Int
    let extras: SummaryExtras

    enum CodingKeys: String, CodingKey {
        case deviceCount = "device_count"
        case openAlertCount = "open_alert_count"
        case securityScore = "security_score"
        case dnsEnabled = "dns_enabled"
        case blocklistDomains = "blocklist_domains"
    }

    init(
        deviceCount: Int,
        openAlertCount: Int,
        securityScore: Int?,
        dnsEnabled: Bool,
        blocklistDomains: Int,
        extras: SummaryExtras = SummaryExtras()
    ) {
        self.deviceCount = deviceCount
        self.openAlertCount = openAlertCount
        self.securityScore = securityScore
        self.dnsEnabled = dnsEnabled
        self.blocklistDomains = blocklistDomains
        self.extras = extras
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        deviceCount = container.lenient(Int.self, .deviceCount) ?? 0
        openAlertCount = container.lenient(Int.self, .openAlertCount) ?? 0
        securityScore = container.lenient(Int.self, .securityScore)
        dnsEnabled = container.lenient(Bool.self, .dnsEnabled) ?? false
        blocklistDomains = container.lenient(Int.self, .blocklistDomains) ?? 0
        extras = SummaryExtras(decoding: decoder)
    }
}

// MARK: - Device

/// A device row as returned by `GET /devices` and embedded in
/// `GET /dashboard` and the websocket snapshot push.
///
/// Decoding is lenient: only `id` is required. Every other field defaults
/// (`device_type` "unknown", `trust_score` 50, `is_authorized` 0, empty
/// timestamps) so one odd row never breaks a whole frame, and blank
/// `hostname` / `display_name` strings count as null.
///
/// Deliberately omits `fingerprint`: present in the real JSON, unused by any
/// screen. `Codable`'s default decoding behavior ignores unrecognized keys.
struct Device: Decodable, Identifiable, Equatable {
    let id: Int
    let mac: String
    let ip: String?
    let hostname: String?
    /// The household's own name for the device (preferred when present).
    let displayName: String?
    /// The maker as people say it (`vendor_name`, "Apple"), or the raw registry
    /// text (`vendor`, "Apple, Inc.") from appliances that don't send that.
    let vendor: String?
    let model: String?
    let deviceType: String
    let fingerprintConfidence: Double
    let openPorts: [Int]
    let services: [String]
    let discoverySources: [String]
    let trustScore: Int
    let isAuthorized: Int
    let firstSeen: String
    let lastSeen: String
    /// Optional trust breakdown embedded by newer appliances.
    let trust: TrustInfo?

    enum CodingKeys: String, CodingKey {
        case id, mac, ip, hostname, vendor, model, services, trust
        case displayName = "display_name"
        case vendorName = "vendor_name"
        case deviceType = "device_type"
        case fingerprintConfidence = "fingerprint_confidence"
        case openPorts = "open_ports"
        case discoverySources = "discovery_sources"
        case trustScore = "trust_score"
        case isAuthorized = "is_authorized"
        case firstSeen = "first_seen"
        case lastSeen = "last_seen"
    }

    init(
        id: Int,
        mac: String = "",
        ip: String? = nil,
        hostname: String? = nil,
        displayName: String? = nil,
        vendor: String? = nil,
        model: String? = nil,
        deviceType: String = "unknown",
        fingerprintConfidence: Double = 0,
        openPorts: [Int] = [],
        services: [String] = [],
        discoverySources: [String] = [],
        trustScore: Int = 50,
        isAuthorized: Int = 0,
        firstSeen: String = "",
        lastSeen: String = "",
        trust: TrustInfo? = nil
    ) {
        self.id = id
        self.mac = mac
        self.ip = ip
        self.hostname = nonBlank(hostname)
        self.displayName = nonBlank(displayName)
        self.vendor = nonBlank(vendor)
        self.model = nonBlank(model)
        self.deviceType = deviceType
        self.fingerprintConfidence = fingerprintConfidence
        self.openPorts = openPorts
        self.services = services
        self.discoverySources = discoverySources
        self.trustScore = trustScore
        self.isAuthorized = isAuthorized
        self.firstSeen = firstSeen
        self.lastSeen = lastSeen
        self.trust = trust
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decode(Int.self, forKey: .id)
        mac = container.lenient(String.self, .mac) ?? ""
        ip = nonBlank(container.lenient(String.self, .ip))
        hostname = nonBlank(container.lenient(String.self, .hostname))
        displayName = nonBlank(container.lenient(String.self, .displayName))
        vendor = nonBlank(container.lenient(String.self, .vendorName))
            ?? nonBlank(container.lenient(String.self, .vendor))
        model = nonBlank(container.lenient(String.self, .model))
        deviceType = nonBlank(container.lenient(String.self, .deviceType)) ?? "unknown"
        fingerprintConfidence = container.lenient(Double.self, .fingerprintConfidence) ?? 0
        openPorts = container.lenient([Int].self, .openPorts) ?? []
        services = container.lenient([String].self, .services) ?? []
        discoverySources = container.lenient([String].self, .discoverySources) ?? []
        trustScore = container.lenient(Int.self, .trustScore) ?? 50
        isAuthorized = container.lenient(Int.self, .isAuthorized) ?? 0
        firstSeen = container.lenient(String.self, .firstSeen) ?? ""
        lastSeen = container.lenient(String.self, .lastSeen) ?? ""
        trust = container.lenient(TrustInfo.self, .trust)
    }

    var firstSeenDate: Date? { HomeRadarDateParsing.parse(firstSeen) }
    var lastSeenDate: Date? { HomeRadarDateParsing.parse(lastSeen) }

    /// The name to show: the household's own name, then the network name,
    /// model, vendor, and finally a friendly generic name.
    var friendlyName: String {
        if let displayName { return displayName }
        if let hostname { return hostname }
        if let model { return model }
        if let vendor { return vendor }
        if deviceType.isEmpty || deviceType == "unknown" { return "Unknown device" }
        return "\(deviceTypeLabel(deviceType)) (unnamed)"
    }

    /// Trust score to display: the embedded trust object wins when present.
    var effectiveTrustScore: Int { trust?.score ?? trustScore }
}

/// Device authorization states, mirroring the backend's `is_authorized` int
/// column (0 = pending, 1 = authorized, 2 = blocked).
enum DeviceAuthorizationState: Int {
    case pending = 0
    case authorized = 1
    case blocked = 2
}

// MARK: - Alert

/// An alert row as returned by `GET /alerts`, `GET /dashboard`, and the
/// websocket snapshot. On every one of those paths the backend serializes
/// straight from a SQLite row with no Pydantic model in between, so
/// `is_resolved` arrives as a raw JSON int (`0`/`1`) -- NOT a boolean.
///
/// Do NOT reuse this type for the `PATCH /alerts/{id}` response: that one
/// endpoint goes through a real Pydantic model and returns `is_resolved` as
/// a genuine JSON boolean. Use `AlertResolveResult` for that response.
///
/// Decoding is lenient: only `id` is required. `explanation` and
/// `recommended_action` are optional server-provided copy.
struct Alert: Decodable, Identifiable, Equatable {
    let id: Int
    let deviceId: Int?
    let severity: String
    let title: String
    let description: String?
    let isResolved: Int
    let createdAt: String
    let explanation: String?
    let recommendedAction: String?

    enum CodingKeys: String, CodingKey {
        case id
        case deviceId = "device_id"
        case severity, title, description
        case isResolved = "is_resolved"
        case createdAt = "created_at"
        case explanation
        case recommendedAction = "recommended_action"
    }

    init(
        id: Int,
        deviceId: Int?,
        severity: String,
        title: String,
        description: String?,
        isResolved: Int,
        createdAt: String,
        explanation: String? = nil,
        recommendedAction: String? = nil
    ) {
        self.id = id
        self.deviceId = deviceId
        self.severity = severity
        self.title = title
        self.description = description
        self.isResolved = isResolved
        self.createdAt = createdAt
        self.explanation = nonBlank(explanation)
        self.recommendedAction = nonBlank(recommendedAction)
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decode(Int.self, forKey: .id)
        deviceId = container.lenient(Int.self, .deviceId)
        severity = nonBlank(container.lenient(String.self, .severity)) ?? "info"
        title = nonBlank(container.lenient(String.self, .title)) ?? "Alert"
        description = container.lenient(String.self, .description)
        if let flag = container.lenient(Int.self, .isResolved) {
            isResolved = flag
        } else if let flag = container.lenient(Bool.self, .isResolved) {
            isResolved = flag ? 1 : 0
        } else {
            isResolved = 0
        }
        createdAt = container.lenient(String.self, .createdAt) ?? ""
        explanation = nonBlank(container.lenient(String.self, .explanation))
        recommendedAction = nonBlank(container.lenient(String.self, .recommendedAction))
    }

    var createdAtDate: Date? { HomeRadarDateParsing.parse(createdAt) }
}

/// The response body of `PATCH /alerts/{id}`, which -- unlike every other
/// alert response in this API -- goes through a real Pydantic model and
/// therefore serializes `is_resolved` as a genuine JSON boolean, not an int.
struct AlertResolveResult: Codable, Equatable {
    let id: Int
    let isResolved: Bool

    enum CodingKeys: String, CodingKey {
        case id
        case isResolved = "is_resolved"
    }
}

// MARK: - GET /dashboard

/// Omits `traffic`/`inventory`: present in the real JSON, unused this pass.
/// `devices` and `alerts` are decoded element by element, so a bad row is
/// dropped instead of failing the whole response.
struct Dashboard: Decodable, Equatable {
    let status: Status
    let devices: [Device]
    let alerts: [Alert]
    let extras: SummaryExtras

    enum CodingKeys: String, CodingKey {
        case status, devices, alerts
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let status = try container.decode(Status.self, forKey: .status)
        self.status = status
        devices = container.lenient(LossyArray<Device>.self, .devices)?.elements ?? []
        alerts = container.lenient(LossyArray<Alert>.self, .alerts)?.elements ?? []
        extras = SummaryExtras(decoding: decoder).filled(with: status.extras)
    }
}

// MARK: - Websocket snapshot

/// The smaller status shape embedded in the websocket snapshot push. This
/// is NOT the same shape as the REST `Status` above -- it omits
/// `dns_enabled`/`blocklist_domains` -- so it gets its own type rather than
/// being conflated with `Status`.
struct SnapshotStatus: Decodable, Equatable {
    let deviceCount: Int
    let openAlertCount: Int
    /// Nil until the appliance has computed a score.
    let securityScore: Int?
    let extras: SummaryExtras

    enum CodingKeys: String, CodingKey {
        case deviceCount = "device_count"
        case openAlertCount = "open_alert_count"
        case securityScore = "security_score"
    }

    init(deviceCount: Int, openAlertCount: Int, securityScore: Int?, extras: SummaryExtras = SummaryExtras()) {
        self.deviceCount = deviceCount
        self.openAlertCount = openAlertCount
        self.securityScore = securityScore
        self.extras = extras
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        deviceCount = container.lenient(Int.self, .deviceCount) ?? 0
        openAlertCount = container.lenient(Int.self, .openAlertCount) ?? 0
        securityScore = container.lenient(Int.self, .securityScore)
        extras = SummaryExtras(decoding: decoder)
    }
}

/// A full-state push frame sent over the dashboard websocket roughly every
/// 3 seconds, with no client message required to receive it.
struct SnapshotMessage: Decodable, Equatable {
    let type: String
    let status: SnapshotStatus
    let devices: [Device]
    let alerts: [Alert]
    /// Grade / blocked counters, from the frame itself or its `status`.
    let extras: SummaryExtras

    enum CodingKeys: String, CodingKey {
        case type, status, devices, alerts
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        type = container.lenient(String.self, .type) ?? ""
        let status = try container.decode(SnapshotStatus.self, forKey: .status)
        self.status = status
        devices = container.lenient(LossyArray<Device>.self, .devices)?.elements ?? []
        alerts = container.lenient(LossyArray<Alert>.self, .alerts)?.elements ?? []
        extras = SummaryExtras(decoding: decoder).filled(with: status.extras)
    }
}

// MARK: - GET /settings, PATCH /settings

struct Settings: Codable, Equatable {
    let householdName: String
    let digestEmail: String
    let dnsUpstream: String
    let notificationsEnabled: Bool
    let dnsEnabled: Bool
    let setupComplete: Bool

    enum CodingKeys: String, CodingKey {
        case householdName = "household_name"
        case digestEmail = "digest_email"
        case dnsUpstream = "dns_upstream"
        case notificationsEnabled = "notifications_enabled"
        case dnsEnabled = "dns_enabled"
        case setupComplete = "setup_complete"
    }
}

/// Body for `PATCH /settings`. All fields optional so only the fields the
/// user actually changed are sent -- Swift's synthesized `Encodable`
/// conformance calls `encodeIfPresent` for `Optional`-typed stored
/// properties, so a `nil` field is omitted from the JSON entirely rather
/// than encoded as `null`.
///
/// `notificationsEnabled` is the appliance-wide flag. This app never sets it:
/// phone notification preferences are per-phone (see `PhonePreferences`).
struct SettingsUpdateRequest: Encodable {
    var householdName: String?
    var digestEmail: String?
    var dnsUpstream: String?
    var notificationsEnabled: Bool?

    enum CodingKeys: String, CodingKey {
        case householdName = "household_name"
        case digestEmail = "digest_email"
        case dnsUpstream = "dns_upstream"
        case notificationsEnabled = "notifications_enabled"
    }
}

// MARK: - GET /health

struct DiskHealth: Decodable, Equatable {
    let freeBytes: Int64?
    let totalBytes: Int64?
    let freePercent: Double?

    enum CodingKeys: String, CodingKey {
        case freeBytes = "free_bytes"
        case totalBytes = "total_bytes"
        case freePercent = "free_percent"
    }

    init(freeBytes: Int64? = nil, totalBytes: Int64? = nil, freePercent: Double? = nil) {
        self.freeBytes = freeBytes
        self.totalBytes = totalBytes
        self.freePercent = freePercent
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        freeBytes = container.lenient(Int64.self, .freeBytes)
        totalBytes = container.lenient(Int64.self, .totalBytes)
        freePercent = container.lenient(Double.self, .freePercent)
    }
}

struct DNSHealth: Decodable, Equatable {
    let enabled: Bool?
    let listen: String?
    let upstream: String?
    let listening: Bool?

    enum CodingKeys: String, CodingKey {
        case enabled, listen, upstream, listening
    }

    init(enabled: Bool? = nil, listen: String? = nil, upstream: String? = nil, listening: Bool? = nil) {
        self.enabled = enabled
        self.listen = listen
        self.upstream = upstream
        self.listening = listening
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        enabled = container.lenient(Bool.self, .enabled)
        listen = container.lenient(String.self, .listen)
        upstream = container.lenient(String.self, .upstream)
        listening = container.lenient(Bool.self, .listening)
    }
}

/// The real `GET /health` shape: status, database, disk, dns,
/// last_device_seen, last_blocklist_update, backup_count, warnings[].
/// Everything is optional so an older or newer appliance still decodes.
struct Health: Decodable, Equatable {
    let status: String?
    let database: String?
    let disk: DiskHealth?
    let dns: DNSHealth?
    let lastDeviceSeen: String?
    let lastBlocklistUpdate: String?
    let backupCount: Int?
    let warnings: [String]

    enum CodingKeys: String, CodingKey {
        case status, database, disk, dns, warnings
        case lastDeviceSeen = "last_device_seen"
        case lastBlocklistUpdate = "last_blocklist_update"
        case backupCount = "backup_count"
    }

    init(
        status: String? = nil,
        database: String? = nil,
        disk: DiskHealth? = nil,
        dns: DNSHealth? = nil,
        lastDeviceSeen: String? = nil,
        lastBlocklistUpdate: String? = nil,
        backupCount: Int? = nil,
        warnings: [String] = []
    ) {
        self.status = status
        self.database = database
        self.disk = disk
        self.dns = dns
        self.lastDeviceSeen = lastDeviceSeen
        self.lastBlocklistUpdate = lastBlocklistUpdate
        self.backupCount = backupCount
        self.warnings = warnings
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        status = container.lenient(String.self, .status)
        database = container.lenient(String.self, .database)
        disk = container.lenient(DiskHealth.self, .disk)
        dns = container.lenient(DNSHealth.self, .dns)
        lastDeviceSeen = container.lenient(String.self, .lastDeviceSeen)
        lastBlocklistUpdate = container.lenient(String.self, .lastBlocklistUpdate)
        backupCount = container.lenient(Int.self, .backupCount)
        warnings = container.lenient([String].self, .warnings) ?? []
    }
}

// MARK: - Protection (GET /protection/status)

/// How well the home is covered, from the `level` string.
enum ProtectionLevel: Equatable {
    case protected, partial, unprotected, off, unknown

    init(_ raw: String?) {
        switch raw?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() {
        case "protected": self = .protected
        case "partial": self = .partial
        case "unprotected": self = .unprotected
        case "off": self = .off
        default: self = .unknown
        }
    }

    /// A word to show beside the colour, so colour is never the only cue.
    var label: String {
        switch self {
        case .protected: return "Protected"
        case .partial: return "Partly protected"
        case .unprotected: return "Not protected"
        case .off: return "Off"
        case .unknown: return "Unknown"
        }
    }
}

/// The `GET /protection/status` summary (see backend/protection.py). Every
/// field is optional so an older or newer appliance still decodes; the
/// per-device list is not modelled.
struct ProtectionStatus: Decodable, Equatable {
    let level: String?
    let protectedDevices: Int?
    let totalDevices: Int?
    let headline: String?

    enum CodingKeys: String, CodingKey {
        case level, headline
        case protectedDevices = "protected_devices"
        case totalDevices = "total_devices"
    }

    init(level: String? = nil, protectedDevices: Int? = nil, totalDevices: Int? = nil, headline: String? = nil) {
        self.level = level
        self.protectedDevices = protectedDevices
        self.totalDevices = totalDevices
        self.headline = headline
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        level = container.lenient(String.self, .level)
        protectedDevices = container.lenient(Int.self, .protectedDevices)
        totalDevices = container.lenient(Int.self, .totalDevices)
        headline = container.lenient(String.self, .headline)
    }

    var levelKind: ProtectionLevel { ProtectionLevel(level) }

    /// The appliance's headline, or a plain fallback when it didn't send one.
    var displayHeadline: String {
        if let text = nonBlank(headline) { return text }
        switch levelKind {
        case .protected: return "Your devices are protected."
        case .partial: return "Some devices are not protected."
        case .unprotected: return "Your devices are not protected."
        case .off: return "Protection is turned off."
        case .unknown: return "Protection status is unknown."
        }
    }

    /// "3 of 5 devices protected", for when the appliance sent counts but no
    /// headline. Nil when it sent a headline (which already carries the counts)
    /// or didn't send both counts.
    var coverageLine: String? {
        guard nonBlank(headline) == nil else { return nil }
        guard let covered = protectedDevices, let total = totalDevices, covered >= 0, total > 0 else { return nil }
        return "\(covered) of \(total) \(total == 1 ? "device" : "devices") protected"
    }
}

// MARK: - Device policy (GET/PUT /devices/{id}/policy)

/// A device's internet policy. `PUT` replaces the whole policy, so callers
/// fetch the current one, change `internetEnabled`, and send it all back.
struct DevicePolicy: Codable, Equatable {
    var internetEnabled: Bool
    var blockStart: String?
    var blockEnd: String?
    var blockedDomains: [String]
    var allowedDomains: [String]

    enum CodingKeys: String, CodingKey {
        case internetEnabled = "internet_enabled"
        case blockStart = "block_start"
        case blockEnd = "block_end"
        case blockedDomains = "blocked_domains"
        case allowedDomains = "allowed_domains"
    }

    init(
        internetEnabled: Bool = true,
        blockStart: String? = nil,
        blockEnd: String? = nil,
        blockedDomains: [String] = [],
        allowedDomains: [String] = []
    ) {
        self.internetEnabled = internetEnabled
        self.blockStart = blockStart
        self.blockEnd = blockEnd
        self.blockedDomains = blockedDomains
        self.allowedDomains = allowedDomains
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        internetEnabled = container.lenient(Bool.self, .internetEnabled) ?? true
        blockStart = nonBlank(container.lenient(String.self, .blockStart))
        blockEnd = nonBlank(container.lenient(String.self, .blockEnd))
        blockedDomains = container.lenient([String].self, .blockedDomains) ?? []
        allowedDomains = container.lenient([String].self, .allowedDomains) ?? []
    }
}

// MARK: - Pairing

/// `POST /pair/start` response.
struct PairStartResult: Codable, Equatable {
    let code: String
    let expiresIn: Int

    enum CodingKeys: String, CodingKey {
        case code
        case expiresIn = "expires_in"
    }
}

/// `POST /pair/claim` request body.
struct PairClaimRequest: Encodable {
    let code: String
}

/// `POST /pair/claim` response.
struct PairClaimResult: Codable, Equatable {
    let token: String
}

// MARK: - Devices / Alerts mutation bodies

/// `PATCH /devices/{id}/authorization` request body.
struct DeviceAuthorizationRequest: Encodable {
    let state: Int
}

/// `PATCH /alerts/{id}` request body.
struct AlertResolveRequest: Encodable {
    let resolved: Bool
}
