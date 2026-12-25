import Foundation
import Network
import os

/// Pure backoff schedule for websocket reconnect attempts.
func nextBackoffInterval(previous: TimeInterval) -> TimeInterval {
    let base: TimeInterval = 2.5
    let cap: TimeInterval = 15
    guard previous > 0 else { return base }
    return min(previous * 2, cap)
}

/// Pure staleness check for the watchdog: true when no frame has arrived for
/// longer than `threshold` seconds.
func isSocketStale(lastFrame: Date, now: Date, threshold: TimeInterval) -> Bool {
    now.timeIntervalSince(lastFrame) > threshold
}

enum DashboardSocketState: Equatable {
    case disconnected
    case connecting
    case connected
}

/// Maintains an authenticated dashboard WebSocket and reconnects with capped
/// exponential backoff. Credentials are sent in the upgrade request header,
/// never in the URL.
///
/// Liveness: the connection counts as open once a ping is answered (not on
/// the first decoded frame), pings go out periodically, and a watchdog tears
/// the socket down and reconnects when no frame has arrived for ~10 seconds
/// (the appliance pushes a snapshot about every 3 seconds). An
/// `NWPathMonitor` reconnects immediately when the network comes back. The
/// backoff only resets after a frame actually arrives.
@MainActor
final class DashboardSocket {
    /// Close code the appliance sends when the pairing token is missing or revoked.
    static let tokenRejectedCloseCode = 4401
    /// No frame for this long means the connection is dead.
    static let staleThreshold: TimeInterval = 10
    static let watchdogTick: TimeInterval = 2

    var onSnapshot: ((SnapshotMessage) -> Void)?
    var onStateChange: ((DashboardSocketState) -> Void)?
    /// Called (instead of retrying) once the appliance has rejected this phone's token.
    var onUnauthorized: (() -> Void)?

    private let client: HomeRadarClient
    private let session: URLSession
    private static let decoder = JSONDecoder()
    private static let log = Logger(subsystem: "org.homeradar.app", category: "socket")

    private var task: URLSessionWebSocketTask?
    private var receiveLoopTask: Task<Void, Never>?
    private var retryTask: Task<Void, Never>?
    private var heartbeatTask: Task<Void, Never>?
    private var pathMonitor: NWPathMonitor?
    private var lastPathSatisfied: Bool?
    private var lastFrameAt = Date()
    private var currentBackoff: TimeInterval = 0
    private var isStopped = true

    init(client: HomeRadarClient, session: URLSession = .shared) {
        self.client = client
        self.session = session
    }

    func start() {
        guard isStopped else { return }
        isStopped = false
        currentBackoff = 0
        startPathMonitor()
        connectOnce()
    }

    func stop() {
        isStopped = true
        retryTask?.cancel()
        retryTask = nil
        stopPathMonitor()
        teardownConnection()
        onStateChange?(.disconnected)
    }

    // MARK: - Connection

    private func connectOnce() {
        guard !isStopped else { return }
        onStateChange?(.connecting)
        do {
            var request = URLRequest(url: try client.webSocketURL())
            request.timeoutInterval = 15
            client.attachAuth(&request)
            let newTask = session.webSocketTask(with: request)
            task = newTask
            lastFrameAt = Date()
            newTask.resume()
            listen(on: newTask)
            startHeartbeat(for: newTask)
            // A answered ping proves the upgrade completed: the socket is open.
            newTask.sendPing { [weak self] error in
                guard error == nil else { return }
                Task { @MainActor [weak self] in
                    self?.socketOpened(task: newTask)
                }
            }
        } catch {
            scheduleRetry()
        }
    }

    private func socketOpened(task opened: URLSessionWebSocketTask) {
        guard !isStopped, task === opened else { return }
        onStateChange?(.connected)
    }

    /// Cancels the current socket and its loops without scheduling anything.
    private func teardownConnection() {
        receiveLoopTask?.cancel()
        receiveLoopTask = nil
        heartbeatTask?.cancel()
        heartbeatTask = nil
        task?.cancel(with: .goingAway, reason: nil)
        task = nil
    }

