package com.homeradar.core.model

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull

/**
 * Shared [Json] instance for all decoding in this module.
 *
 * - [ignoreUnknownKeys] is REQUIRED: backend rows carry fields the app doesn't model
 *   (e.g. `Device.fingerprint`, `Dashboard.traffic`).
 * - [coerceInputValues] turns an explicit JSON `null` (or an unknown enum) into the
 *   field's default, so a NULL column never breaks a whole frame (MOB-10).
 *
 * Every field other overhaul groups add is optional with a default (see mobile/CONTRACT.md)
 * so the app works against old and new appliances.
 */
val HomeRadarJson: Json = Json {
    ignoreUnknownKeys = true
    coerceInputValues = true
}

/** GET /status */
@Serializable
data class Status(
    val device_count: Int = 0,
    val open_alert_count: Int = 0,
    /** Null until the appliance reports one; never a made-up 0. */
    val security_score: Int? = null,
    val dns_enabled: Boolean = false,
    val blocklist_domains: Int = 0,
    val grade: JsonElement? = null,
    val threats_blocked: Int? = null,
    val trackers_blocked: Int? = null,
)

/** Optional per-device trust payload (group A); factors are free-form. */
@Serializable
data class DeviceTrust(
    val score: Int? = null,
    val factors: List<JsonElement> = emptyList(),
)

/**
 * A device row (GET /devices, embedded in /dashboard and the websocket snapshot).
 * Everything but [id] has a default so one odd row never breaks a frame.
 */
@Serializable
data class Device(
    val id: Int,
    val mac: String = "",
    val ip: String? = null,
    val hostname: String? = null,
    val display_name: String? = null,
    val vendor: String? = null,
    val model: String? = null,
    val device_type: String = "unknown",
    val fingerprint_confidence: Double = 0.0,
    val open_ports: List<Int> = emptyList(),
    val services: List<String> = emptyList(),
    val discovery_sources: List<String> = emptyList(),
    val trust_score: Int = 50,
    val is_authorized: Int = 0,
    val first_seen: String = "",
    val last_seen: String = "",
    val trust: DeviceTrust? = null,
    /** The maker as people say it ("Apple"); [vendor] is the raw registry text. Newer appliances only. */
    val vendor_name: String? = null,
)

/**
 * An alert row. On list/dashboard/websocket paths `is_resolved` is a raw 0/1 int; the
 * `PATCH /alerts/{id}` response is different, see [AlertResolveResult].
 */
@Serializable
data class Alert(
    val id: Int,
    val device_id: Int? = null,
    val severity: String = "info",
    val title: String = "",
    val description: String? = null,
    val is_resolved: Int = 0,
    val created_at: String = "",
    val explanation: String? = null,
    val recommended_action: String? = null,
)

/** `PATCH /alerts/{id}` returns a real JSON boolean. */
@Serializable
data class AlertResolveResult(
    val id: Int,
    val is_resolved: Boolean,
)

/** GET /dashboard. Omits `traffic`/`inventory`. Lists decode row by row. */
@Serializable
data class Dashboard(
    val status: Status = Status(),
    @Serializable(with = DeviceListSerializer::class)
    val devices: List<Device> = emptyList(),
    @Serializable(with = AlertListSerializer::class)
    val alerts: List<Alert> = emptyList(),
)

/** The status shape inside the websocket snapshot (no dns_enabled/blocklist_domains). */
@Serializable
data class SnapshotStatus(
    val device_count: Int = 0,
    val open_alert_count: Int = 0,
    val security_score: Int? = null,
    val grade: JsonElement? = null,
    val threats_blocked: Int? = null,
    val trackers_blocked: Int? = null,
)

/** A full-state push frame sent over the dashboard websocket. */
@Serializable
data class SnapshotMessage(
    val type: String = "snapshot",
    val status: SnapshotStatus = SnapshotStatus(),
    @Serializable(with = DeviceListSerializer::class)
    val devices: List<Device> = emptyList(),
    @Serializable(with = AlertListSerializer::class)
    val alerts: List<Alert> = emptyList(),
)

/** GET /settings */
@Serializable
data class Settings(
    val household_name: String = "",
    val digest_email: String = "",
    val dns_upstream: String = "",
    val notifications_enabled: Boolean = true,
    val dns_enabled: Boolean = false,
    val setup_complete: Boolean = false,
)

/** POST /pair/claim response. */
@Serializable
data class PairClaimResult(
    val token: String,
)

@Serializable
data class DiskHealth(
    val free_bytes: Long = 0,
    val total_bytes: Long = 0,
    val free_percent: Double = 0.0,
)

@Serializable
data class DnsHealth(
    val enabled: Boolean = false,
    val listen: String? = null,
    val upstream: String? = null,
    val listening: Boolean? = null,
)

