import SwiftUI

extension AlertSeverity {
    /// Critical red, warning orange, info blue.
    var color: Color {
        switch self {
        case .critical: return .red
        case .warning: return .orange
        case .info: return .blue
        }
    }
}

/// Small capsule showing an alert's severity with an icon and a word, so it
/// does not rely on colour alone.
struct SeverityChip: View {
    let severity: AlertSeverity

    var body: some View {
        Label(severity.label, systemImage: severity.symbolName)
            .font(.caption2.bold())
            .padding(.horizontal, 8)
            .padding(.vertical, 2)
            .background(severity.color.opacity(0.15))
            .foregroundStyle(severity.color)
            .clipShape(Capsule())
    }
}