    private func listen(on task: URLSessionWebSocketTask) {
        receiveLoopTask = Task { [weak self] in
            guard let self else { return }
            while !Task.isCancelled {
                do {
                    let message = try await task.receive()
                    self.handle(message)
                } catch {
                    if Task.isCancelled || self.isStopped || self.task !== task { return }
                    self.heartbeatTask?.cancel()
                    self.heartbeatTask = nil
                    self.onStateChange?(.disconnected)
                    let rejected = await self.tokenWasRejected(by: task)
                    // The REST check suspends; the socket may have been torn
                    // down or replaced meanwhile (path change, stop, stale
                    // watchdog). Don't schedule a stray reconnect for it.
                    if Task.isCancelled || self.isStopped || self.task !== task { return }
                    if rejected {
                        self.isStopped = true
                        self.stopPathMonitor()
                        self.onUnauthorized?()
                        return
                    }
                    self.scheduleRetry()
                    return
                }
            }
        }
    }

    private func tokenWasRejected(by task: URLSessionWebSocketTask) async -> Bool {
        if task.closeCode.rawValue == Self.tokenRejectedCloseCode { return true }
        guard let http = task.response as? HTTPURLResponse else { return false }
        if http.statusCode == 401 { return true }
        // The appliance rejects a bad token by closing before the upgrade completes,
        // which surfaces as HTTP 403 -- confirm over REST before unpairing.
        guard http.statusCode == 403 else { return false }
        do {
            _ = try await client.devices()
            return false
        } catch {
            return error.isUnauthorized
        }
    }

    private func handle(_ message: URLSessionWebSocketTask.Message) {
        let data: Data?
        switch message {
        case .data(let raw):
            data = raw
        case .string(let text):
            data = Data(text.utf8)
        @unknown default:
            data = nil
        }
        // Any frame proves the connection is alive and ends the backoff
        // escalation, even if this particular frame turns out to be unreadable.
        lastFrameAt = Date()
        currentBackoff = 0
        guard let data else { return }
        do {
            let snapshot = try Self.decoder.decode(SnapshotMessage.self, from: data)
            onStateChange?(.connected)
            onSnapshot?(snapshot)
        } catch {
            Self.log.warning("Ignoring an undecodable frame: \(error.localizedDescription)")
        }
    }

    // MARK: - Watchdog

    /// Sends a ping every other tick and tears the socket down when frames stop.
    private func startHeartbeat(for target: URLSessionWebSocketTask) {
        heartbeatTask?.cancel()
        heartbeatTask = Task { [weak self] in
            var ticks = 0
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: UInt64(DashboardSocket.watchdogTick * 1_000_000_000))
                guard let self, !Task.isCancelled, !self.isStopped, self.task === target else { return }
                if isSocketStale(lastFrame: self.lastFrameAt, now: Date(), threshold: DashboardSocket.staleThreshold) {
                    self.connectionWentStale()
                    return
                }
                ticks += 1
                if ticks % 2 == 0 {
                    target.sendPing { _ in }
                }
            }
        }
    }

    private func connectionWentStale() {
        Self.log.info("No frame for \(DashboardSocket.staleThreshold) seconds; reconnecting")
        teardownConnection()
        onStateChange?(.disconnected)
        scheduleRetry()
    }

    // MARK: - Network path

    private func startPathMonitor() {
        stopPathMonitor()
        lastPathSatisfied = nil
        let monitor = NWPathMonitor()
        monitor.pathUpdateHandler = { [weak self] path in
            let satisfied = path.status == .satisfied
            Task { @MainActor [weak self] in
                self?.pathChanged(satisfied: satisfied)
            }
        }
        monitor.start(queue: DispatchQueue(label: "org.homeradar.app.pathmonitor"))
        pathMonitor = monitor
    }

    private func stopPathMonitor() {
        pathMonitor?.cancel()
        pathMonitor = nil
        lastPathSatisfied = nil
    }

    /// Reconnects right away when connectivity returns after a gap.
    private func pathChanged(satisfied: Bool) {
        let previous = lastPathSatisfied
        lastPathSatisfied = satisfied
        guard !isStopped, satisfied, previous == false else { return }
        retryTask?.cancel()
        retryTask = nil
        teardownConnection()
        connectOnce()
    }

    // MARK: - Retry

    private func scheduleRetry() {
        guard !isStopped, retryTask == nil else { return }
        task = nil
        let wait = nextBackoffInterval(previous: currentBackoff)
        currentBackoff = wait
        retryTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(wait * 1_000_000_000))
            guard let self, !Task.isCancelled, !self.isStopped else { return }
            self.retryTask = nil
            self.connectOnce()
        }
    }
}
