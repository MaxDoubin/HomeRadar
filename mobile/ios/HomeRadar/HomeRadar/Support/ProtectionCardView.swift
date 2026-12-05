import SwiftUI

/// "Am I protected?" card on the Overview: the appliance's headline with a
/// coloured state. The icon and label repeat the state so colour is never the
/// only cue.
struct ProtectionCardView: View {
    let protection: ProtectionStatus

    private var color: Color {
        switch protection.levelKind {
        case .protected: return .green
        case .partial: return .orange
        case .unprotected: return .red
        case .off, .unknown: return .secondary
        }
    }

    private var iconName: String {
        switch protection.levelKind {
        case .protected: return "checkmark.shield.fill"
        case .partial: return "exclamationmark.shield.fill"
        case .unprotected: return "xmark.shield.fill"
        case .off: return "shield.slash"
        case .unknown: return "shield"
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                Image(systemName: iconName)
                Text(protection.levelKind.label)
                    .font(.headline)
            }
            .foregroundStyle(color)

            Text(protection.displayHeadline)
                .font(.subheadline)

            if let coverage = protection.coverageLine {
                Text(coverage)
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
        .padding(.vertical, 4)
        .accessibilityElement(children: .combine)
    }
}
