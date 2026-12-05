import Combine
import Foundation

/// Overview screen state, sourced from the shared `AppSession`'s live
/// websocket-driven `DashboardState`. REST calls: the explicit "Scan Network
/// Now" action, the appliance health card and the Protection card.
@MainActor
final class OverviewViewModel: ObservableObject {
    @Published private(set) var dashboardState: DashboardState = .empty
    @Published private(set) var socketState: DashboardSocketState = .disconnected
    @Published private(set) var lastUpdated: Date?
    @Published private(set) var restFailed = false
    @Published private(set) var health: Health?
    /// Nil hides the Protection card (not loaded yet, or the appliance is too old to have it).
    @Published private(set) var protection: ProtectionStatus?
    @Published private(set) var isScanning = false
    @Published var scanErrorMessage: String?

    private let session: AppSession
    private var cancellables: Set<AnyCancellable> = []

    init(session: AppSession) {
        self.session = session

        // Each sink assigns only on a real change so identical frames don't
        // invalidate the view.
        session.$dashboardState
            .receive(on: DispatchQueue.main)
            .sink { [weak self] state in
                guard let self else { return }
                if self.dashboardState != state { self.dashboardState = state }
            }
            .store(in: &cancellables)

        session.$socketState
            .receive(on: DispatchQueue.main)
            .sink { [weak self] state in
                guard let self else { return }
                if self.socketState != state { self.socketState = state }
            }
            .store(in: &cancellables)

        session.$lastUpdated
            .receive(on: DispatchQueue.main)
            .sink { [weak self] date in
                guard let self else { return }
                if self.lastUpdated != date { self.lastUpdated = date }
            }
            .store(in: &cancellables)

        session.$restFailed
            .receive(on: DispatchQueue.main)
            .sink { [weak self] failed in
                guard let self else { return }
                if self.restFailed != failed { self.restFailed = failed }
            }
            .store(in: &cancellables)
    }

    var scoreDisplay: ScoreDisplay {
        computeScoreDisplay(score: dashboardState.securityScore, socketState: socketState, restFailed: restFailed)
    }

    var summary: OverviewSummary? {
        makeOverviewSummary(state: dashboardState)
    }

    func retry() {
        session.retryConnection()
        Task {
            await loadHealth()
            await loadProtection()
        }
    }

    /// Loads `GET /health` for the appliance health card. A failure just
    /// leaves the card hidden; it must not look like an appliance problem.
    func loadHealth() async {
        do {
            let loaded = try await session.client.health()
            if health != loaded { health = loaded }
        } catch {
            session.handle(error)
        }
    }

    /// Loads `GET /protection/status` for the Protection card. A 404 means an
    /// older appliance without the route, so the card is hidden; any other
    /// failure keeps what was last shown.
    func loadProtection() async {
        do {
            let loaded = try await session.client.protectionStatus()
            if protection != loaded { protection = loaded }
        } catch {
            session.handle(error)
            if error.isNotFound, protection != nil { protection = nil }
        }
    }

    func triggerScan() async {
        isScanning = true
        scanErrorMessage = nil
        defer { isScanning = false }
        do {
            try await session.client.triggerScan()
        } catch {
            session.handle(error)
            scanErrorMessage = FriendlyError.message(for: error)
        }
    }
}
