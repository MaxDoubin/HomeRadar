package com.homeradar.core

import com.homeradar.core.insights.Severity
import com.homeradar.core.insights.Tone
import com.homeradar.core.insights.deviceMaker
import com.homeradar.core.insights.deviceName
import com.homeradar.core.insights.explainAlert
import com.homeradar.core.insights.gradeVerdict
import com.homeradar.core.insights.lastUpdatedLabel
import com.homeradar.core.insights.letterGrade
import com.homeradar.core.insights.overviewHeadline
import com.homeradar.core.insights.relativeTimeLabel
import com.homeradar.core.insights.sortAlerts
import com.homeradar.core.model.Alert
import com.homeradar.core.model.Device
import com.homeradar.core.state.AlertCatchUp
import com.homeradar.core.state.InMemorySeenAlertStore
import com.homeradar.core.state.computeCatchUp
import kotlinx.coroutines.runBlocking
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import java.time.OffsetDateTime

class InsightsAndCatchUpTest {

    private fun alert(id: Int, sev: String = "warning", title: String = "t", resolved: Int = 0, at: String = "2026-01-01T00:00:00+00:00", device: Int? = 1) =
        Alert(id = id, device_id = device, severity = sev, title = title, is_resolved = resolved, created_at = at)

    @Test
    fun `letter grades follow the web cutoffs`() {
        assertEquals("A+", letterGrade(100))
        assertEquals("A", letterGrade(95))
        assertEquals("B-", letterGrade(80))
        assertEquals("D-", letterGrade(60))
        assertEquals("F", letterGrade(59))
        assertNull(letterGrade(null))
        assertTrue(gradeVerdict("B+").startsWith("Solid"))
        assertTrue(gradeVerdict("F").startsWith("Action needed"))
    }

    @Test
    fun `explainAlert matches titles and honours server text`() {
        val local = explainAlert(alert(1, title = "New device joined the network"))
        assertEquals("new_device", local.kind)
        assertTrue(local.canBlock && local.canTrust)
        val deauth = explainAlert(alert(2, title = "Deauth flood"))
        assertFalse(deauth.canBlock)
        val noDevice = explainAlert(alert(3, title = "Anomaly", device = null))
        assertFalse(noDevice.canBlock || noDevice.canTrust)
        val server = explainAlert(alert(4, title = "x").copy(explanation = "Mine", recommended_action = "Do"))
        assertEquals("Mine", server.meaning)
        assertEquals("Do", server.action)
        assertEquals("general", explainAlert(alert(5, title = "zzz")).kind)
    }

    @Test
    fun `device name prefers display name and treats blank as missing`() {
        assertEquals("Kitchen TV", deviceName(Device(id = 1, display_name = "Kitchen TV", hostname = "h")))
        assertEquals("h", deviceName(Device(id = 1, hostname = "h", display_name = "  ")))
        assertEquals("Model X", deviceName(Device(id = 1, hostname = "", model = "Model X", vendor = "V")))
        assertEquals("Unknown device", deviceName(Device(id = 1, hostname = "", vendor = " ")))
    }

    @Test
    fun `maker is the everyday name when the appliance sends one`() {
        assertEquals("Apple", deviceMaker(Device(id = 1, vendor = "Apple, Inc.", vendor_name = "Apple")))
        assertEquals("Apple, Inc.", deviceMaker(Device(id = 1, vendor = "Apple, Inc.")))
        assertEquals(null, deviceMaker(Device(id = 1, vendor = " ")))
    }

    @Test
    fun `alerts sort by severity then newest, resolved last`() {
        val sorted = sortAlerts(
            listOf(
                alert(1, "info", at = "2026-01-03T00:00:00+00:00"),
                alert(2, "critical", at = "2026-01-01T00:00:00+00:00"),
                alert(3, "warning", at = "2026-01-02T00:00:00+00:00"),
                alert(4, "high", at = "2026-01-02T00:00:00+00:00"),
                alert(5, "critical", resolved = 1, at = "2026-01-09T00:00:00+00:00"),
            ),
        )
        assertEquals(listOf(4, 2, 3, 1, 5), sorted.map { it.id })
        assertEquals(Severity.CRITICAL, Severity.parse("HIGH"))
        assertEquals(Severity.INFO, Severity.parse(null))
    }

    @Test
    fun `headline tones`() {
        val dev = Device(id = 1, is_authorized = 1)
        assertEquals(Tone.DANGER, overviewHeadline(listOf(alert(1, "critical")), listOf(dev), 90).tone)
        assertEquals(Tone.WARN, overviewHeadline(listOf(alert(1, "info")), listOf(dev), 90).tone)
        assertEquals(Tone.WARN, overviewHeadline(emptyList(), listOf(Device(id = 2, is_authorized = 0)), 90).tone)
        assertEquals(Tone.GOOD, overviewHeadline(emptyList(), listOf(dev), 90).tone)
    }

    @Test
    fun `relative time labels`() {
        val now = OffsetDateTime.parse("2026-01-01T12:00:00+00:00").toInstant().toEpochMilli()
        assertEquals("just now", relativeTimeLabel("2026-01-01T11:59:50+00:00", now))
        assertEquals("5 min ago", relativeTimeLabel("2026-01-01T11:55:00+00:00", now))
        assertEquals("3 h ago", relativeTimeLabel("2026-01-01T09:00:00+00:00", now))
        assertEquals("2 d ago", relativeTimeLabel("2025-12-30T12:00:00", now))
        assertNull(relativeTimeLabel("garbage", now))
        assertNull(relativeTimeLabel("", now))
        assertEquals("Last updated 7s ago", lastUpdatedLabel(1_000, 8_000))
        assertNull(lastUpdatedLabel(null, 8_000))
    }

    @Test
    fun `first look seeds without notifying, later looks notify only newer unresolved`() {
        val seed = computeCatchUp(listOf(alert(3), alert(7)), null)
        assertTrue(seed.seeded)
        assertTrue(seed.toNotify.isEmpty())
        assertEquals(7, seed.newLastSeenId)

        val next = computeCatchUp(listOf(alert(7), alert(8), alert(9, resolved = 1), alert(10)), 7)
        assertEquals(listOf(8, 10), next.toNotify.map { it.id })
        assertEquals(10, next.newLastSeenId)

        val quiet = computeCatchUp(listOf(alert(2)), 7)
        assertTrue(quiet.toNotify.isEmpty())
        assertEquals(7, quiet.newLastSeenId)

        assertEquals(0, computeCatchUp(emptyList(), null).newLastSeenId)
    }

    @Test
    fun `persisted ids survive a restart and are keyed per appliance`() = runBlocking {
        val store = InMemorySeenAlertStore()
        val first = AlertCatchUp(store)
        assertTrue(first.process("a:8000", listOf(alert(1))).isEmpty())

        // "Restart": a brand new AlertCatchUp over the same store must still notify for alert 2.
        val restarted = AlertCatchUp(store)
        assertEquals(listOf(2), restarted.process("a:8000", listOf(alert(1), alert(2))).map { it.id })
        assertTrue(restarted.process("a:8000", listOf(alert(1), alert(2))).isEmpty())

        // A different appliance seeds on its own and ids don't collide.
        assertTrue(restarted.process("b:8000", listOf(alert(2))).isEmpty())

        store.reset("a:8000")
        assertNull(store.lastSeenId("a:8000"))
        assertTrue(restarted.process("a:8000", listOf(alert(5))).isEmpty())
    }
}
