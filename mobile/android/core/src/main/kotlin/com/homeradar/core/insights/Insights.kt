package com.homeradar.core.insights

import com.homeradar.core.model.Alert
import com.homeradar.core.model.Device
import java.time.Instant
import java.time.LocalDateTime
import java.time.OffsetDateTime
import java.time.ZoneOffset

/*
 * Kotlin port of the copy helpers in frontend/src/insights.js, so the phone and the
 * web dashboard speak with one voice. Keep wording in sync when either side changes.
 */

private val GRADE_CUTOFFS = listOf(
    97 to "A+", 93 to "A", 90 to "A-",
    87 to "B+", 83 to "B", 80 to "B-",
    77 to "C+", 73 to "C", 70 to "C-",
    67 to "D+", 63 to "D", 60 to "D-",
)

/** Same cutoffs as `letterGrade` in insights.js. A null score is treated as unknown, not as 0. */
fun letterGrade(score: Int?): String? {
    if (score == null) return null
    return GRADE_CUTOFFS.firstOrNull { score >= it.first }?.second ?: "F"
}

fun gradeVerdict(grade: String): String = when (grade.firstOrNull()?.uppercaseChar()) {
    'A' -> "Your home network is in great shape."
    'B' -> "Solid, with a few things worth reviewing."
    'C' -> "Needs attention: a few risks to fix."
    else -> "Action needed. Start with the alerts below."
}

/** Severity buckets. The backend sends info/warning/critical; high/medium/low are tolerated aliases. */
enum class Severity(val label: String) {
    CRITICAL("Critical"), WARNING("Warning"), INFO("Info");

    companion object {
        fun parse(raw: String?): Severity = when (raw?.trim()?.lowercase()) {
            "critical", "high" -> CRITICAL
            "warning", "medium" -> WARNING
            else -> INFO
        }
    }
}

data class AlertExplanation(
    val kind: String,
    val meaning: String,
    val action: String,
    val simulated: Boolean,
    val canBlock: Boolean,
    val canTrust: Boolean,
)

private class Guide(val kind: String, val match: Regex, val meaning: String, val action: String)

private val ALERT_GUIDES = listOf(
    Guide(
        "new_device", Regex("new device", RegexOption.IGNORE_CASE),
        "A device your family hasn't approved just joined your network. It could be a guest's phone or a new gadget, or someone who shouldn't be there.",
        "Recognize it? Mark it as yours. If not, block it: websites and most apps stop working on it while it uses Home Radar. To take it off your Wi-Fi completely, change your Wi-Fi password.",
    ),
    Guide(
        "deauth", Regex("deauth", RegexOption.IGNORE_CASE),
        "Someone nearby is sending signals that knock devices off your Wi-Fi. Attackers often do this first, to trick devices into reconnecting to a fake network.",
        "Use WPA3 (or WPA2) with a strong Wi-Fi password, and turn on \"Protected Management Frames\" in your router settings if it has them. That setting protects the devices that support it.",
    ),
    Guide(
        "malicious", Regex("suspicious connection|malicious|threat", RegexOption.IGNORE_CASE),
        "One of your devices contacted an internet address that's on a known threat list. That can mean malware, a hacked smart gadget, or a dangerous ad.",
        "Block the device if you don't recognize this activity, then update it and run a malware scan.",
    ),
    Guide(
        "blocked", Regex("blocked dns request|blocked a dangerous website", RegexOption.IGNORE_CASE),
        "A device tried to open a website on a list of known malware, phishing or scam sites. Home Radar refused to look it up, so nothing was loaded.",
        "You don't need to do anything right now. If it keeps happening, check that device for apps or browser extensions you don't recognize.",
    ),
    Guide(
        "anomaly", Regex("anomaly|unusual", RegexOption.IGNORE_CASE),
        "This device is acting differently than it normally does, with far more traffic or far more websites than usual.",
        "Often harmless, like a big update or a new app. If it keeps happening or you don't recognize the device, block it.",
    ),
    Guide(
        "exposure", Regex("expos|open port|port scan", RegexOption.IGNORE_CASE),
        "A device on your network is reachable in a way that's riskier than it needs to be.",
        "Update the device and turn off features you don't use, like remote access.",
    ),
)

private val FALLBACK_GUIDE = Guide(
    "general", Regex("(?!)"),
    "Home Radar noticed something on your network worth a quick look.",
    "Check the details, then mark it resolved once you're comfortable.",
)

/** Port of `explainAlert`. Server-provided `explanation`/`recommended_action` win over the local copy. */
fun explainAlert(alert: Alert): AlertExplanation {
    val guide = ALERT_GUIDES.firstOrNull { it.match.containsMatchIn(alert.title) } ?: FALLBACK_GUIDE
    val hasDevice = alert.device_id != null
    return AlertExplanation(
        kind = guide.kind,
        meaning = alert.explanation?.takeIf { it.isNotBlank() } ?: guide.meaning,
        action = alert.recommended_action?.takeIf { it.isNotBlank() } ?: guide.action,
        simulated = Regex("simulated", RegexOption.IGNORE_CASE).containsMatchIn(alert.description.orEmpty()),
        canBlock = hasDevice && guide.kind != "blocked" && guide.kind != "deauth",
        canTrust = hasDevice && (guide.kind == "new_device" || guide.kind == "anomaly"),
    )
}

