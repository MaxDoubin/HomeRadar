package com.homeradar.core

import com.homeradar.core.model.Dashboard
import com.homeradar.core.model.DecodeLog
import com.homeradar.core.model.Device
import com.homeradar.core.model.Health
import com.homeradar.core.model.HomeRadarJson
import com.homeradar.core.model.SnapshotMessage
import com.homeradar.core.model.describeFactor
import com.homeradar.core.model.parseServerGrade
import kotlinx.serialization.decodeFromString
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class LenientDecodingTest {

    private val oldPayload = """
        {"type":"snapshot",
         "status":{"device_count":1,"open_alert_count":1,"security_score":88},
         "devices":[{"id":1,"mac":"aa","device_type":"router","trust_score":90,"is_authorized":1,
                     "first_seen":"2026-01-01T00:00:00+00:00","last_seen":"2026-01-01T00:00:00+00:00"}],
         "alerts":[{"id":5,"device_id":1,"severity":"warning","title":"New device joined","description":"x",
                    "is_resolved":0,"created_at":"2026-01-01T00:00:00+00:00"}]}
    """.trimIndent()

    private val newPayload = """
        {"type":"snapshot",
         "status":{"device_count":1,"open_alert_count":1,"security_score":88,
                   "grade":{"letter":"B+","reasons":["One device needs review",{"reason":"DNS is on"}]},
                   "threats_blocked":4,"trackers_blocked":120},
         "devices":[{"id":1,"mac":"aa","hostname":"","display_name":"Kitchen TV","device_type":"tv",
                     "trust":{"score":71,"factors":["Known vendor",{"label":"Open telnet","delta":-12}]}}],
         "alerts":[{"id":5,"severity":"critical","title":"Suspicious connection",
                    "explanation":"Server says hi","recommended_action":"Do the thing","is_resolved":0}]}
    """.trimIndent()

    @Test
    fun `old appliance payload decodes with all new fields absent`() {
        val snap = HomeRadarJson.decodeFromString<SnapshotMessage>(oldPayload)
        assertEquals(88, snap.status.security_score)
        assertNull(snap.status.grade)
        assertNull(snap.status.threats_blocked)
        assertNull(snap.devices[0].display_name)
        assertNull(snap.alerts[0].explanation)
    }

    @Test
    fun `new appliance payload decodes optional fields`() {
        val snap = HomeRadarJson.decodeFromString<SnapshotMessage>(newPayload)
        assertEquals(4, snap.status.threats_blocked)
        assertEquals(120, snap.status.trackers_blocked)
        val grade = parseServerGrade(snap.status.grade)!!
        assertEquals("B+", grade.letter)
        assertEquals(listOf("One device needs review", "DNS is on"), grade.reasons)
        val device = snap.devices[0]
        assertEquals("Kitchen TV", device.display_name)
        assertEquals(71, device.trust?.score)
        assertEquals("Open telnet", describeFactor(device.trust!!.factors[1])?.label)
        assertEquals(-12, describeFactor(device.trust!!.factors[1])?.impact)
        assertEquals("Do the thing", snap.alerts[0].recommended_action)
    }

    @Test
    fun `grade accepts a bare string and rejects junk`() {
        assertEquals("A", parseServerGrade(JsonPrimitive("A"))?.letter)
        assertNull(parseServerGrade(JsonPrimitive(42)))
        assertNull(parseServerGrade(buildJsonObject { put("x", 1) }))
        assertNull(parseServerGrade(null))
    }

    @Test
    fun `a null or garbage row is dropped and logged, the rest of the frame survives`() {
        val logged = mutableListOf<String>()
        val original = DecodeLog.sink
        DecodeLog.sink = { logged += it }
        try {
            val body = """
                {"status":{"device_count":3,"open_alert_count":2,"security_score":null},
                 "devices":[null,{"id":"nope"},"garbage",{"id":2,"device_type":null,"trust_score":null,"first_seen":null},{"id":3}],
                 "alerts":[{"id":1,"title":"ok"},{"title":"no id"},7]}
            """.trimIndent()
            val dashboard = HomeRadarJson.decodeFromString<Dashboard>(body)
            assertEquals(listOf(2, 3), dashboard.devices.map { it.id })
            assertEquals("unknown", dashboard.devices[0].device_type)
            assertEquals(50, dashboard.devices[0].trust_score)
            assertEquals("", dashboard.devices[0].first_seen)
            assertEquals(listOf(1), dashboard.alerts.map { it.id })
            assertNull(dashboard.status.security_score)
            assertEquals(5, logged.size)
            assertTrue(logged.all { it.contains("dropped bad") })
        } finally {
            DecodeLog.sink = original
        }
    }

    @Test
    fun `a minimal device row only needs an id`() {
        val device = HomeRadarJson.decodeFromString<Device>("""{"id":9}""")
        assertEquals("", device.mac)
        assertEquals(0, device.is_authorized)
    }

    @Test
    fun `health decodes the real payload shape`() {
        val body = """
            {"status":"degraded","database":"ok",
             "disk":{"free_bytes":100,"total_bytes":1000,"free_percent":10.0},
             "dns":{"enabled":true,"listen":"0.0.0.0:53","upstream":"1.1.1.1","listening":false},
             "last_device_seen":"2026-01-01T00:00:00+00:00","last_blocklist_update":null,
             "backup_count":2,"warnings":["DNS failed"]}
        """.trimIndent()
        val health = HomeRadarJson.decodeFromString<Health>(body)
        assertEquals(10.0, health.disk.free_percent)
        assertEquals(false, health.dns.listening)
        assertEquals(listOf("DNS failed"), health.warnings)
        assertEquals(false, health.healthy)
    }
}
