import Foundation

/// Pure helpers for turning a Bonjour-resolved host into something that can
/// be typed into a URL.
enum HostFormatting {
    /// Strips an IPv6 zone id (`fe80::1%en0` -> `fe80::1`) and brackets bare
    /// IPv6 literals (`fd00::1` -> `[fd00::1]`). IPv4 and names pass through.
    static func normalized(_ raw: String) -> String {
        var host = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        if let zone = host.firstIndex(of: "%") {
            let end = host.firstIndex(of: "]") ?? host.endIndex
            host = String(host[..<zone]) + String(host[end...])
        }
        if host.contains(":") && !host.hasPrefix("[") {
            host = "[\(host)]"
        }
        return host
    }

    /// Picks the best of several addresses for one service: an IPv4 literal
    /// first, then a hostname, then anything else (IPv6).
    static func preferred(from candidates: [String]) -> String? {
        let cleaned = candidates.map { normalized($0) }.filter { !$0.isEmpty }
        if let v4 = cleaned.first(where: { parseIPv4($0) != nil }) { return v4 }
        if let name = cleaned.first(where: { !$0.hasPrefix("[") }) { return name }
        return cleaned.first
    }
}
