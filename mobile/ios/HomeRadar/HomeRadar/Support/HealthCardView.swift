import SwiftUI

/// Appliance health card: overall status, any warnings, and a few detail
/// lines. Used in both Overview and Settings.
struct HealthCardView: View {
    let health: Health

    private var summary: HealthSummary { HealthSummary(health) }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                Image(systemName: summary.isOK ? "checkmark.seal.fill" : "exclamationmark.triangle.fill")
                    .foregroundStyle(summary.isOK ? Color.green : Color.orange)
                Text(summary.headline)
                    .font(.headline)
            }

            ForEach(summary.warnings, id: \.self) { warning in
                Label(warning, systemImage: "exclamationmark.circle")
                    .font(.subheadline)
                    .foregroundStyle(Color.orange)
            }

            ForEach(summary.detailLines, id: \.self) { line in
                Text(line)
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
        .padding(.vertical, 4)
        .accessibilityElement(children: .combine)
    }
}
