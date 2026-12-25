package com.homeradar.app.settings

import android.content.Intent
import android.provider.Settings as AndroidSettings
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.core.app.NotificationManagerCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.homeradar.app.DashboardViewModel
import com.homeradar.app.notify.BackgroundMonitor
import com.homeradar.core.net.isValidUpstreamList
import kotlinx.coroutines.launch
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

private val DNS_PRESETS = listOf(
    "Cloudflare" to "1.1.1.1,1.0.0.1",
    "Google" to "8.8.8.8,8.8.4.4",
    "Quad9" to "9.9.9.9,149.112.112.112",
)

/**
 * Per-phone preferences (notifications, background monitoring), appliance settings
 * (`getSettings`/`patchSettings`), the manual scan, and "Sign out of this phone".
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun SettingsScreen(viewModel: DashboardViewModel) {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current

    var isLoading by remember { mutableStateOf(true) }
    var isSaving by remember { mutableStateOf(false) }
    var isScanning by remember { mutableStateOf(false) }
    var statusMessage by remember { mutableStateOf<String?>(null) }
    var confirmSignOut by remember { mutableStateOf(false) }

    var householdName by remember { mutableStateOf("") }
    var digestEmail by remember { mutableStateOf("") }
    var dnsUpstream by remember { mutableStateOf("") }
    var dnsEnabled by remember { mutableStateOf(false) }
    var phoneNotificationsAllowed by remember {
        mutableStateOf(NotificationManagerCompat.from(context).areNotificationsEnabled())
    }

    val notificationsOnThisPhone by viewModel.prefs.notificationsEnabled.collectAsStateWithLifecycle(initialValue = true)
    val backgroundMonitoring by viewModel.prefs.backgroundMonitoringEnabled.collectAsStateWithLifecycle(initialValue = false)

    // Re-check after the user returns from the system notification settings.
    LifecycleEventEffect(Lifecycle.Event.ON_RESUME) {
        phoneNotificationsAllowed = NotificationManagerCompat.from(context).areNotificationsEnabled()
    }

    LaunchedEffect(Unit) {
        isLoading = true
        try {
            val loaded = viewModel.requireClient().getSettings()
            householdName = loaded.household_name
            digestEmail = loaded.digest_email
            dnsUpstream = loaded.dns_upstream
            dnsEnabled = loaded.dns_enabled
        } catch (t: Throwable) {
            viewModel.onApiError(t)
            statusMessage = "Could not load settings. ${viewModel.errorText(t)}"
        } finally {
            isLoading = false
        }
    }

    if (confirmSignOut) {
        AlertDialog(
            onDismissRequest = { confirmSignOut = false },
            title = { Text("Sign out of this phone?") },
            text = { Text("This phone will forget the appliance and stop receiving Home Radar alerts until you pair it again. Other phones are not affected.") },
            confirmButton = {
                TextButton(onClick = {
                    confirmSignOut = false
                    viewModel.forgetAppliance()
                }) { Text("Sign out") }
            },
            dismissButton = {
                TextButton(onClick = { confirmSignOut = false }) { Text("Cancel") }
            },
        )
    }

    val upstreamValid = dnsUpstream.isBlank() || isValidUpstreamList(dnsUpstream)

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
    ) {
        Text("Settings", style = MaterialTheme.typography.headlineSmall)
        Spacer(Modifier.height(16.dp))

        // Per-phone section: never changes anything on the appliance.
        Text("On this phone", style = MaterialTheme.typography.titleMedium)
        Spacer(Modifier.height(8.dp))
        SwitchRow(
            label = "Notifications on this phone",
            supporting = "Show an alert when Home Radar spots something new.",
            checked = notificationsOnThisPhone,
            onCheckedChange = { scope.launch { viewModel.prefs.setNotificationsEnabled(it) } },
        )
        SwitchRow(
            label = "Background monitoring",
            supporting = "Check for new alerts about every 15 minutes while the app is closed. Uses a little battery.",
            checked = backgroundMonitoring,
            onCheckedChange = { enabled ->
                scope.launch {
                    viewModel.prefs.setBackgroundMonitoringEnabled(enabled)
                    BackgroundMonitor.apply(context, enabled)
                }
            },
        )
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
            modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp),
        ) {
            Text("Android notification permission")
            if (phoneNotificationsAllowed) {
                Text("On")
            } else {
                TextButton(onClick = {
                    context.startActivity(
                        Intent(AndroidSettings.ACTION_APP_NOTIFICATION_SETTINGS)
                            .putExtra(AndroidSettings.EXTRA_APP_PACKAGE, context.packageName)
                            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
                    )
                }) { Text("Off. Turn on") }
            }
        }

        Spacer(Modifier.height(8.dp))
        HorizontalDivider()
        Spacer(Modifier.height(16.dp))
        Text("Appliance", style = MaterialTheme.typography.titleMedium)
        Spacer(Modifier.height(8.dp))

        if (isLoading) {
            CircularProgressIndicator(modifier = Modifier.semantics { contentDescription = "Loading settings" })
        } else {
            OutlinedTextField(
                value = householdName,
                onValueChange = { householdName = it },
                label = { Text("Household name") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )
            Spacer(Modifier.height(8.dp))
            OutlinedTextField(
                value = digestEmail,
                onValueChange = { digestEmail = it },
                label = { Text("Digest email") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )
            Spacer(Modifier.height(8.dp))
            OutlinedTextField(
                value = dnsUpstream,
                onValueChange = { dnsUpstream = it },
                label = { Text("DNS upstream") },
                supportingText = {
                    Text(if (upstreamValid) "Resolvers the appliance forwards to, separated by commas." else "Use IP addresses like 1.1.1.1, separated by commas.")
                },
                isError = !upstreamValid,
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                DNS_PRESETS.forEach { (name, value) ->
                    AssistChip(onClick = { dnsUpstream = value }, label = { Text(name) })
                }
            }
            // DNS filtering is switched on the appliance itself, so this is status only.
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
                modifier = Modifier.fillMaxWidth().padding(vertical = 12.dp),
            ) {
                Text("DNS filtering")
                Text(if (dnsEnabled) "On" else "Off (set on the appliance)")
            }

            Button(
                onClick = {
                    isSaving = true
                    statusMessage = null
                    scope.launch {
                        try {
                            viewModel.requireClient().patchSettings(
                                mapOf(
                                    "household_name" to householdName,
                                    "digest_email" to digestEmail,
                                    "dns_upstream" to dnsUpstream,
                                ),
                            )
                            statusMessage = "Saved"
                        } catch (t: Throwable) {
                            viewModel.onApiError(t)
                            statusMessage = "Could not save. ${viewModel.errorText(t)}"
                        } finally {
                            isSaving = false
                        }
                    }
                },
                enabled = !isSaving && upstreamValid,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text(if (isSaving) "Saving…" else "Save settings")
            }

            Spacer(Modifier.height(24.dp))
            HorizontalDivider()
            Spacer(Modifier.height(24.dp))

            Button(
                onClick = {
                    isScanning = true
                    statusMessage = null
                    scope.launch {
                        try {
                            val result = viewModel.requireClient().postScan()
                            val found = runCatching {
                                result.jsonObject["devices_found"]?.jsonPrimitive?.intOrNull
                            }.getOrNull()
                            statusMessage = when (found) {
                                null -> "Scan complete"
                                1 -> "Scan complete: found 1 device"
                                else -> "Scan complete: found $found devices"
                            }
                        } catch (t: Throwable) {
                            viewModel.onApiError(t)
                            statusMessage = "Could not scan. ${viewModel.errorText(t)}"
                        } finally {
                            isScanning = false
                        }
                    }
                },
                enabled = !isScanning,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text(if (isScanning) "Scanning…" else "Scan network now")
            }

            Spacer(Modifier.height(12.dp))
            OutlinedButton(
                onClick = { confirmSignOut = true },
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text("Sign out of this phone")
            }
        }

        statusMessage?.let {
            Spacer(Modifier.height(16.dp))
            Text(it)
        }
    }
}

@Composable
private fun SwitchRow(label: String, supporting: String, checked: Boolean, onCheckedChange: (Boolean) -> Unit) {
    Row(
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
        modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp),
    ) {
        Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
            Text(label)
            Text(supporting, style = MaterialTheme.typography.bodySmall)
        }
        Switch(checked = checked, onCheckedChange = onCheckedChange)
    }
}
