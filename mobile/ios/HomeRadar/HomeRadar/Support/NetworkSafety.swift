import Foundation

// Pure helpers for judging whether an appliance address is a private
// home-network host. The appliance speaks cleartext HTTP, which is only
// acceptable on a private LAN.

/// Pulls the bare host out of what a person typed: strips a scheme, path,
/// credentials, port, and IPv6 brackets. Lowercased, no trailing dot.
func extractHost(from address: String) -> String {
    var text = address.trimmingCharacters(in: .whitespacesAndNewlines)
    if let range = text.range(of: "://") {
        text = String(text[range.upperBound...])
    }
    if let end = text.firstIndex(where: { $0 == "/" || $0 == "?" || $0 == "#" }) {
        text = String(text[..<end])
    }
    if let at = text.lastIndex(of: "@") {
        text = String(text[text.index(after: at)...])
    }
    if text.hasPrefix("[") {
        let inner = String(text.dropFirst())
        if let close = inner.firstIndex(of: "]") {
            return String(inner[..<close]).lowercased()
        }
        return inner.lowercased()
    }
    let colonCount = text.filter { $0 == ":" }.count
    if colonCount == 1, let colon = text.firstIndex(of: ":") {
        text = String(text[..<colon])
    }
    var host = text.lowercased()
    while host.hasSuffix(".") {
        host.removeLast()
    }
    return host
}

/// Parses a dotted-quad IPv4 string; nil if it is not one.
func parseIPv4(_ text: String) -> [Int]? {
    let parts = text.split(separator: ".", omittingEmptySubsequences: false)
    guard parts.count == 4 else { return nil }
    var octets: [Int] = []
    for part in parts {
        guard !part.isEmpty, part.count <= 3, part.allSatisfy({ $0.isASCII && $0.isNumber }),
              let value = Int(part), value <= 255 else { return nil }
        octets.append(value)
    }
    return octets
}

private func isPrivateIPv4(_ octets: [Int]) -> Bool {
    let first = octets[0]
    let second = octets[1]
    if first == 10 { return true }
    if first == 127 { return true }
    if first == 172 && (16...31).contains(second) { return true }
    if first == 192 && second == 168 { return true }
    if first == 169 && second == 254 { return true }
    return false
}

private func isPrivateIPv6(_ host: String) -> Bool {
    if host == "::1" { return true }
    if host.hasPrefix("::ffff:") {
        let tail = String(host.dropFirst(7))
        if let octets = parseIPv4(tail) { return isPrivateIPv4(octets) }
        return false
    }
    let groups = host.split(separator: ":", omittingEmptySubsequences: false)
    guard let firstGroup = groups.first, let value = UInt16(String(firstGroup), radix: 16) else {
        return false
    }
    if (value & 0xFFC0) == 0xFE80 { return true } // link-local fe80::/10
    if (value & 0xFE00) == 0xFC00 { return true } // unique local fc00::/7
    return false
}

/// True when the address points at a private-LAN host: RFC1918, 169.254/16,
/// loopback, `.local`, single-label hostnames, IPv6 link-local / ULA.
func isPrivateLanHost(_ address: String) -> Bool {
    var host = extractHost(from: address)
    if let zone = host.firstIndex(of: "%") {
        host = String(host[..<zone])
    }
    guard !host.isEmpty else { return false }

    if host.contains(":") {
        return isPrivateIPv6(host)
    }
    if let octets = parseIPv4(host) {
        return isPrivateIPv4(octets)
    }
    // Something shaped like an IPv4 address but not a valid one.
    if host.contains(".") && host.allSatisfy({ $0.isNumber || $0 == "." }) {
        return false
    }
    if host.hasSuffix(".local") { return true }
    if !host.contains(".") { return true }
    return false
}

/// True when the address explicitly asks for HTTPS.
func addressUsesHTTPS(_ address: String) -> Bool {
    address.trimmingCharacters(in: .whitespacesAndNewlines).lowercased().hasPrefix("https://")
}

/// Whether pairing with this address should require an explicit
/// confirmation: a non-private host over cleartext HTTP.
func needsPublicHostConfirmation(_ address: String) -> Bool {
    if addressUsesHTTPS(address) { return false }
    return !isPrivateLanHost(address)
}
