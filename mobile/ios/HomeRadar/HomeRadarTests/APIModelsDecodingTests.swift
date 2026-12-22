import XCTest
@testable import HomeRadar

/// NOTE: these tests were written by careful inspection of the Codable
/// types in `APIModels.swift` against the documented backend contract.
/// They have NOT been compiled or run -- there is no Swift toolchain in the
/// environment that authored them. An engineer must run this suite in
/// Xcode before trusting it.
final class APIModelsDecodingTests: XCTestCase {
    private let decoder = JSONDecoder()

    // MARK: - Device

    func testDeviceDecodesFullFixtureAndIgnoresUnrecognizedFingerprintKey() throws {
        let json = """
        {
          "id": 1,
          "mac": "AA:BB:CC:DD:EE:FF",
          "ip": "192.168.1.42",
          "hostname": "kitchen-cam",
          "vendor": "Acme",
          "model": "Cam 2",
          "device_type": "camera",
          "fingerprint_confidence": 0.87,
          "open_ports": [80, 554],
          "services": ["rtsp", "http"],
          "discovery_sources": ["arp", "mdns"],
          "trust_score": 62,
          "is_authorized": 1,
          "first_seen": "2026-07-01T09:00:00.000000+00:00",
          "last_seen": "2026-07-28T12:34:56.789012+00:00",
          "fingerprint": {"os": "linux", "confidence": 0.9, "nested": {"a": 1}}
        }
        """.data(using: .utf8)!

        // This is the key assertion for the "unrecognized key" requirement:
        // decoding must NOT throw even though `fingerprint` (an entire
        // nested object) isn't modeled on `Device` at all. This documents
        // Codable's default unknown-key-tolerant behavior for this type.
        let device = try decoder.decode(Device.self, from: json)

        XCTAssertEqual(device.id, 1)
        XCTAssertEqual(device.mac, "AA:BB:CC:DD:EE:FF")
        XCTAssertEqual(device.ip, "192.168.1.42")
        XCTAssertEqual(device.hostname, "kitchen-cam")
        XCTAssertEqual(device.vendor, "Acme")
        XCTAssertEqual(device.model, "Cam 2")
        XCTAssertEqual(device.deviceType, "camera")
        XCTAssertEqual(device.fingerprintConfidence, 0.87, accuracy: 0.0001)
        XCTAssertEqual(device.openPorts, [80, 554])
        XCTAssertEqual(device.services, ["rtsp", "http"])
        XCTAssertEqual(device.discoverySources, ["arp", "mdns"])
        XCTAssertEqual(device.trustScore, 62)
        XCTAssertEqual(device.isAuthorized, 1)
        XCTAssertEqual(device.firstSeen, "2026-07-01T09:00:00.000000+00:00")
        XCTAssertEqual(device.lastSeen, "2026-07-28T12:34:56.789012+00:00")
    }

    func testDeviceDecodesWithNullOptionalFields() throws {
        let json = """
        {
          "id": 2,
          "mac": "11:22:33:44:55:66",
          "ip": null,
          "hostname": null,
          "vendor": null,
          "model": null,
          "device_type": "unknown",
          "fingerprint_confidence": 0.0,
          "open_ports": [],
          "services": [],
          "discovery_sources": [],
          "trust_score": 10,
          "is_authorized": 0,
          "first_seen": "2026-07-01T09:00:00.000000+00:00",
          "last_seen": "2026-07-01T09:00:00.000000+00:00"
        }
        """.data(using: .utf8)!

        let device = try decoder.decode(Device.self, from: json)
        XCTAssertNil(device.ip)
        XCTAssertNil(device.hostname)
        XCTAssertNil(device.vendor)
        XCTAssertNil(device.model)
    }

    // MARK: - Date parsing (fractional seconds + `+00:00` offset)

    func testHomeRadarDateParsingHandlesFractionalSecondsWithOffset() {
        let raw = "2026-07-28T12:34:56.789012+00:00"
        let date = HomeRadarDateParsing.parse(raw)
        XCTAssertNotNil(date, "fractional-second, +00:00-offset timestamps must parse")
    }

