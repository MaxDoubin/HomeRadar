import Foundation

/// Async/await REST client for the Home Radar appliance API.
///
/// The appliance runs plain `http://` on a trusted LAN by default. If an
/// address has no scheme, `http://` is prepended; an explicit scheme is kept.
/// Every authenticated request is built through `attachAuth(_:)`.
final class HomeRadarClient {
    enum ClientError: Error, LocalizedError {
        case invalidAddress
        case invalidResponse
        case http(status: Int, body: String?)

        var errorDescription: String? {
            switch self {
            case .invalidAddress:
                return "The appliance address isn't valid."
            case .invalidResponse:
                return "The appliance sent an unexpected response."
            case .http(let status, let body):
                return "Home Radar returned HTTP \(status)." + (body.map { " \($0)" } ?? "")
            }
        }
    }

    private let session: URLSession
    private static let encoder = JSONEncoder()
    private static let decoder = JSONDecoder()

    var baseAddress: String
    var token: String?

    init(session: URLSession = .shared, baseAddress: String = "", token: String? = nil) {
        self.session = session
        self.baseAddress = baseAddress
        self.token = token
    }

    // MARK: - Request building

    private func resolvedBaseURL() throws -> URL {
        let trimmed = baseAddress.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { throw ClientError.invalidAddress }
        let lowercased = trimmed.lowercased()
        let withScheme = lowercased.hasPrefix("http://") || lowercased.hasPrefix("https://")
            ? trimmed
            : "http://\(trimmed)"
        guard let url = URL(string: withScheme), url.host != nil else {
            throw ClientError.invalidAddress
        }
        return url
    }

    private func makeRequest(
        path: String,
        method: String = "GET",
        body: Data? = nil,
        query: [URLQueryItem]? = nil
    ) throws -> URLRequest {
        let base = try resolvedBaseURL().appendingPathComponent(path)
        guard var components = URLComponents(url: base, resolvingAgainstBaseURL: false) else {
            throw ClientError.invalidAddress
        }
        if let query, !query.isEmpty {
            components.queryItems = query
        }
        guard let url = components.url else { throw ClientError.invalidAddress }

        var request = URLRequest(url: url)
        request.httpMethod = method
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = body
        attachAuth(&request)
        return request
    }

    /// The single choke point that attaches the pairing token to a request.
    func attachAuth(_ request: inout URLRequest) {
        if let token, !token.isEmpty {
            request.setValue(token, forHTTPHeaderField: AuthToken.headerName)
        }
    }

    /// Builds the `ws://` or `wss://` dashboard URL without credentials.
    /// The caller attaches the pairing token as an upgrade-request header so
    /// it never appears in URLs, access logs, or crash reports.
    func webSocketURL() throws -> URL {
        let http = try resolvedBaseURL()
        guard var components = URLComponents(url: http, resolvingAgainstBaseURL: false) else {
            throw ClientError.invalidAddress
        }
        components.scheme = components.scheme?.lowercased() == "https" ? "wss" : "ws"
        components.path = components.path.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        components.path = "/" + ([components.path, "ws"].filter { !$0.isEmpty }.joined(separator: "/"))
        components.query = nil
        guard let url = components.url else { throw ClientError.invalidAddress }
        return url
    }

    // MARK: - Sending

