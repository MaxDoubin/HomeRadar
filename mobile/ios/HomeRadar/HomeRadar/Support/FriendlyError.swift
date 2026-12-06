import Foundation

/// Turns transport and API errors into calm, household-friendly sentences.
/// Pure and unit-tested; every screen that shows an error goes through here.
enum FriendlyError {
    enum Context {
        case general
        case pairing
    }

    static let unreachableMessage =
        "Can't reach your appliance. Make sure this phone is on your home Wi-Fi and the address is right."

    static func message(for error: Error, context: Context = .general) -> String {
        if let urlError = error as? URLError {
            return message(forURLError: urlError)
        }
        if let clientError = error as? HomeRadarClient.ClientError {
            switch clientError {
            case .invalidAddress:
                return "That address doesn't look right. Use something like 192.168.1.20:8000."
            case .invalidResponse:
                return "The appliance sent a reply this app didn't understand."
            case .http(let status, let body):
                return message(status: status, body: body, context: context)
            }
        }
        if error is DecodingError {
            return "The appliance sent something this app couldn't read. Try updating the app."
        }
        return "Something went wrong. Please try again."
    }

    static func message(forURLError error: URLError) -> String {
        switch error.code {
        case .timedOut:
            return "Your appliance took too long to answer. Check that it's powered on and on the same Wi-Fi, then try again."
        case .appTransportSecurityRequiresSecureConnection:
            return "iOS blocked an unencrypted connection to that address. Use your appliance's home-network address."
        case .cancelled:
            return "The request was cancelled."
        default:
            return unreachableMessage
        }
    }

    static func message(status: Int, body: String?, context: Context = .general) -> String {
        let detail = self.detail(from: body)
        switch status {
        case 400:
            if context == .pairing {
                return "That code is wrong or has expired. Get a fresh code from your appliance and try again. Five wrong tries pause pairing for 5 minutes."
            }
            return detail ?? "The appliance couldn't accept that request."
        case 401:
            return "This phone isn't paired with the appliance anymore. Pair it again to continue."
        case 403:
            return "The appliance said no to that request."
        case 404:
            return "The appliance couldn't find that. It may have been removed."
        case 422:
            if let detail {
                return "That wasn't accepted: \(detail)"
            }
            return "Some of that information isn't valid. Check it and try again."
        case 429:
            return "Too many tries. Wait about 5 minutes, then try again."
        case 500...599:
            return "The appliance ran into a problem. Try again in a moment."
        default:
            return detail ?? "Home Radar returned an unexpected answer (HTTP \(status))."
        }
    }

    /// Extracts a readable sentence from a FastAPI error body:
    /// `{"detail": "text"}` or `{"detail": [{"msg": "...", "loc": [...]}]}`.
    static func detail(from body: String?) -> String? {
        guard let body, let data = body.data(using: .utf8) else { return nil }
        guard let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let detail = object["detail"] else { return nil }

        if let text = detail as? String {
            return nonBlank(text)
        }
        if let entries = detail as? [[String: Any]] {
            var parts: [String] = []
            for entry in entries {
                guard let rawMessage = entry["msg"] as? String else { continue }
                let text = cleanValidationMessage(rawMessage)
                if let location = entry["loc"] as? [Any],
                   let field = location.last as? String,
                   !["body", "query", "path"].contains(field) {
                    parts.append("\(field.replacingOccurrences(of: "_", with: " ")): \(text)")
                } else {
                    parts.append(text)
                }
            }
            return parts.isEmpty ? nil : parts.joined(separator: "; ")
        }
        return nil
    }

    private static func cleanValidationMessage(_ raw: String) -> String {
        var text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        let prefix = "Value error, "
        if text.hasPrefix(prefix) {
            text = String(text.dropFirst(prefix.count))
        }
        return text
    }
}