/** Hostname that is blank counts as missing (CONTRACT: blank strings are null). */
private fun String?.clean(): String? = this?.trim()?.takeIf { it.isNotEmpty() }

/** The maker to show: the everyday name when the appliance sends it, else the registry text. */
fun deviceMaker(device: Device): String? = device.vendor_name.clean() ?: device.vendor.clean()

/** Prefer the owner-chosen name, then hostname|model|vendor, then a friendly fallback. */
fun deviceName(device: Device): String =
    device.display_name.clean() ?: device.hostname.clean() ?: device.model.clean() ?: deviceMaker(device) ?: "Unknown device"

fun deviceTypeLabel(type: String?): String {
    val words = (type?.takeIf { it.isNotBlank() } ?: "unknown").split("_").map {
        when (it) { "iot" -> "IoT"; "tv" -> "TV"; "nas" -> "NAS"; else -> it }
    }
    return words.joinToString(" ").replaceFirstChar { it.uppercase() }
}

fun plural(count: Int, word: String, pluralWord: String = "${word}s"): String =
    "$count ${if (count == 1) word else pluralWord}"

enum class Tone { GOOD, WARN, DANGER }

data class Headline(val tone: Tone, val text: String)

/** Port of `overviewHeadline`. */
fun overviewHeadline(alerts: List<Alert>, devices: List<Device>, score: Int?, openAlerts: Int? = null): Headline {
    val threats = alerts.any { Severity.parse(it.severity) == Severity.CRITICAL }
    val pending = devices.count { it.is_authorized == 0 }
    val open = if (openAlerts != null) maxOf(openAlerts, alerts.size) else alerts.size
    val strong = (score ?: 100) >= 80
    val lead = if (strong) "Your home is protected." else "Home Radar is protecting your home."
    return when {
        threats -> Headline(Tone.DANGER, "Home Radar caught something. ${plural(open, "alert needs", "alerts need")} you.")
        open > 0 -> Headline(Tone.WARN, "$lead ${plural(open, "alert needs", "alerts need")} your review.")
        pending > 0 -> Headline(Tone.WARN, "$lead ${plural(pending, "device needs", "devices need")} your review.")
        !strong -> Headline(Tone.WARN, "$lead A few changes would make it safer.")
        else -> Headline(Tone.GOOD, "Your home is protected. Nothing needs you right now.")
    }
}

/** Short local "reasons" list for the household grade when the server sends none. */
fun localGradeReasons(alerts: List<Alert>, devices: List<Device>): List<String> {
    val reasons = mutableListOf<String>()
    val critical = alerts.count { Severity.parse(it.severity) == Severity.CRITICAL }
    if (critical > 0) reasons += "${plural(critical, "high-priority alert")} open"
    val pending = devices.count { it.is_authorized == 0 }
    if (pending > 0) reasons += "${plural(pending, "device")} not reviewed yet"
    val weak = devices.count { it.is_authorized != 2 && it.trust_score < 60 }
    if (weak > 0) reasons += "${plural(weak, "device")} with a low trust score"
    return reasons.take(3)
}

/** Sort key: most severe first, then newest first (ISO timestamps sort lexically). */
fun sortAlerts(alerts: List<Alert>): List<Alert> =
    alerts.sortedWith(
        compareBy<Alert> { it.is_resolved }
            .thenBy { Severity.parse(it.severity).ordinal }
            .thenByDescending { it.created_at },
    )

private fun parseInstant(value: String?): Instant? {
    val text = value?.trim().takeUnless { it.isNullOrEmpty() } ?: return null
    return try {
        OffsetDateTime.parse(text).toInstant()
    } catch (_: Exception) {
        try {
            LocalDateTime.parse(text.replace(' ', 'T')).toInstant(ZoneOffset.UTC)
        } catch (_: Exception) {
            null
        }
    }
}

/** "just now" / "5 min ago" / "3 h ago" / "2 d ago"; null when [iso] can't be parsed. */
fun relativeTimeLabel(iso: String?, nowMillis: Long): String? {
    val then = parseInstant(iso) ?: return null
    return relativeAgo((nowMillis - then.toEpochMilli()) / 1000)
}

fun relativeAgo(secondsAgo: Long): String {
    val s = secondsAgo.coerceAtLeast(0)
    return when {
        s < 45 -> "just now"
        s < 90 * 60 -> "${maxOf(1, (s + 30) / 60)} min ago"
        s < 36 * 3600 -> "${(s + 1800) / 3600} h ago"
        else -> "${(s + 43200) / 86400} d ago"
    }
}

/** "Last updated Ns ago" for the Overview footer. */
fun lastUpdatedLabel(lastFrameMillis: Long?, nowMillis: Long): String? {
    if (lastFrameMillis == null) return null
    val s = ((nowMillis - lastFrameMillis) / 1000).coerceAtLeast(0)
    return when {
        s < 60 -> "Last updated ${s}s ago"
        s < 3600 -> "Last updated ${s / 60} min ago"
        else -> "Last updated ${s / 3600} h ago"
    }
}
