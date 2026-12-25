package com.homeradar.core.net

/**
 * Prefixes a bare "host:port" with `http://` if the user didn't type a scheme. The
 * appliance is reached over plain HTTP on the LAN; OkHttp upgrades an http(s) URL to a
 * websocket for `newWebSocket`, so no `ws://` is needed.
 */
fun normalizeApplianceAddress(address: String): String {
    val trimmed = address.trim()
    return if (trimmed.startsWith("http://", ignoreCase = true) || trimmed.startsWith("https://", ignoreCase = true)) {
        trimmed
    } else {
        "http://$trimmed"
    }
}

private val SCHEME_PREFIX = Regex("^[A-Za-z][A-Za-z0-9+.-]*://")

/** The bare host of whatever the user typed: scheme, userinfo, port, path and IPv6 brackets removed. */
fun hostOfAddress(address: String): String {
    // OkHttp (like browsers) treats a backslash as a slash in http(s) URLs, so "evil.com\\@10.0.0.1"
    // connects to evil.com. Mirror that or the private-LAN gate would read the wrong host.
    var rest = address.trim().replace('\\', '/')
    // Only a leading "scheme://" is a scheme; a "://" inside a path/query must not be mistaken for one.
    val scheme = SCHEME_PREFIX.find(rest)
    if (scheme != null) rest = rest.substring(scheme.value.length)
    rest = rest.substringBefore('/').substringBefore('?').substringBefore('#')
    rest = rest.substringAfterLast('@')
    if (rest.startsWith("[")) {
        return rest.substring(1).substringBefore(']')
    }
    // A bare IPv6 literal (several colons, no brackets) has no port to strip.
    if (rest.count { it == ':' } > 1) return rest
    return rest.substringBefore(':')
}

/** True when the address uses plain HTTP (an `https://` address is never cleartext). */
fun isCleartextAddress(address: String): Boolean = !address.trim().startsWith("https://", ignoreCase = true)

private fun parseIpv4(host: String): IntArray? {
    val parts = host.split('.')
    if (parts.size != 4) return null
    val octets = IntArray(4)
    for ((i, part) in parts.withIndex()) {
        if (part.isEmpty() || part.length > 3 || !part.all { it in '0'..'9' }) return null
        val value = part.toInt()
        if (value > 255) return null
        octets[i] = value
    }
    return octets
}

/**
 * Whether [host] is somewhere a home LAN appliance can legitimately live, so the pairing
 * token may travel over cleartext HTTP: RFC1918, 169.254/16, loopback, `.local`,
 * single-label hostnames, and IPv6 loopback/link-local/ULA. Pure string logic, no DNS.
 *
 * Android's network_security_config can't express CIDR ranges, so this is the real gate
 * (MOB-08); the app warns and asks for confirmation when it returns false.
 */
fun isPrivateLanHost(host: String): Boolean {
    val h = host.trim().trimEnd('.').lowercase()
    if (h.isEmpty()) return false
    if (h.contains(':')) {
        val noZone = h.substringBefore('%')
        if (noZone == "::1") return true
        val first = noZone.substringBefore(':')
        if (first.isEmpty()) return false
        val hextet = first.toIntOrNull(16) ?: return false
        return (hextet and 0xffc0) == 0xfe80 || (hextet and 0xfe00) == 0xfc00
    }
    val looksNumeric = h.all { it in '0'..'9' || it == '.' }
    if (looksNumeric) {
        val o = parseIpv4(h) ?: return false
        return when {
            o[0] == 10 -> true
            o[0] == 127 -> true
            o[0] == 172 && o[1] in 16..31 -> true
            o[0] == 192 && o[1] == 168 -> true
            o[0] == 169 && o[1] == 254 -> true
            else -> false
        }
    }
    if (h == "localhost" || h.endsWith(".localhost")) return true
    if (h.endsWith(".local")) return true
    // A single-label name ("homeradar") only resolves through the LAN's own DNS/mDNS.
    return !h.contains('.')
}

/** A DNS upstream the appliance will accept: a literal IPv4 or IPv6 address (no hostnames). */
fun isValidIpLiteral(value: String): Boolean {
    val v = value.trim()
    if (v.isEmpty()) return false
    if (parseIpv4(v) != null) return true
    return v.count { it == ':' } >= 2 && v.all { it in '0'..'9' || it in 'a'..'f' || it in 'A'..'F' || it == ':' || it == '.' }
}

/** Comma-separated list of upstream resolvers; empty/blank is invalid. */
fun isValidUpstreamList(value: String): Boolean {
    val parts = value.split(',').map { it.trim() }
    return parts.isNotEmpty() && parts.all { isValidIpLiteral(it) }
}

/** True when pairing with [address] needs the user's explicit "send my token over HTTP anyway" OK. */
fun needsCleartextConfirmation(address: String): Boolean =
    isCleartextAddress(address) && !isPrivateLanHost(hostOfAddress(address))
