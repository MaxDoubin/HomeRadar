import SwiftUI

struct OverviewView: View {
    @ObservedObject var viewModel: OverviewViewModel

    var body: some View {
        NavigationStack {
            List {
                Section {
                    HStack {
                        Circle()
                            .fill(indicatorColor)
                            .frame(width: 10, height: 10)
                        Text(connectionLabel)
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        Spacer()
                        if let updated = viewModel.lastUpdated {
                            (Text("Updated ") + Text(updated, style: .relative) + Text(" ago"))
                                .font(.caption2)
                                .foregroundStyle(.secondary)
                        }
                    }
                    .accessibilityElement(children: .combine)
                }

                securitySection

                if let protection = viewModel.protection {
                    Section("Protection") {
                        ProtectionCardView(protection: protection)
                    }
                }

                if let health = viewModel.health {
                    Section("Appliance health") {
                        HealthCardView(health: health)
                    }
                }

                Section {
                    Button {
                        Task { await viewModel.triggerScan() }
                    } label: {
                        if viewModel.isScanning {
                            HStack {
                                ProgressView()
                                Text("Scanning\u{2026}")
                            }
                        } else {
                            Label("Scan Network Now", systemImage: "arrow.clockwise")
                        }
                    }
                    .disabled(viewModel.isScanning)

                    if let message = viewModel.scanErrorMessage {
                        Text(message)
                            .font(.caption)
                            .foregroundStyle(.red)
                    }
                }
            }
            .navigationTitle("Overview")
            .task {
                await viewModel.loadHealth()
                await viewModel.loadProtection()
            }
            .refreshable {
                await viewModel.loadHealth()
                await viewModel.loadProtection()
            }
        }
    }

    // MARK: - Security section

    @ViewBuilder
    private var securitySection: some View {
        switch viewModel.scoreDisplay {
        case .value(let score):
            Section("Security") {
                HStack(spacing: 16) {
                    ScoreRing(score: score)
                        .frame(width: 80, height: 80)

                    if let summary = viewModel.summary {
                        VStack(alignment: .leading, spacing: 4) {
                            Text("Household grade")
                                .font(.subheadline)
                                .foregroundStyle(.secondary)
                            Text(summary.letter)
                                .font(.largeTitle.bold())
                                .foregroundStyle(toneColor(gradeTone(summary.letter)))
                            Text(summary.verdict)
                                .font(.subheadline)
                        }
                    }
                }
                .padding(.vertical, 12)

                if let summary = viewModel.summary {
                    Text(summary.headline.text)
                        .font(.subheadline)
                        .foregroundStyle(toneColor(summary.headline.tone))

                    ForEach(Array(summary.reasons.enumerated()), id: \.offset) { entry in
                        Text("\u{2022} \(entry.element)")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }

                metricRow(title: "Open Alerts", value: "\(viewModel.dashboardState.openAlertCount)")
                metricRow(title: "Devices", value: "\(viewModel.dashboardState.deviceCount)")
                if let threats = viewModel.dashboardState.threatsBlocked {
                    metricRow(title: "Threats blocked", value: "\(threats)")
                }
                if let trackers = viewModel.dashboardState.trackersBlocked {
                    metricRow(title: "Trackers blocked", value: "\(trackers)")
                }
            }
        case .connecting:
            Section("Security") {
                HStack(spacing: 12) {
                    ProgressView()
                    Text("Connecting\u{2026}")
                        .foregroundStyle(.secondary)
                }
                .padding(.vertical, 12)
                .accessibilityElement(children: .combine)
            }
        case .unreachable:
            Section("Security") {
                VStack(alignment: .leading, spacing: 8) {
                    Label("Can't reach your appliance", systemImage: "wifi.exclamationmark")
                        .font(.headline)
                    Text("Make sure this phone is on your home Wi-Fi and your appliance is powered on.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                    Button("Retry") {
                        viewModel.retry()
                    }
                    .buttonStyle(.borderedProminent)
                }
                .padding(.vertical, 8)
            }
        }
    }

    private func toneColor(_ tone: HeadlineTone) -> Color {
        switch tone {
        case .good: return .green
        case .warn: return .orange
        case .danger: return .red
        }
    }

    private var connectionLabel: String {
        switch viewModel.socketState {
        case .connected: return "Live"
        case .connecting: return "Connecting\u{2026}"
        case .disconnected: return "Disconnected"
        }
    }

    private var indicatorColor: Color {
        switch viewModel.socketState {
        case .connected: return .green
        case .connecting: return .yellow
        case .disconnected: return .red
        }
    }

    private func metricRow(title: String, value: String) -> some View {
        HStack {
            Text(title)
            Spacer()
            Text(value).foregroundStyle(.secondary)
        }
        .accessibilityElement(children: .combine)
    }
}

struct ScoreRing: View {
    let score: Int?

    var color: Color {
        guard let score else { return .gray }
        if score >= 85 { return Color(red: 57/255, green: 230/255, blue: 162/255) }
        if score >= 65 { return Color(red: 245/255, green: 184/255, blue: 75/255) }
        return Color(red: 255/255, green: 107/255, blue: 105/255)
    }

    private var fraction: CGFloat {
        guard let score else { return 0 }
        return CGFloat(min(max(score, 0), 100)) / 100
    }

    var body: some View {
        ZStack {
            Circle()
                .stroke(Color.secondary.opacity(0.2), lineWidth: 6)
            Circle()
                .trim(from: 0, to: fraction)
                .stroke(color, style: StrokeStyle(lineWidth: 6, lineCap: .round))
                .rotationEffect(.degrees(-90))
                .animation(.easeInOut(duration: 1.0), value: score)
            Text(score.map { "\($0)" } ?? "\u{2013}")
                .font(.title2)
                .bold()
                .foregroundStyle(color)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(scoreAccessibilityLabel(score: score))
    }
}
