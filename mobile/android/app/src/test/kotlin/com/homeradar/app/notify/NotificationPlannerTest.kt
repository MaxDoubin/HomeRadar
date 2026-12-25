package com.homeradar.app.notify

import com.homeradar.core.model.Alert
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertInstanceOf
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class NotificationPlannerTest {

    private fun alert(id: Int, severity: String) = Alert(id = id, severity = severity, title = "Alert $id")

    @Test
    fun `nothing is planned when the phone setting is off or permission is missing`() {
        val alerts = listOf(alert(1, "critical"))
        assertEquals(NotificationPlan.None, planNotifications(alerts, phoneEnabled = false))
        assertEquals(NotificationPlan.None, planNotifications(alerts, phoneEnabled = true, permissionGranted = false))
        assertEquals(NotificationPlan.None, planNotifications(emptyList(), phoneEnabled = true))
    }

    @Test
    fun `up to the burst cap each alert is its own notification, most severe first`() {
        val plan = planNotifications(listOf(alert(1, "info"), alert(2, "critical"), alert(3, "warning")), true)
        val individual = assertInstanceOf(NotificationPlan.Individual::class.java, plan)
        assertEquals(listOf(2, 3, 1), individual.alerts.map { it.id })
    }

    @Test
    fun `more than three alerts collapse into one summary on the loudest channel`() {
        val alerts = listOf(alert(1, "info"), alert(2, "warning"), alert(3, "warning"), alert(4, "critical"))
        val summary = assertInstanceOf(NotificationPlan.Summary::class.java, planNotifications(alerts, true))
        assertEquals(4, summary.count)
        assertEquals(CRITICAL_CHANNEL, summary.channel)
        assertEquals("1 critical, 2 warnings, 1 info", summary.text)
        assertEquals(4, summary.topAlerts.size)
    }

    @Test
    fun `severity maps to channel importance`() {
        assertEquals(ChannelImportance.HIGH, channelFor(com.homeradar.core.insights.Severity.CRITICAL).importance)
        assertEquals(ChannelImportance.DEFAULT, channelFor(com.homeradar.core.insights.Severity.WARNING).importance)
        assertEquals(ChannelImportance.LOW, channelFor(com.homeradar.core.insights.Severity.INFO).importance)
        assertEquals(3, ALL_CHANNELS.map { it.id }.toSet().size)
        assertTrue(ChannelImportance.HIGH.androidValue > ChannelImportance.LOW.androidValue)
    }
}