    private func perform(_ request: URLRequest) async throws -> Data {
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw ClientError.invalidResponse }
        guard (200..<300).contains(http.statusCode) else {
            throw ClientError.http(status: http.statusCode, body: String(data: data, encoding: .utf8))
        }
        return data
    }

    private func perform<T: Decodable>(_ request: URLRequest, decoding type: T.Type) async throws -> T {
        let data = try await perform(request)
        return try Self.decoder.decode(T.self, from: data)
    }

    // MARK: - Pairing

    func pairStart() async throws -> PairStartResult {
        try await perform(makeRequest(path: "/pair/start", method: "POST"), decoding: PairStartResult.self)
    }

    func pairClaim(code: String) async throws -> PairClaimResult {
        let body = try Self.encoder.encode(PairClaimRequest(code: code))
        let request = try makeRequest(path: "/pair/claim", method: "POST", body: body)
        return try await perform(request, decoding: PairClaimResult.self)
    }

    // MARK: - Status / dashboard

    func status() async throws -> Status {
        try await perform(makeRequest(path: "/status"), decoding: Status.self)
    }

    func dashboard() async throws -> Dashboard {
        try await perform(makeRequest(path: "/dashboard"), decoding: Dashboard.self)
    }

    // MARK: - Devices

    func devices() async throws -> [Device] {
        // Decoded row by row: one malformed device is dropped, not fatal.
        try await perform(makeRequest(path: "/devices"), decoding: LossyArray<Device>.self).elements
    }

    /// `GET /devices/{id}/trust`: score plus the factors behind it.
    func deviceTrust(id: Int) async throws -> TrustInfo {
        try await perform(makeRequest(path: "/devices/\(id)/trust"), decoding: TrustInfo.self)
    }

    /// `GET /devices/{id}/policy`.
    func devicePolicy(id: Int) async throws -> DevicePolicy {
        try await perform(makeRequest(path: "/devices/\(id)/policy"), decoding: DevicePolicy.self)
    }

    /// `PUT /devices/{id}/policy`. The backend replaces the whole policy, so
    /// send back every field of the current one.
    func updateDevicePolicy(id: Int, policy: DevicePolicy) async throws -> DevicePolicy {
        let body = try Self.encoder.encode(policy)
        let request = try makeRequest(path: "/devices/\(id)/policy", method: "PUT", body: body)
        return try await perform(request, decoding: DevicePolicy.self)
    }

    func updateDeviceAuthorization(id: Int, state: Int) async throws -> Device {
        let body = try Self.encoder.encode(DeviceAuthorizationRequest(state: state))
        let request = try makeRequest(path: "/devices/\(id)/authorization", method: "PATCH", body: body)
        return try await perform(request, decoding: Device.self)
    }

    func triggerScan() async throws {
        _ = try await perform(makeRequest(path: "/scan", method: "POST"))
    }

    // MARK: - Alerts

    func alerts(unresolvedOnly: Bool) async throws -> [Alert] {
        let query = [URLQueryItem(name: "unresolved_only", value: unresolvedOnly ? "true" : "false")]
        let request = try makeRequest(path: "/alerts", query: query)
        return try await perform(request, decoding: LossyArray<Alert>.self).elements
    }

    func resolveAlert(id: Int, resolved: Bool) async throws -> AlertResolveResult {
        let body = try Self.encoder.encode(AlertResolveRequest(resolved: resolved))
        let request = try makeRequest(path: "/alerts/\(id)", method: "PATCH", body: body)
        return try await perform(request, decoding: AlertResolveResult.self)
    }

    // MARK: - Settings

    func settings() async throws -> Settings {
        try await perform(makeRequest(path: "/settings"), decoding: Settings.self)
    }

    func updateSettings(_ update: SettingsUpdateRequest) async throws -> Settings {
        let body = try Self.encoder.encode(update)
        let request = try makeRequest(path: "/settings", method: "PATCH", body: body)
        return try await perform(request, decoding: Settings.self)
    }

    // MARK: - Health

    func health() async throws -> Health {
        try await perform(makeRequest(path: "/health"), decoding: Health.self)
    }

    // MARK: - Protection

    /// `GET /protection/status`. Older appliances answer 404 (see `isNotFound`).
    func protectionStatus() async throws -> ProtectionStatus {
        try await perform(makeRequest(path: "/protection/status"), decoding: ProtectionStatus.self)
    }
}

extension Error {
    /// True when the appliance rejected this phone's pairing token (revoked or never valid).
    var isUnauthorized: Bool {
        guard let clientError = self as? HomeRadarClient.ClientError,
              case .http(let status, _) = clientError else { return false }
        return status == 401
    }

    /// True when the appliance has no such route or item (e.g. an older appliance without a newer endpoint).
    var isNotFound: Bool {
        guard let clientError = self as? HomeRadarClient.ClientError,
              case .http(let status, _) = clientError else { return false }
        return status == 404
    }
}