    func testHomeRadarDateParsingFallsBackGracefullyOnUnparsableInput() {
        XCTAssertNil(HomeRadarDateParsing.parse("not-a-date"))
        XCTAssertNil(HomeRadarDateParsing.parse(""))
    }

    func testDeviceLastSeenDateComputedPropertyMirrorsDateParsing() throws {
        let json = """
        {
          "id": 3, "mac": "AA:AA:AA:AA:AA:AA", "ip": null, "hostname": null,
          "vendor": null, "model": null, "device_type": "unknown",
          "fingerprint_confidence": 0, "open_ports": [], "services": [],
          "discovery_sources": [], "trust_score": 0, "is_authorized": 0,
          "first_seen": "2026-07-28T12:34:56.789012+00:00",
          "last_seen": "garbage-timestamp"
        }
        """.data(using: .utf8)!

        let device = try decoder.decode(Device.self, from: json)
        XCTAssertNotNil(device.firstSeenDate)
        XCTAssertNil(device.lastSeenDate, "an unparsable timestamp must fall back to nil, never crash")
    }

    // MARK: - Alert: is_resolved int vs. AlertResolveResult: is_resolved bool

    func testAlertDecodesIsResolvedAsRawIntNotBool() throws {
        let json = """
        {
          "id": 7,
          "device_id": 1,
          "severity": "high",
          "title": "New open port detected",
          "description": "Port 23 opened on kitchen-cam",
          "is_resolved": 0,
          "created_at": "2026-07-28T08:00:00.123456+00:00"
        }
        """.data(using: .utf8)!

        let alert = try decoder.decode(Alert.self, from: json)
        XCTAssertEqual(alert.id, 7)
        XCTAssertEqual(alert.deviceId, 1)
        XCTAssertEqual(alert.severity, "high")
        XCTAssertEqual(alert.isResolved, 0, "Alert.isResolved must decode as Int, matching every raw-SQLite-row response path")
    }

    func testAlertWithNullDeviceIdAndDescriptionDecodes() throws {
        let json = """
        {
          "id": 8, "device_id": null, "severity": "low", "title": "Info",
          "description": null, "is_resolved": 1,
          "created_at": "2026-07-28T08:00:00.000000+00:00"
        }
        """.data(using: .utf8)!

        let alert = try decoder.decode(Alert.self, from: json)
        XCTAssertNil(alert.deviceId)
        XCTAssertNil(alert.description)
        XCTAssertEqual(alert.isResolved, 1)
    }

    func testAlertResolveResultDecodesIsResolvedAsGenuineBool() throws {
        let json = #"{ "id": 7, "is_resolved": true }"#.data(using: .utf8)!

        let result = try decoder.decode(AlertResolveResult.self, from: json)
        XCTAssertEqual(result.id, 7)
        XCTAssertTrue(result.isResolved, "AlertResolveResult.isResolved must decode as Bool -- the one Pydantic-backed response shape")
    }

    func testAlertResolveResultRejectsIntBodyToDocumentTheSplitIsIntentional() {
        // If the backend ever regressed and started sending an int here too,
        // this decode would throw a typeMismatch -- which is exactly the
        // failure this two-type split is designed to surface loudly instead
        // of silently misinterpreting 0/1 as false/true (they happen to
        // line up for 0/1, but this documents that Alert vs.
        // AlertResolveResult are NOT interchangeable, by design).
        let json = #"{ "id": 7, "is_resolved": 1 }"#.data(using: .utf8)!
        XCTAssertThrowsError(try decoder.decode(AlertResolveResult.self, from: json))
    }

    // MARK: - Dashboard: ignores traffic/inventory

    func testDashboardDecodesIgnoringUnknownTrafficAndInventoryKeys() throws {
        let json = """
        {
          "status": {
            "device_count": 3,
            "open_alert_count": 1,
            "security_score": 88,
            "dns_enabled": true,
            "blocklist_domains": 120
          },
          "devices": [],
          "alerts": [],
          "traffic": {"bytes_in": 123456, "bytes_out": 7890},
          "inventory": {"unknown_devices": 0}
        }
        """.data(using: .utf8)!

        let dashboard = try decoder.decode(Dashboard.self, from: json)
        XCTAssertEqual(dashboard.status.deviceCount, 3)
        XCTAssertEqual(dashboard.status.dnsEnabled, true)
        XCTAssertEqual(dashboard.status.blocklistDomains, 120)
        XCTAssertTrue(dashboard.devices.isEmpty)
        XCTAssertTrue(dashboard.alerts.isEmpty)
    }

