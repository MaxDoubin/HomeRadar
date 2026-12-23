import Foundation
import SwiftUI

/// Full-screen connect flow shown instead of the tab bar whenever no saved
/// appliance address+token exists (see `RootView`).
///
/// Step 1: enter/discover the appliance address.
/// Step 2: enter the 6-digit pairing code (read off the household's web
/// dashboard) and claim it via `POST /pair/claim`.
/// Step 3: success -- store the address+token and hand off to the tabs.
struct ConnectView: View {
    @EnvironmentObject private var session: AppSession
    @StateObject private var discovery = ApplianceDiscovery()

    private enum Step {
        case address
        case code
        case success
    }

    @State private var step: Step = .address
    @State private var address: String = ""
    @State private var code: String = ""
    @State private var errorMessage: String?
    @State private var isBusy = false
    @State private var showPublicHostWarning = false
    /// The address the person already confirmed despite the warning.
    @State private var confirmedPublicAddress: String?

    var body: some View {
        NavigationStack {
            Group {
                switch step {
                case .address: addressStep
                case .code: codeStep
                case .success: successStep
                }
            }
            .confirmationDialog(
                "This doesn't look like a home network address",
                isPresented: $showPublicHostWarning,
                titleVisibility: .visible
            ) {
                Button("Pair anyway", role: .destructive) {
                    confirmedPublicAddress = address.trimmingCharacters(in: .whitespacesAndNewlines)
                    errorMessage = nil
                    step = .code
                }
                Button("Cancel", role: .cancel) {}
            } message: {
                Text("HomeRadar talks to your appliance without encryption, which is only safe on your own home Wi-Fi. Only continue if you're sure this address is your appliance.")
            }
            .navigationTitle("Connect to HomeRadar")
            .navigationBarTitleDisplayMode(.inline)
            .onAppear {
                // After an unpair the address is kept, so re-pairing only needs a new code.
                if address.isEmpty, let saved = session.connectionStore.address {
                    address = saved
                }
            }
        }
    }

    // MARK: - Step 1: address

    private var addressStep: some View {
        Form {
            if let notice = session.pairingNotice {
                Section { Text(notice).foregroundStyle(.red) }
            }

            Section("Appliance Address") {
                TextField("e.g. 192.168.1.20:8000", text: $address)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .keyboardType(.URL)
            }

            Section {
                Button {
                    if discovery.isBrowsing {
                        discovery.stop()
                    } else {
                        discovery.start()
                    }
                } label: {
                    Label(
                        discovery.isBrowsing ? "Stop Scanning" : "Scan for HomeRadar on this network",
                        systemImage: "wifi"
                    )
                }

                if discovery.isBrowsing && discovery.discovered.isEmpty {
                    HStack {
                        ProgressView()
                        Text("Scanning\u{2026}")
                            .foregroundStyle(.secondary)
                    }
                }

                if discovery.discovered.count > 1 {
                    Text("More than one device calls itself HomeRadar. Pick the address your HomeRadar screen shows.")
                        .foregroundStyle(.red)
                }

                ForEach(discovery.discovered) { candidate in
                    Button {
                        address = candidate.addressString
                        discovery.stop()
                    } label: {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(candidate.name).font(.headline)
                            Text(candidate.addressString)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                    }
                }
            } header: {
                Text("Discovery")
            } footer: {
                Text("Not every network shows results here. If nothing appears, enter the address shown on your HomeRadar dashboard directly.")
            }

            if let errorMessage {
                Section {
                    Text(errorMessage).foregroundStyle(.red)
                }
            }

            Section {
                Button("Continue") {
                    errorMessage = nil
                    discovery.stop()
                    let trimmed = address.trimmingCharacters(in: .whitespacesAndNewlines)
                    if needsPublicHostConfirmation(trimmed) && confirmedPublicAddress != trimmed {
                        showPublicHostWarning = true
                    } else {
                        step = .code
                    }
                }
                .disabled(address.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }
        }
        .onDisappear { discovery.stop() }
    }

    // MARK: - Step 2: pairing code

    private var codeStep: some View {
        Form {
            // Any device on the Wi-Fi can call itself HomeRadar, and it would receive the code.
            Section {
                Text(address.trimmingCharacters(in: .whitespacesAndNewlines)).font(.headline)
            } header: {
                Text("Check the address")
            } footer: {
                Text("Your HomeRadar screen shows this address next to the code. If it shows another one, go back and type that address.")
            }

            Section {
                TextField("123456", text: $code)
                    .keyboardType(.numberPad)
                    .textContentType(.oneTimeCode)
                    .onChange(of: code) { newValue in
                        code = String(newValue.filter(\.isNumber).prefix(6))
                    }
            } header: {
                Text("Pairing Code")
            } footer: {
                Text("Enter the 6-digit pairing code. You can make one in Settings on your HomeRadar dashboard.")
            }

            if let errorMessage {
                Section {
                    Text(errorMessage).foregroundStyle(.red)
                }
            }

            Section {
                Button {
                    claimCode()
                } label: {
                    if isBusy {
                        ProgressView()
                    } else {
                        Text("Pair")
                    }
                }
                .disabled(code.count != 6 || isBusy)

                Button("Back") {
                    errorMessage = nil
                    step = .address
                }
                .disabled(isBusy)
            }
        }
    }

    // MARK: - Step 3: success

    private var successStep: some View {
        VStack(spacing: 16) {
            Image(systemName: "checkmark.circle.fill")
                .font(.system(size: 64))
                .foregroundStyle(.green)
            Text("Paired!")
                .font(.title2.bold())
            Text("HomeRadar is ready.")
                .foregroundStyle(.secondary)
        }
        .padding()
        .task {
            session.startLiveUpdates()
        }
    }

    // MARK: - Actions

    private func claimCode() {
        isBusy = true
        errorMessage = nil
        let trimmedAddress = address.trimmingCharacters(in: .whitespacesAndNewlines)
        let pairingClient = HomeRadarClient(baseAddress: trimmedAddress, token: nil)

        Task {
            do {
                let result = try await pairingClient.pairClaim(code: code)
                session.completeConnection(address: trimmedAddress, token: result.token)
                isBusy = false
                step = .success
            } catch {
                isBusy = false
                errorMessage = FriendlyError.message(for: error, context: .pairing)
            }
        }
    }
}
