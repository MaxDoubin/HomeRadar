package com.homeradar.app.alerts

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ElevatedCard
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.homeradar.app.DashboardViewModel
import com.homeradar.core.insights.Severity
import com.homeradar.core.insights.deviceName
import com.homeradar.core.insights.explainAlert
import com.homeradar.core.insights.relativeTimeLabel
import com.homeradar.core.insights.sortAlerts
import com.homeradar.core.model.Alert
import com.homeradar.core.model.Device
import kotlinx.coroutines.delay

private fun severityColor(severity: Severity): Color = when (severity) {
    Severity.CRITICAL -> Color(0xFFD93F3D)
    Severity.WARNING -> Color(0xFFC77700)
    Severity.INFO -> Color(0xFF2F7FD1)
}

/**
 * Alert list: severity chip and left colour bar, sorted severity then newest, with a plain-English
 * explanation and recommended action (server text preferred, local copy otherwise) and
 * Resolve / Block / Trust actions.
 */
@Composable
fun AlertsScreen(viewModel: DashboardViewModel) {
    val ui by viewModel.uiState.collectAsStateWithLifecycle()
    val sorted = remember(ui.alerts) { sortAlerts(ui.alerts) }
    val devicesById = remember(ui.devices) { ui.devices.associateBy { it.id } }
    var confirmBlock by remember { mutableStateOf<Pair<Alert, Device?>?>(null) }
    val now by produceState(System.currentTimeMillis()) {
        while (true) {
            delay(30_000)
            value = System.currentTimeMillis()
        }
    }

    confirmBlock?.let { (alert, device) ->
        val name = device?.let { deviceName(it) } ?: "this device"
        AlertDialog(
            onDismissRequest = { confirmBlock = null },
            title = { Text("Block $name?") },
            text = { Text("Websites and most apps will stop working on it while it uses Home Radar. It stays on your Wi-Fi. You can undo this right after, or later from the Devices tab.") },
            confirmButton = {
                TextButton(onClick = {
                    alert.device_id?.let { viewModel.setDeviceAuthorization(it, 2, undoable = true) }
                    confirmBlock = null
                }) { Text("Block") }
            },
            dismissButton = { TextButton(onClick = { confirmBlock = null }) { Text("Cancel") } },
        )
    }

    Column(modifier = Modifier.fillMaxSize().padding(16.dp)) {
        Text("Alerts", style = MaterialTheme.typography.headlineSmall)
        Spacer(Modifier.height(8.dp))

        val unresolvedShown = sorted.count { it.is_resolved == 0 }
        if (ui.openAlertCount > unresolvedShown && unresolvedShown > 0) {
            Text(
                "Showing $unresolvedShown of ${ui.openAlertCount}",
                style = MaterialTheme.typography.labelMedium,
            )
            Spacer(Modifier.height(8.dp))
        }

        if (sorted.isEmpty()) {
            Text("No alerts. Nothing needs you right now.")
        } else {
            LazyColumn(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                items(sorted, key = { it.id }) { alert ->
                    val device = alert.device_id?.let { devicesById[it] }
                    AlertCard(
                        alert = alert,
                        device = device,
                        now = now,
                        isResolving = alert.id in ui.resolvingAlertIds,
                        isUpdatingDevice = alert.device_id in ui.updatingDeviceIds,
                        onResolve = { viewModel.setAlertResolved(alert.id) },
                        onBlock = { confirmBlock = alert to device },
                        onTrust = { alert.device_id?.let { viewModel.setDeviceAuthorization(it, 1) } },
                    )
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun AlertCard(
    alert: Alert,
    device: Device?,
    now: Long,
    isResolving: Boolean,
    isUpdatingDevice: Boolean,
    onResolve: () -> Unit,
    onBlock: () -> Unit,
    onTrust: () -> Unit,
) {
    val severity = Severity.parse(alert.severity)
    val color = severityColor(severity)
    val explanation = explainAlert(alert)
    val resolved = alert.is_resolved != 0
    val whenText = relativeTimeLabel(alert.created_at, now)
    val deviceText = device?.let { deviceName(it) }

    ElevatedCard(
        modifier = Modifier
            .fillMaxWidth()
            .semantics { contentDescription = "${severity.label} alert: ${alert.title}" },
    ) {
        Row(modifier = Modifier.height(IntrinsicSize.Min)) {
            Box(modifier = Modifier.width(6.dp).fillMaxHeight().background(color))
            Column(modifier = Modifier.padding(12.dp).fillMaxWidth()) {
                Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                    Surface(shape = RoundedCornerShape(50), color = color.copy(alpha = 0.15f)) {
                        Text(
                            severity.label,
                            color = color,
                            style = MaterialTheme.typography.labelMedium,
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 2.dp),
                        )
                    }
                    Spacer(Modifier.width(8.dp))
                    Text(
                        listOfNotNull(deviceText, whenText).joinToString(" · "),
                        style = MaterialTheme.typography.labelMedium,
                    )
                }
                Spacer(Modifier.height(6.dp))
                Text(alert.title.ifBlank { "Alert" }, style = MaterialTheme.typography.titleMedium)
                Spacer(Modifier.height(4.dp))
                Text(explanation.meaning, style = MaterialTheme.typography.bodyMedium)
                Spacer(Modifier.height(4.dp))
                Text(
                    "What to do: ${explanation.action}",
                    style = MaterialTheme.typography.bodyMedium,
                )
                if (explanation.simulated) {
                    Text("Simulated demo alert", style = MaterialTheme.typography.labelSmall)
                }
                Spacer(Modifier.height(8.dp))

                if (resolved) {
                    Text("Resolved", style = MaterialTheme.typography.labelLarge)
                } else if (isResolving || isUpdatingDevice) {
                    CircularProgressIndicator(modifier = Modifier.height(24.dp))
                } else {
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(onClick = onResolve) { Text("Resolve") }
                        if (explanation.canBlock && device?.is_authorized != 2) {
                            OutlinedButton(onClick = onBlock) { Text("Block") }
                        }
                        if (explanation.canTrust && device?.is_authorized != 1) {
                            OutlinedButton(onClick = onTrust) { Text("Trust") }
                        }
                    }
                }
            }
        }
    }
}
