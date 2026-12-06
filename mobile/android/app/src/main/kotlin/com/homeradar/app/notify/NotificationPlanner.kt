package com.homeradar.app.notify

import com.homeradar.core.insights.Severity
import com.homeradar.core.insights.plural
import com.homeradar.core.model.Alert

/** Mirrors NotificationManager.IMPORTANCE_* without an Android dependency, so the plan is unit-testable. */
enum class ChannelImportance(val androidValue: Int) { LOW(2), DEFAULT(3), HIGH(4) }

/** One notification channel per severity, so users can tune critical vs info separately. */
data class ChannelSpec(val id: String, val name: String, val importance: ChannelImportance)

val CRITICAL_CHANNEL = ChannelSpec("homeradar_alerts_critical", "Critical alerts", ChannelImportance.HIGH)
val WARNING_CHANNEL = ChannelSpec("homeradar_alerts_warning", "Warnings", ChannelImportance.DEFAULT)
val INFO_CHANNEL = ChannelSpec("homeradar_alerts_info", "Info", ChannelImportance.LOW)
val ALL_CHANNELS = listOf(CRITICAL_CHANNEL, WARNING_CHANNEL, INFO_CHANNEL)

fun channelFor(severity: Severity): ChannelSpec = when (severity) {
    Severity.CRITICAL -> CRITICAL_CHANNEL
    Severity.WARNING -> WARNING_CHANNEL
    Severity.INFO -> INFO_CHANNEL
}

/** More than this many new alerts at once collapses into a single summary notification. */
const val BURST_CAP = 3

/** What to post for a batch of new alerts. */
sealed interface NotificationPlan {
    /** Per-phone setting off, or nothing new. */
    data object None : NotificationPlan

    /** Up to [BURST_CAP] alerts, most severe first, each its own (grouped) notification. */
    data class Individual(val alerts: List<Alert>) : NotificationPlan

    /** A burst: one notification summarising [count] alerts on the loudest channel among them. */
    data class Summary(val count: Int, val text: String, val channel: ChannelSpec, val topAlerts: List<Alert>) : NotificationPlan
}

/**
 * Decides what to notify. [phoneEnabled] is the per-phone preference (default on), never the
 * appliance-wide setting. [permissionGranted] is the OS notification permission.
 */
fun planNotifications(
    newAlerts: List<Alert>,
    phoneEnabled: Boolean,
    permissionGranted: Boolean = true,
): NotificationPlan {
    if (!phoneEnabled || !permissionGranted || newAlerts.isEmpty()) return NotificationPlan.None
    val ordered = newAlerts.sortedWith(compareBy<Alert> { Severity.parse(it.severity).ordinal }.thenByDescending { it.id })
    if (ordered.size <= BURST_CAP) return NotificationPlan.Individual(ordered)
    val topSeverity = Severity.parse(ordered.first().severity)
    return NotificationPlan.Summary(
        count = ordered.size,
        text = summaryText(ordered),
        channel = channelFor(topSeverity),
        topAlerts = ordered.take(5),
    )
}

/** "2 critical, 1 warning, 3 info" style breakdown for the summary body. */
fun summaryText(alerts: List<Alert>): String {
    val counts = alerts.groupingBy { Severity.parse(it.severity) }.eachCount()
    val parts = buildList {
        counts[Severity.CRITICAL]?.let { add("$it critical") }
        counts[Severity.WARNING]?.let { add(plural(it, "warning").replace(' ', ' ')) }
        counts[Severity.INFO]?.let { add("$it info") }
    }
    return parts.joinToString(", ")
}