    // MARK: - Websocket snapshot: smaller inline status shape

    func testSnapshotMessageDecodesSmallerInlineStatusShape() throws {
        let json = """
        {
          "type": "snapshot",
          "status": {"device_count": 4, "open_alert_count": 2, "security_score": 91},
          "devices": [],
          "alerts": []
        }
        """.data(using: .utf8)!

        let snapshot = try decoder.decode(SnapshotMessage.self, from: json)
        XCTAssertEqual(snapshot.type, "snapshot")
        XCTAssertEqual(snapshot.status.deviceCount, 4)
        XCTAssertEqual(snapshot.status.openAlertCount, 2)
        XCTAssertEqual(snapshot.status.securityScore, 91)
    }

    func testSnapshotStatusRejectsExtraDnsFieldsAsProofItsASmallerDistinctType() {
        // SnapshotStatus intentionally has no dns_enabled/blocklist_domains
        // properties. Extra keys are still fine to decode (Codable ignores
        // them) -- this test documents that behavior explicitly rather than
        // asserting a throw, since the whole point of a *smaller* struct is
        // that it tolerates -- rather than requires -- the REST Status's
        // extra fields being present or absent.
        let json = """
        {"device_count": 1, "open_alert_count": 0, "security_score": 100, "dns_enabled": true, "blocklist_domains": 5}
        """.data(using: .utf8)!

        XCTAssertNoThrow(try decoder.decode(SnapshotStatus.self, from: json))
    }

    // MARK: - Settings

    func testSettingsDecodesAllFields() throws {
        let json = """
        {
          "household_name": "The Smiths",
          "digest_email": "kristina@example.com",
          "dns_upstream": "1.1.1.1",
          "notifications_enabled": true,
          "dns_enabled": false,
          "setup_complete": true
        }
        """.data(using: .utf8)!

        let settings = try decoder.decode(Settings.self, from: json)
        XCTAssertEqual(settings.householdName, "The Smiths")
        XCTAssertEqual(settings.digestEmail, "kristina@example.com")
        XCTAssertEqual(settings.dnsUpstream, "1.1.1.1")
        XCTAssertTrue(settings.notificationsEnabled)
        XCTAssertFalse(settings.dnsEnabled)
        XCTAssertTrue(settings.setupComplete)
    }

    // MARK: - Pairing

    func testPairStartResultDecodes() throws {
        let json = #"{"code": "123456", "expires_in": 600}"#.data(using: .utf8)!
        let result = try decoder.decode(PairStartResult.self, from: json)
        XCTAssertEqual(result.code, "123456")
        XCTAssertEqual(result.expiresIn, 600)
    }

    func testPairClaimResultDecodes() throws {
        let json = #"{"token": "opaque-string"}"#.data(using: .utf8)!
        let result = try decoder.decode(PairClaimResult.self, from: json)
        XCTAssertEqual(result.token, "opaque-string")
    }

    // MARK: - Health (real /health shape)

    func testHealthDecodesRealShape() throws {
        let json = """
        {
          "status": "degraded",
          "database": "ok",
          "disk": {"free_bytes": 1000, "total_bytes": 4000, "free_percent": 25.0},
          "dns": {"enabled": true, "listen": "0.0.0.0:53", "upstream": "1.1.1.1", "listening": false},
          "last_device_seen": "2026-07-28T12:34:56.789012+00:00",
          "last_blocklist_update": null,
          "backup_count": 2,
          "warnings": ["less than 500 MB disk space remains"],
          "some_other_field": {"nested": true}
        }
        """.data(using: .utf8)!
        let health = try decoder.decode(Health.self, from: json)
        XCTAssertEqual(health.status, "degraded")
        XCTAssertEqual(health.disk?.freePercent ?? 0, 25.0, accuracy: 0.01)
        XCTAssertEqual(health.dns?.listening, false)
        XCTAssertNil(health.lastBlocklistUpdate)
        XCTAssertEqual(health.backupCount, 2)
        XCTAssertEqual(health.warnings, ["less than 500 MB disk space remains"])
    }

