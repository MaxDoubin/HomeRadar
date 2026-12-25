import SwiftUI

struct SettingsView: View {
    @ObservedObject var viewModel: SettingsViewModel

    var body: some View {
        NavigationStack {
            Form {
                Section("Household") {
                    TextField("Household name", text: $viewModel.householdName)
                    TextField("Digest email", text: $viewModel.digestEmail)
                        .textInputAutocapitalization(.never)
                        .keyboardType(.emailAddress)
                }

                Section("Network") {
                    HStack {
                        Text("DNS Filtering")
                        Spacer()
                        Text(viewModel.dnsEnabled ? "On" : "Off (set on the appliance)")
                            .foregroundStyle(.secondary)
                    }
                    TextField("Upstream DNS", text: $viewModel.dnsUpstream)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                }

                Section {
                    Toggle("Alert Notifications", isOn: Binding(
                        get: { viewModel.notificationsEnabled },
                        set: { newValue in
                            Task { await viewModel.setNotificationsEnabled(newValue) }
                        }
                    ))
                    Toggle("Background monitoring", isOn: Binding(
                        get: { viewModel.backgroundMonitoringEnabled },
                        set: { newValue in
                            Task { await viewModel.setBackgroundMonitoringEnabled(newValue) }
                        }
                    ))
                } header: {
                    Text("This phone")
                } footer: {
                    Text("These settings apply to this phone only. Background monitoring checks for new alerts now and then while the app is closed; iOS decides when it runs, so alerts can be delayed. HomeRadar also catches up every time you open it.")
                }

                if let health = viewModel.health {
                    Section("Appliance health") {
                        HealthCardView(health: health)
                    }
                }

                if let statusMessage = viewModel.statusMessage {
                    Section { Text(statusMessage).foregroundStyle(.green) }
                }
                if let errorMessage = viewModel.errorMessage {
                    Section { Text(errorMessage).foregroundStyle(.red) }
                }

                Section {
                    Button("Save Changes") {
                        Task { await viewModel.save() }
                    }
                }

                Section {
                    Button("Forget This Appliance", role: .destructive) {
                        viewModel.forgetAppliance()
                    }
                }
            }
            .navigationTitle("Settings")
            .task {
                await viewModel.load()
            }
            .overlay {
                if viewModel.isLoading {
                    ProgressView()
                }
            }
        }
    }
}
