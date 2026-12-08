package com.homeradar.core

import com.homeradar.core.model.Alert
import com.homeradar.core.model.AlertResolveResult
import com.homeradar.core.model.Device
import com.homeradar.core.model.HomeRadarJson
import com.homeradar.core.model.ProtectionLevel
import com.homeradar.core.model.ProtectionStatus
import kotlinx.serialization.SerializationException
import kotlinx.serialization.decodeFromString
import kotlinx.serialization.json.Json
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Test
import java.time.OffsetDateTime

class ApiModelsDecodingTest {

    // (a) Alert.is_resolved is a raw JSON int (0/1) on every GET/list/dashboard/websocket path.
    @Test
    fun `Alert decodes is_resolved as a raw int, not a boolean`() {
        val fixture = """
            {
                "id": 42,
                "device_id": 7,
                "severity": "high",
                "title": "New device joined the network",
                "description": "Unrecognized MAC address seen for the first time",
                "is_resolved": 0,
                "created_at": "2026-07-28T12:34:56.789012+00:00"
            }
        """.trimIndent()

        val alert = HomeRadarJson.decodeFromString<Alert>(fixture)

        assertEquals(0, alert.is_resolved)
        assertEquals(42, alert.id)
        assertEquals("high", alert.severity)
    }

    // (b) PATCH /alerts/{id} specifically returns is_resolved as a real JSON boolean,
    // via a genuinely different Pydantic-backed response shape.
    @Test
    fun `AlertResolveResult decodes is_resolved as a real boolean`() {
        val fixture = """{"id": 42, "is_resolved": true}"""

        val result = HomeRadarJson.decodeFromString<AlertResolveResult>(fixture)

        assertEquals(42, result.id)
        assertEquals(true, result.is_resolved)
    }

    // (c) Device JSON with an extra, undeclared "fingerprint" object decodes successfully
    // because the shared Json instance has ignoreUnknownKeys = true.
    @Test
    fun `Device tolerates an unmodeled fingerprint field thanks to ignoreUnknownKeys`() {
        val fixture = deviceFixtureWithFingerprint()

        val device = HomeRadarJson.decodeFromString<Device>(fixture)

        assertEquals(1, device.id)
        assertEquals("aa:bb:cc:dd:ee:ff", device.mac)
        assertEquals("router", device.device_type)
    }

    // Negative-control regression guard: the SAME fixture, decoded with a Json instance
    // that does NOT set ignoreUnknownKeys, must throw. This proves the flag on
    // HomeRadarJson is genuinely load-bearing, not decorative.
    @Test
    fun `the same fixture throws SerializationException without ignoreUnknownKeys`() {
        val fixture = deviceFixtureWithFingerprint()
        val strictJson = Json { ignoreUnknownKeys = false }

        assertThrows(SerializationException::class.java) {
            strictJson.decodeFromString<Device>(fixture)
        }
    }

    // Timestamps are modeled as plain String at the decode boundary, but a later UI
    // layer is expected to parse them with OffsetDateTime -- verify that format
    // compatibility empirically rather than assuming it.
    @Test
    fun `first_seen-style timestamps parse with OffsetDateTime`() {
        val timestamp = "2026-07-28T12:34:56.789012+00:00"

        val parsed = OffsetDateTime.parse(timestamp)

        assertEquals(2026, parsed.year)
        assertEquals(7, parsed.monthValue)
        assertEquals(28, parsed.dayOfMonth)
        assertEquals(12, parsed.hour)
        assertEquals(0, parsed.offset.totalSeconds)
    }

    // GET /protection/status: a response captured from the real backend (partial coverage,
    // filtering on), including the fields the app does not model.
    @Test
    fun `ProtectionStatus decodes the real shape and ignores unmodelled fields`() {
        val fixture = """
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
        """.trimIndent()

        val protection = HomeRadarJson.decodeFromString<ProtectionStatus>(fixture)

        assertEquals(ProtectionLevel.PARTIAL, protection.levelKind)
        assertEquals(1, protection.protected_devices)
        assertEquals(3, protection.total_devices)
        assertEquals("1 of your 3 devices are protected. The rest still need to be pointed at Home Radar.", protection.displayHeadline)
        // The appliance's headline already carries the counts, so they are not repeated.
        assertEquals(null, protection.coverageLine)
    }

    // The same route with web filtering turned off: never "protected", whatever the logs say.
    @Test
    fun `ProtectionStatus decodes the real filtering-off shape`() {
        val fixture = """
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
        """.trimIndent()

        val protection = HomeRadarJson.decodeFromString<ProtectionStatus>(fixture)

        assertEquals(ProtectionLevel.OFF, protection.levelKind)
        assertEquals(0, protection.protected_devices)
        assertEquals(
            "Web filtering is turned off, so none of your devices are being protected by Home Radar.",
            protection.displayHeadline,
        )
    }

    @Test
    fun `ProtectionStatus decodes when every field is missing or null`() {
        val empty = HomeRadarJson.decodeFromString<ProtectionStatus>("""{"totally_unrelated": 1}""")
        assertEquals(null, empty.level)
        assertEquals(null, empty.protected_devices)
        assertEquals(null, empty.total_devices)
        assertEquals(null, empty.headline)
        assertEquals(ProtectionLevel.UNKNOWN, empty.levelKind)
        assertEquals("Protection status is unknown.", empty.displayHeadline)
        assertEquals(null, empty.coverageLine)

        val nulls = HomeRadarJson.decodeFromString<ProtectionStatus>(
            """{"level": null, "protected_devices": null, "total_devices": null, "headline": null}"""
        )
        assertEquals(empty, nulls)
    }

    @Test
    fun `ProtectionStatus maps every level and falls back when the headline is blank`() {
        fun of(level: String?) = ProtectionStatus(level = level, headline = "  ")
        assertEquals(ProtectionLevel.PROTECTED, of("protected").levelKind)
        assertEquals(ProtectionLevel.PARTIAL, of("Partial").levelKind)
        assertEquals(ProtectionLevel.UNPROTECTED, of("unprotected").levelKind)
        assertEquals(ProtectionLevel.OFF, of("off").levelKind)
        assertEquals(ProtectionLevel.UNKNOWN, of("something-new").levelKind)
        assertEquals("Protection is turned off.", of("off").displayHeadline)
        assertEquals("1 of 1 device protected", ProtectionStatus(protected_devices = 1, total_devices = 1).coverageLine)
        assertEquals("3 of 5 devices protected", ProtectionStatus(protected_devices = 3, total_devices = 5, headline = " ").coverageLine)
        assertEquals(null, ProtectionStatus(protected_devices = 3, total_devices = 5, headline = "3 of your 5...").coverageLine)
        assertEquals(null, ProtectionStatus(protected_devices = 0, total_devices = 0).coverageLine)
    }

    private fun deviceFixtureWithFingerprint(): String = """
        {
            "id": 1,
            "mac": "aa:bb:cc:dd:ee:ff",
            "ip": "192.168.1.1",
            "hostname": "gateway",
            "vendor": "Acme Networking",
            "model": "Router 3000",
            "device_type": "router",
            "fingerprint_confidence": 0.92,
            "open_ports": [80, 443],
            "services": ["http", "https"],
            "discovery_sources": ["arp", "mdns"],
            "trust_score": 95,
            "is_authorized": 1,
            "first_seen": "2026-07-01T09:00:00.000000+00:00",
            "last_seen": "2026-07-28T12:34:56.789012+00:00",
            "fingerprint": {"foo": "bar"}
        }
    """.trimIndent()
}