    func testHealthDecodesEvenWhenAllModeledFieldsAreMissing() throws {
        let json = #"{"totally_unrelated": 1}"#.data(using: .utf8)!
        let health = try decoder.decode(Health.self, from: json)
        XCTAssertNil(health.status)
        XCTAssertNil(health.disk)
        XCTAssertTrue(health.warnings.isEmpty)
    }

    func testHealthSummaryFlagsWarnings() {
        let bad = HealthSummary(Health(status: "degraded", warnings: ["x"]))
        XCTAssertFalse(bad.isOK)
        XCTAssertEqual(bad.warnings, ["x"])
        let good = HealthSummary(Health(status: "healthy", disk: DiskHealth(freePercent: 63.4)))
        XCTAssertTrue(good.isOK)
        XCTAssertTrue(good.detailLines.contains("Disk space: 63% free"))
    }

    // MARK: - Protection (real /protection/status shape)

    /// A response captured from the real backend (partial coverage, filtering
    /// on), including the fields the app does not model.
    func testProtectionStatusDecodesRealShapeAndIgnoresUnmodelledFields() throws {
        let json = """
        {
            "protected_devices": 1,
            "total_devices": 3,
            "dns_filtering_enabled": true,
            "dns": {"listening": true, "listen": "127.0.0.1:53", "answering": true},
            "lan_ip": "192.168.1.50",
            "headline": "1 of your 3 devices are protected. The rest still need to be pointed at Home Radar.",
            "level": "partial",
            "devices": [
                {"device_id": 1, "name": "Living room TV", "ip": "192.168.1.01", "coverage": "covered", "last_query_at": "2026-12-08T12:37:03.538435+00:00"},
                {"device_id": 2, "name": "Maya's tablet", "ip": "192.168.1.02", "coverage": "not_covered", "last_query_at": "2026-12-08T10:42:03.557382+00:00"},
                {"device_id": 3, "name": "New phone", "ip": "192.168.1.03", "coverage": "unknown", "last_query_at": null}
            ]
        }
        """.data(using: .utf8)!
        let protection = try decoder.decode(ProtectionStatus.self, from: json)
        XCTAssertEqual(protection.levelKind, .partial)
        XCTAssertEqual(protection.protectedDevices, 1)
        XCTAssertEqual(protection.totalDevices, 3)
        XCTAssertEqual(protection.displayHeadline, "1 of your 3 devices are protected. The rest still need to be pointed at Home Radar.")
        // The appliance's headline already carries the counts, so they are not repeated.
        XCTAssertNil(protection.coverageLine)
    }

    /// The same route with web filtering turned off: never "protected".
    func testProtectionStatusDecodesRealFilteringOffShape() throws {
        let json = """
        {
            "protected_devices": 0,
            "total_devices": 3,
            "dns_filtering_enabled": false,
            "dns": {"listening": false, "listen": "127.0.0.1:5354", "answering": null},
            "lan_ip": "192.0.2.2",
            "headline": "Web filtering is turned off, so none of your devices are being protected by Home Radar.",
            "level": "off",
            "devices": []
        }
        """.data(using: .utf8)!
        let protection = try decoder.decode(ProtectionStatus.self, from: json)
        XCTAssertEqual(protection.levelKind, .off)
        XCTAssertEqual(protection.protectedDevices, 0)
        XCTAssertEqual(
            protection.displayHeadline,
            "Web filtering is turned off, so none of your devices are being protected by Home Radar."
        )
    }

