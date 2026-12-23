import Foundation
import SwiftUI

struct DeviceRowView: View {
    let device: Device
    let isUpdating: Bool
    /// Loaded when the row is expanded; nil until then.
    let policy: DevicePolicy?
    /// Trust breakdown fetched on expand (used when the snapshot had none).
    let fetchedTrust: TrustInfo?
    let onExpand: () -> Void
    let onSetAuthorization: (Int) -> Void
    let onSetPaused: (Bool) -> Void

    @State private var expanded = false
    @State private var confirmingBlock = false

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(device.friendlyName)
                    .font(.headline)
                Spacer()
                authorizationBadge
            }

            if !subtitle.isEmpty {
                Text(subtitle)
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }

            HStack(spacing: 12) {
                Label(device.ip ?? "unknown IP", systemImage: "network")
                Label(deviceTypeLabel(device.deviceType), systemImage: "tag")
                Label(lastSeenLabel, systemImage: "clock")
            }
            .font(.caption2)
            .foregroundStyle(.secondary)

            trustChip

            if isUpdating {
                ProgressView()
                    .padding(.top, 2)
            } else {
                actionRow
            }

            Button {
                expanded.toggle()
            } label: {
                Label(expanded ? "Hide details" : "Why this score and more", systemImage: expanded ? "chevron.up" : "chevron.down")
                    .font(.caption)
            }
            .buttonStyle(.borderless)

            if expanded {
                details
            }
        }
        .padding(.vertical, 4)
        .onChange(of: expanded) { isExpanded in
            if isExpanded { onExpand() }
        }
        .confirmationDialog(
            "Block \(device.friendlyName)?",
            isPresented: $confirmingBlock,
            titleVisibility: .visible
        ) {
            Button("Block device", role: .destructive) {
                onSetAuthorization(DeviceAuthorizationState.blocked.rawValue)
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Websites and most apps will stop working on it while it uses Home Radar. It stays on your Wi-Fi. You can unblock it later.")
        }
    }

    // MARK: - Pieces

    /// Trust and Block live in confirmed buttons rather than a segmented
    /// control, so a stray tap can't block a device.
    private var actionRow: some View {
        HStack(spacing: 16) {
            if device.isAuthorized == DeviceAuthorizationState.blocked.rawValue {
                Button("Unblock") {
                    onSetAuthorization(DeviceAuthorizationState.pending.rawValue)
                }
            } else {
                if device.isAuthorized != DeviceAuthorizationState.authorized.rawValue {
                    Button("Trust") {
                        onSetAuthorization(DeviceAuthorizationState.authorized.rawValue)
                    }
                }
                Button("Block", role: .destructive) {
                    confirmingBlock = true
                }
            }
            Spacer()
        }
        .buttonStyle(.borderless)
        .padding(.top, 2)
    }

    private var trustChip: some View {
        let score = device.effectiveTrustScore
        let color = trustColor(score)
        return Text("Trust \(score)/100 \u{00B7} \(trustBand(score))")
            .font(.caption2.bold())
            .padding(.horizontal, 8)
            .padding(.vertical, 2)
            .background(color.opacity(0.15))
            .foregroundStyle(color)
            .clipShape(Capsule())
    }

    @ViewBuilder
    private var details: some View {
        let factors = displayedFactors
        VStack(alignment: .leading, spacing: 4) {
            if factors.isEmpty {
                Text(fetchedTrust == nil && device.trust == nil ? "Loading details\u{2026}" : "No score details available yet.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            } else {
                ForEach(Array(factors.enumerated()), id: \.offset) { entry in
                    Text("\u{2022} \(entry.element.displayText)")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }

            if let policy, !isUpdating {
                Button(policy.internetEnabled ? "Pause internet" : "Resume internet") {
                    onSetPaused(policy.internetEnabled)
                }
                .buttonStyle(.borderless)
                .font(.caption)
                .padding(.top, 2)
                if !policy.internetEnabled {
                    Text("Internet is paused for this device.")
                        .font(.caption2)
                        .foregroundStyle(Color.orange)
                }
            }
        }
        .padding(.top, 2)
    }

    private var displayedFactors: [TrustFactor] {
        if let embedded = device.trust?.factors, !embedded.isEmpty { return embedded }
        return fetchedTrust?.factors ?? []
    }

    private func trustColor(_ score: Int) -> Color {
        switch trustBand(score) {
        case "good": return .green
        case "fair": return .orange
        default: return .red
        }
    }

    private var subtitle: String {
        [device.vendor, device.model].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " \u{00B7} ")
    }

    /// Falls back to "unknown" rather than crashing when `last_seen` can't
    /// be parsed -- see `HomeRadarDateParsing`.
    private var lastSeenLabel: String {
        guard let label = RelativeTime.label(forTimestamp: device.lastSeen) else { return "last seen unknown" }
        return "seen \(label)"
    }

    private var authorizationBadge: some View {
        let (text, color): (String, Color) = {
            switch device.isAuthorized {
            case DeviceAuthorizationState.authorized.rawValue: return ("Authorized", .green)
            case DeviceAuthorizationState.blocked.rawValue: return ("Blocked", .red)
            default: return ("Pending", .orange)
            }
        }()
        return Text(text)
            .font(.caption2.bold())
            .padding(.horizontal, 8)
            .padding(.vertical, 2)
            .background(color.opacity(0.15))
            .foregroundStyle(color)
            .clipShape(Capsule())
    }
}
