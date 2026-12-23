package com.homeradar.app.devices

import androidx.compose.foundation.clickable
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
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ExpandLess
import androidx.compose.material.icons.filled.ExpandMore
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ElevatedCard
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.homeradar.app.DashboardViewModel
import com.homeradar.core.insights.deviceMaker
import com.homeradar.core.insights.deviceName
import com.homeradar.core.insights.deviceTypeLabel
import com.homeradar.core.insights.relativeTimeLabel
import com.homeradar.core.model.Device
import com.homeradar.core.model.DevicePolicy
import com.homeradar.core.model.describeFactor
import kotlinx.coroutines.delay

private fun statusLabel(state: Int) = when (state) {
    1 -> "Trusted"
    2 -> "Blocked"
    else -> "Not reviewed"
}

/**
 * Device list with an expandable detail per device: trust score and factors, last seen,
 * Trust / Block (confirm + Undo) / Reset, and Pause internet when the appliance supports
 * device policies. Rename is not offered: the appliance has no rename route yet.
 */
@Composable
fun DevicesScreen(viewModel: DashboardViewModel) {
    val ui by viewModel.uiState.collectAsStateWithLifecycle()
    var confirmBlock by remember { mutableStateOf<Device?>(null) }
    val now by produceState(System.currentTimeMillis()) {
        while (true) {
            delay(30_000)
            value = System.currentTimeMillis()
        }
    }

    confirmBlock?.let { device ->
        AlertDialog(
            onDismissRequest = { confirmBlock = null },
            title = { Text("Block ${deviceName(device)}?") },
            text = { Text("Websites and most apps will stop working on it while it uses Home Radar. It stays on your Wi-Fi. You can undo this right after.") },
            confirmButton = {
                TextButton(onClick = {
                    viewModel.setDeviceAuthorization(device.id, 2, undoable = true)
                    confirmBlock = null
                }) { Text("Block") }
            },
            dismissButton = { TextButton(onClick = { confirmBlock = null }) { Text("Cancel") } },
        )
    }

    Column(modifier = Modifier.fillMaxSize().padding(16.dp)) {
        Text("Devices", style = MaterialTheme.typography.headlineSmall)
        Spacer(Modifier.height(8.dp))

        if (ui.devices.isEmpty()) {
            Text(if (ui.lastUpdatedMillis == null) "Loading devices…" else "No devices seen yet.")
        } else {
            LazyColumn(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                items(ui.devices, key = { it.id }) { device ->
                    DeviceCard(
                        device = device,
                        now = now,
                        isUpdating = device.id in ui.updatingDeviceIds,
                        policy = ui.policies[device.id],
                        policySupported = ui.policySupported,
                        onExpand = { viewModel.loadPolicy(device.id) },
                        onSetAuthorization = { state -> viewModel.setDeviceAuthorization(device.id, state) },
                        onBlock = { confirmBlock = device },
                        onPause = { paused -> viewModel.setInternetPaused(device.id, paused) },
                    )
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun DeviceCard(
    device: Device,
    now: Long,
    isUpdating: Boolean,
    policy: DevicePolicy?,
    policySupported: Boolean,
    onExpand: () -> Unit,
    onSetAuthorization: (Int) -> Unit,
    onBlock: () -> Unit,
    onPause: (Boolean) -> Unit,
) {
    var expanded by remember { mutableStateOf(false) }
    LaunchedEffect(expanded) { if (expanded) onExpand() }
    val score = device.trust?.score ?: device.trust_score
    val lastSeen = relativeTimeLabel(device.last_seen, now)

    ElevatedCard(modifier = Modifier.fillMaxWidth().clickable { expanded = !expanded }) {
        Column(modifier = Modifier.padding(12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(deviceName(device), style = MaterialTheme.typography.titleMedium)
                    Text(
                        listOfNotNull(
                            deviceTypeLabel(device.device_type).takeIf { device.device_type != "unknown" },
                            device.ip?.takeIf { it.isNotBlank() },
                            lastSeen?.let { "seen $it" },
                        ).joinToString(" · ").ifEmpty { "No details yet" },
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
                Column(horizontalAlignment = Alignment.End) {
                    Text(statusLabel(device.is_authorized), style = MaterialTheme.typography.labelLarge)
                    Text("Trust $score/100", style = MaterialTheme.typography.labelSmall)
                }
                Spacer(Modifier.width(4.dp))
                Icon(
                    if (expanded) Icons.Filled.ExpandLess else Icons.Filled.ExpandMore,
                    contentDescription = if (expanded) "Hide details" else "Show details",
                )
            }

            if (expanded) {
                Spacer(Modifier.height(8.dp))
                Text(
                    listOfNotNull(
                        deviceMaker(device)?.let { "Maker: $it" },
                        device.model?.takeIf { it.isNotBlank() }?.let { "Model: $it" },
                        device.mac.takeIf { it.isNotBlank() }?.let { "MAC: $it" },
                        device.hostname?.takeIf { it.isNotBlank() }?.let { "Hostname: $it" },
                    ).joinToString("\n").ifEmpty { "No hardware details yet." },
                    style = MaterialTheme.typography.bodySmall,
                )
                Spacer(Modifier.height(8.dp))
                Text("Why this trust score", style = MaterialTheme.typography.labelLarge)
                val factors = device.trust?.factors.orEmpty().mapNotNull { describeFactor(it) }
                if (factors.isEmpty()) {
                    Text(
                        "Score $score out of 100. This appliance doesn't send a breakdown.",
                        style = MaterialTheme.typography.bodySmall,
                    )
                } else {
                    factors.forEach { factor ->
                        val impact = factor.impact?.let { if (it > 0) " (+$it)" else " ($it)" }.orEmpty()
                        Text("• ${factor.label}$impact", style = MaterialTheme.typography.bodySmall)
                    }
                }
                Spacer(Modifier.height(12.dp))

                if (isUpdating) {
                    CircularProgressIndicator(modifier = Modifier.height(24.dp))
                } else {
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        if (device.is_authorized != 1) {
                            Button(onClick = { onSetAuthorization(1) }) { Text("Trust") }
                        }
                        if (device.is_authorized != 2) {
                            OutlinedButton(onClick = onBlock) { Text("Block") }
                        }
                        if (device.is_authorized != 0) {
                            OutlinedButton(onClick = { onSetAuthorization(0) }) { Text("Mark not reviewed") }
                        }
                        if (policySupported && policy != null) {
                            val paused = !policy.internet_enabled
                            OutlinedButton(onClick = { onPause(!paused) }) {
                                Text(if (paused) "Resume internet" else "Pause internet")
                            }
                        }
                    }
                }
            }
        }
    }
}