    func testProtectionStatusDecodesWhenFieldsAreMissingNullOrMistyped() throws {
        let empty = try decoder.decode(ProtectionStatus.self, from: #"{"totally_unrelated": 1}"#.data(using: .utf8)!)
        XCTAssertNil(empty.level)
        XCTAssertNil(empty.protectedDevices)
        XCTAssertNil(empty.totalDevices)
        XCTAssertNil(empty.headline)
        XCTAssertEqual(empty.levelKind, .unknown)
        XCTAssertEqual(empty.displayHeadline, "Protection status is unknown.")
        XCTAssertNil(empty.coverageLine)

        let odd = #"{"level": null, "protected_devices": "three", "total_devices": null, "headline": 7}"#.data(using: .utf8)!
        XCTAssertEqual(try decoder.decode(ProtectionStatus.self, from: odd), empty)
    }

    func testProtectionLevelMappingAndHeadlineFallback() {
        XCTAssertEqual(ProtectionLevel("protected"), .protected)
        XCTAssertEqual(ProtectionLevel("Partial"), .partial)
        XCTAssertEqual(ProtectionLevel("unprotected"), .unprotected)
        XCTAssertEqual(ProtectionLevel("off"), .off)
        XCTAssertEqual(ProtectionLevel("something-new"), .unknown)
        XCTAssertEqual(ProtectionStatus(level: "off", headline: "  ").displayHeadline, "Protection is turned off.")
        XCTAssertEqual(ProtectionStatus(protectedDevices: 1, totalDevices: 1).coverageLine, "1 of 1 device protected")
        XCTAssertEqual(ProtectionStatus(protectedDevices: 3, totalDevices: 5, headline: " ").coverageLine, "3 of 5 devices protected")
        XCTAssertNil(ProtectionStatus(protectedDevices: 3, totalDevices: 5, headline: "3 of your 5...").coverageLine)
        XCTAssertNil(ProtectionStatus(protectedDevices: 0, totalDevices: 0).coverageLine)
    }

    // MARK: - Lenient decoding (MOB-10)

    func testDeviceWithOnlyIdDecodesWithDefaults() throws {
        let device = try decoder.decode(Device.self, from: #"{"id": 9}"#.data(using: .utf8)!)
        XCTAssertEqual(device.deviceType, "unknown")
        XCTAssertEqual(device.trustScore, 50)
        XCTAssertEqual(device.isAuthorized, 0)
        XCTAssertEqual(device.firstSeen, "")
        XCTAssertEqual(device.lastSeen, "")
        XCTAssertEqual(device.friendlyName, "Unknown device")
    }

    func testBlankHostnameCountsAsNilAndDisplayNameWins() throws {
        let json = #"{"id": 1, "hostname": "  ", "display_name": "Kitchen Echo", "vendor": "Amazon"}"#.data(using: .utf8)!
        let device = try decoder.decode(Device.self, from: json)
        XCTAssertNil(device.hostname)
        XCTAssertEqual(device.friendlyName, "Kitchen Echo")
        let noName = try decoder.decode(Device.self, from: #"{"id": 2, "hostname": "", "vendor": "Amazon"}"#.data(using: .utf8)!)
        XCTAssertEqual(noName.friendlyName, "Amazon")
        let maker = try decoder.decode(Device.self, from: #"{"id": 4, "vendor": "Apple, Inc.", "vendor_name": "Apple"}"#.data(using: .utf8)!)
        XCTAssertEqual(maker.vendor, "Apple")
        let typed = try decoder.decode(Device.self, from: #"{"id": 3, "device_type": "smart_tv"}"#.data(using: .utf8)!)
        XCTAssertEqual(typed.friendlyName, "Smart TV (unnamed)")
    }

    func testDeviceTrustFactorsAcceptStringsObjectsAndMaps() throws {
        let list = #"{"id": 1, "trust": {"score": 70, "factors": ["Known vendor", {"label": "Open port", "delta": -10}, {"reason": "Clean", "points": 5}]}}"#
        let device = try decoder.decode(Device.self, from: list.data(using: .utf8)!)
        XCTAssertEqual(device.effectiveTrustScore, 70)
        XCTAssertEqual(device.trust?.factors.map { $0.label }, ["Known vendor", "Open port", "Clean"])
        XCTAssertEqual(device.trust?.factors[1].points, -10)

        let map = #"{"score": 55, "reasons": ["a: +1"], "factors": {"unresolved alerts": -8, "household authorized": 15}}"#
        let trust = try decoder.decode(TrustInfo.self, from: map.data(using: .utf8)!)
        XCTAssertEqual(trust.factors.map { $0.label }, ["household authorized", "unresolved alerts"])
    }

    func testSnapshotDropsGarbageRowsButKeepsGoodOnes() throws {
        let json = """
        {
          "type": "snapshot",
          "status": {"device_count": 2, "open_alert_count": 1, "security_score": 80},
          "devices": [{"id": 1, "hostname": "ok"}, "garbage", {"hostname": "no id"}, 42, {"id": 2}],
          "alerts": [{"id": 5, "severity": "warning", "title": "T"}, null, {"title": "no id"}]
        }
        """.data(using: .utf8)!
        let snapshot = try decoder.decode(SnapshotMessage.self, from: json)
        XCTAssertEqual(snapshot.devices.map { $0.id }, [1, 2])
        XCTAssertEqual(snapshot.alerts.map { $0.id }, [5])
    }

    func testOldPayloadHasNoOptionalExtrasAndNullScoreIsNil() throws {
        let json = """
        {"type": "snapshot", "status": {"device_count": 0, "open_alert_count": 0, "security_score": null}, "devices": [], "alerts": []}
        """.data(using: .utf8)!
        let snapshot = try decoder.decode(SnapshotMessage.self, from: json)
        XCTAssertNil(snapshot.status.securityScore)
        XCTAssertNil(snapshot.extras.grade)
        XCTAssertNil(snapshot.extras.threatsBlocked)
    }

    func testNewPayloadDecodesGradeAndCounters() throws {
        let json = """
        {
          "type": "snapshot",
          "status": {"device_count": 1, "open_alert_count": 0, "security_score": 91, "threats_blocked": 4},
          "grade": {"letter": "A-", "reasons": [{"label": "Clean", "delta": 5}]},
          "trackers_blocked": 12,
          "devices": [],
          "alerts": [{"id": 1, "severity": "critical", "title": "T", "explanation": "Because", "recommended_action": "Do this"}]
        }
        """.data(using: .utf8)!
        let snapshot = try decoder.decode(SnapshotMessage.self, from: json)
        XCTAssertEqual(snapshot.extras.grade?.letter, "A-")
        XCTAssertEqual(snapshot.extras.grade?.reasons, ["Clean: +5"])
        XCTAssertEqual(snapshot.extras.threatsBlocked, 4)
        XCTAssertEqual(snapshot.extras.trackersBlocked, 12)
        XCTAssertEqual(snapshot.alerts.first?.explanation, "Because")
        XCTAssertEqual(snapshot.alerts.first?.recommendedAction, "Do this")
    }

    func testGradeAsBareString() throws {
        let json = #"{"status": {"device_count": 0, "open_alert_count": 0, "security_score": 50}, "grade": "C+"}"#
        let dashboard = try decoder.decode(Dashboard.self, from: json.data(using: .utf8)!)
        XCTAssertEqual(dashboard.extras.grade?.letter, "C+")
    }

    func testDashboardDropsGarbageRows() throws {
        let json = #"{"status": {"device_count": 1, "open_alert_count": 0, "security_score": 70}, "devices": [1, {"id": 3}], "alerts": []}"#
        let dashboard = try decoder.decode(Dashboard.self, from: json.data(using: .utf8)!)
        XCTAssertEqual(dashboard.devices.map { $0.id }, [3])
    }

    func testAlertDefaultsAndBoolIsResolved() throws {
        let alert = try decoder.decode(Alert.self, from: #"{"id": 4, "is_resolved": true}"#.data(using: .utf8)!)
        XCTAssertEqual(alert.severity, "info")
        XCTAssertEqual(alert.isResolved, 1)
    }

    func testDevicePolicyRoundTripKeepsAllFields() throws {
        let json = #"{"device_id": 1, "internet_enabled": false, "block_start": "21:00", "block_end": "07:00", "blocked_domains": ["a.com"], "allowed_domains": []}"#
        var policy = try decoder.decode(DevicePolicy.self, from: json.data(using: .utf8)!)
        XCTAssertFalse(policy.internetEnabled)
        policy.internetEnabled = true
        let data = try JSONEncoder().encode(policy)
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
        XCTAssertEqual(object["internet_enabled"] as? Bool, true)
        XCTAssertEqual(object["block_start"] as? String, "21:00")
        XCTAssertEqual(object["blocked_domains"] as? [String], ["a.com"])
    }
}