/** GET /health (real shape, see backend/maintenance.py health_report). */
@Serializable
data class Health(
    val status: String = "unknown",
    val database: String? = null,
    val disk: DiskHealth = DiskHealth(),
    val dns: DnsHealth = DnsHealth(),
    val last_device_seen: String? = null,
    val last_blocklist_update: String? = null,
    val backup_count: Int = 0,
    val warnings: List<String> = emptyList(),
) {
    val healthy: Boolean get() = status == "healthy" && warnings.isEmpty()
}

/** How well the home is covered, from the `level` string of GET /protection/status. */
enum class ProtectionLevel { PROTECTED, PARTIAL, UNPROTECTED, OFF, UNKNOWN }

/**
 * GET /protection/status (see backend/protection.py protection_status). Every field is
 * optional so an older or newer appliance still decodes; the per-device list is not modelled.
 */
@Serializable
data class ProtectionStatus(
    val level: String? = null,
    val protected_devices: Int? = null,
    val total_devices: Int? = null,
    val headline: String? = null,
) {
    val levelKind: ProtectionLevel
        get() = when (level?.trim()?.lowercase()) {
            "protected" -> ProtectionLevel.PROTECTED
            "partial" -> ProtectionLevel.PARTIAL
            "unprotected" -> ProtectionLevel.UNPROTECTED
            "off" -> ProtectionLevel.OFF
            else -> ProtectionLevel.UNKNOWN
        }

    /** The appliance's headline, or a plain fallback when it didn't send one. */
    val displayHeadline: String
        get() = headline?.trim()?.takeIf { it.isNotEmpty() } ?: when (levelKind) {
            ProtectionLevel.PROTECTED -> "Your devices are protected."
            ProtectionLevel.PARTIAL -> "Some devices are not protected."
            ProtectionLevel.UNPROTECTED -> "Your devices are not protected."
            ProtectionLevel.OFF -> "Protection is turned off."
            ProtectionLevel.UNKNOWN -> "Protection status is unknown."
        }

    /**
     * "3 of 5 devices protected", for when the appliance sent counts but no headline. Null when
     * it sent a headline (which already carries the counts) or didn't send both counts.
     */
    val coverageLine: String?
        get() {
            if (!headline.isNullOrBlank()) return null
            val covered = protected_devices ?: return null
            val total = total_devices ?: return null
            if (covered < 0 || total <= 0) return null
            return "$covered of $total ${if (total == 1) "device" else "devices"} protected"
        }
}

/** GET /devices/{id}/policy and the PUT body. */
@Serializable
data class DevicePolicy(
    val device_id: Int? = null,
    val internet_enabled: Boolean = true,
    val block_start: String? = null,
    val block_end: String? = null,
    val blocked_domains: List<String> = emptyList(),
    val allowed_domains: List<String> = emptyList(),
)

/** A server-provided household grade, if the appliance sends one. */
data class ServerGrade(val letter: String, val reasons: List<String>)

/** Accepts `"A-"` or `{letter|grade, reasons|breakdown|factors}`; null when unusable. */
fun parseServerGrade(element: JsonElement?): ServerGrade? = when (element) {
    is JsonPrimitive -> element.contentOrNull?.takeIf { it.isNotBlank() && element.isString }
        ?.let { ServerGrade(it.trim(), emptyList()) }
    is JsonObject -> {
        val letter = listOf("letter", "grade").firstNotNullOfOrNull { key ->
            (element[key] as? JsonPrimitive)?.contentOrNull?.takeIf { it.isNotBlank() }
        }
        val reasonsEl = listOf("reasons", "breakdown", "factors").firstNotNullOfOrNull { element[it] as? JsonArray }
        letter?.let { ServerGrade(it.trim(), reasonsEl?.mapNotNull { r -> describeFactor(r)?.label }.orEmpty()) }
    }
    else -> null
}

/** One rendered trust factor: text plus an optional signed impact. */
data class FactorLine(val label: String, val impact: Int?)

/** Best-effort rendering of a free-form factor (string, or object with label/name/reason/text/description). */
fun describeFactor(element: JsonElement): FactorLine? = when (element) {
    is JsonObject -> {
        val label = listOf("label", "name", "reason", "text", "description").firstNotNullOfOrNull { key ->
            (element[key] as? JsonPrimitive)?.contentOrNull?.takeIf { it.isNotBlank() }
        }
        val impact = listOf("delta", "points", "impact").firstNotNullOfOrNull { key ->
            (element[key] as? JsonPrimitive)?.let { it.intOrNull ?: it.contentOrNull?.toDoubleOrNull()?.toInt() }
        }
        label?.let { FactorLine(it, impact) }
    }
    is JsonPrimitive -> element.contentOrNull?.takeIf { it.isNotBlank() }?.let { FactorLine(it, null) }
    else -> null
}
