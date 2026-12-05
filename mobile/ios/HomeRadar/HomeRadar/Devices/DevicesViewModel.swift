import Combine
import Foundation

@MainActor
final class DevicesViewModel: ObservableObject {
    @Published private(set) var devices: [Device] = []
    @Published var errorMessage: String?
    @Published private(set) var updatingDeviceIDs: Set<Int> = []
    /// Per-device internet policy, loaded when a row is expanded.
    @Published private(set) var policies: [Int: DevicePolicy] = [:]
    /// Per-device trust breakdown, loaded when a row is expanded and the
    /// snapshot did not already embed one.
    @Published private(set) var trustDetails: [Int: TrustInfo] = [:]

    private let session: AppSession
    private var cancellables: Set<AnyCancellable> = []

    init(session: AppSession) {
        self.session = session

        session.$dashboardState
            .receive(on: DispatchQueue.main)
            .sink { [weak self] state in
                guard let self else { return }
                if self.devices != state.devices { self.devices = state.devices }
            }
            .store(in: &cancellables)
    }

    /// Applies an authorization change via `PATCH /devices/{id}/authorization`
    /// and optimistically merges the returned device into the local list --
    /// the next websocket snapshot (within ~3s) will reconcile it either way.
    func setAuthorization(deviceID: Int, state: Int) async {
        updatingDeviceIDs.insert(deviceID)
        errorMessage = nil
        defer { updatingDeviceIDs.remove(deviceID) }

        do {
            let updated = try await session.client.updateDeviceAuthorization(id: deviceID, state: state)
            if let index = devices.firstIndex(where: { $0.id == deviceID }) {
                devices[index] = updated
            }
        } catch {
            session.handle(error)
            errorMessage = FriendlyError.message(for: error)
        }
    }

    /// Loads the extra details shown when a row expands: the internet policy
    /// (for the pause/resume button) and, if needed, the trust factors.
    func loadDetails(deviceID: Int) async {
        if let policy = try? await session.client.devicePolicy(id: deviceID) {
            policies[deviceID] = policy
        }
        let hasEmbeddedFactors = devices.first(where: { $0.id == deviceID })?.trust?.factors.isEmpty == false
        if !hasEmbeddedFactors, trustDetails[deviceID] == nil {
            if let trust = try? await session.client.deviceTrust(id: deviceID) {
                trustDetails[deviceID] = trust
            }
        }
    }

    /// Pauses or resumes a device's internet access via
    /// `PUT /devices/{id}/policy`. The backend replaces the whole policy, so
    /// the current one is fetched first and only `internet_enabled` changes.
    func setInternetPaused(deviceID: Int, paused: Bool) async {
        updatingDeviceIDs.insert(deviceID)
        errorMessage = nil
        defer { updatingDeviceIDs.remove(deviceID) }

        do {
            var policy = try await session.client.devicePolicy(id: deviceID)
            policy.internetEnabled = !paused
            let saved = try await session.client.updateDevicePolicy(id: deviceID, policy: policy)
            policies[deviceID] = saved
        } catch {
            session.handle(error)
            errorMessage = FriendlyError.message(for: error)
        }
    }
}
