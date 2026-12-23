import Foundation
import SwiftUI

struct AlertsView: View {
    @ObservedObject var viewModel: AlertsViewModel

    /// The alert whose device the person is being asked to confirm blocking.
    @State private var alertToBlock: Alert?

    var body: some View {
        NavigationStack {
            List {
                if let errorMessage = viewModel.errorMessage {
                    Text(errorMessage).foregroundStyle(.red)
                }
                if let statusMessage = viewModel.statusMessage {
                    Text(statusMessage).foregroundStyle(.green)
                }
                if let showing = viewModel.showingLabel {
                    Text(showing)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                ForEach(viewModel.alerts) { alert in
                    alertRow(alert)
                }
            }
            .navigationTitle("Alerts")
            .overlay {
                if viewModel.alerts.isEmpty {
                    emptyState
                }
            }
            .confirmationDialog(
                blockDialogTitle,
                isPresented: Binding(
                    get: { alertToBlock != nil },
                    set: { isShowing in
                        if !isShowing { alertToBlock = nil }
                    }
                ),
                titleVisibility: .visible
            ) {
                Button("Block device", role: .destructive) {
                    if let alert = alertToBlock {
                        Task {
                            await viewModel.setAuthorization(
                                for: alert,
                                state: DeviceAuthorizationState.blocked.rawValue
                            )
                        }
                    }
                    alertToBlock = nil
                }
                Button("Cancel", role: .cancel) {
                    alertToBlock = nil
                }
            } message: {
                Text("Websites and most apps will stop working on it while it uses Home Radar. It stays on your Wi-Fi. You can unblock it later from the Devices tab.")
            }
        }
    }

    private var blockDialogTitle: String {
        if let alert = alertToBlock {
            return "Block \(viewModel.deviceName(for: alert) ?? "this device")?"
        }
        return "Block this device?"
    }

    private var emptyState: some View {
        VStack(spacing: 8) {
            Image(systemName: "checkmark.shield")
                .font(.largeTitle)
                .foregroundStyle(.secondary)
            Text("No open alerts")
                .foregroundStyle(.secondary)
        }
    }

    private func alertRow(_ alert: Alert) -> some View {
        let item = viewModel.presentation(for: alert)
        return VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline) {
                SeverityChip(severity: item.severity)
                Text(item.title).font(.headline)
            }

            if item.deviceName != nil || item.timeLabel != nil {
                Text([item.deviceName, item.timeLabel].compactMap { $0 }.joined(separator: " \u{00B7} "))
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }

            if item.simulated {
                Text("Simulated alert (demo)")
                    .font(.caption2.bold())
                    .foregroundStyle(.secondary)
            }

            Text(item.meaning)
                .font(.subheadline)

            Text("What to do: \(item.action)")
                .font(.subheadline)
                .foregroundStyle(.secondary)

            if let details = item.details {
                Text(details)
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }

            HStack(spacing: 16) {
                if viewModel.busyAlertIDs.contains(alert.id) {
                    ProgressView()
                } else {
                    Button("Resolve") {
                        Task { await viewModel.resolve(alertID: alert.id) }
                    }
                    if item.canTrust {
                        Button("Trust") {
                            Task {
                                await viewModel.setAuthorization(
                                    for: alert,
                                    state: DeviceAuthorizationState.authorized.rawValue
                                )
                            }
                        }
                    }
                    if item.canBlock {
                        Button("Block", role: .destructive) {
                            alertToBlock = alert
                        }
                    }
                }
                Spacer()
            }
            .buttonStyle(.borderless)
        }
        .padding(.vertical, 4)
        .accessibilityElement(children: .contain)
    }
}
