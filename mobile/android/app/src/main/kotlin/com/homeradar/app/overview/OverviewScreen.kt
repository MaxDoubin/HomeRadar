package com.homeradar.app.overview

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Error
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ElevatedCard
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.homeradar.app.DashboardUiState
import com.homeradar.app.DashboardViewModel
import com.homeradar.app.LoadPhase
import com.homeradar.core.insights.Tone
import com.homeradar.core.insights.gradeVerdict
import com.homeradar.core.insights.lastUpdatedLabel
import com.homeradar.core.insights.letterGrade
import com.homeradar.core.insights.localGradeReasons
import com.homeradar.core.insights.overviewHeadline
import com.homeradar.core.model.Health
import com.homeradar.core.model.ProtectionLevel
import com.homeradar.core.model.ProtectionStatus
import kotlinx.coroutines.delay

private val Green = Color(0xFF39E6A2)
private val Amber = Color(0xFFF5B84B)
private val Red = Color(0xFFFF6B69)

/** Summary tab: household grade, headline, counters, appliance health. Scrollable on small phones. */
@Composable
fun OverviewScreen(viewModel: DashboardViewModel) {
    val ui by viewModel.uiState.collectAsStateWithLifecycle()
    val now by produceState(System.currentTimeMillis()) {
        while (true) {
            delay(1_000)
            value = System.currentTimeMillis()
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
    ) {
        Text("Overview", style = MaterialTheme.typography.headlineSmall)
        Spacer(Modifier.height(8.dp))

        when (ui.phase) {
            LoadPhase.CONNECTING -> ConnectingCard()
            LoadPhase.UNREACHABLE -> UnreachableCard(ui, onRetry = viewModel::retry)
            LoadPhase.READY -> ReadyContent(ui, now)
        }
    }
}

@Composable
private fun ConnectingCard() {
    ElevatedCard(modifier = Modifier.fillMaxWidth()) {
        Row(modifier = Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
            CircularProgressIndicator(modifier = Modifier.size(28.dp), strokeWidth = 3.dp)
            Spacer(Modifier.width(16.dp))
            Column {
                Text("Connecting…", style = MaterialTheme.typography.titleMedium)
                Text("Reaching your Home Radar appliance.", style = MaterialTheme.typography.bodyMedium)
            }
        }
    }
}

@Composable
private fun UnreachableCard(ui: DashboardUiState, onRetry: () -> Unit) {
    ElevatedCard(modifier = Modifier.fillMaxWidth()) {
        Column(modifier = Modifier.padding(16.dp)) {
            Text("Can't reach your appliance", style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.error)
            Spacer(Modifier.height(4.dp))
            Text(ui.unreachableReason ?: "Check that this phone is on the same Wi-Fi.")
            ui.applianceAddress?.let {
                Spacer(Modifier.height(4.dp))
                Text("Saved address: $it", style = MaterialTheme.typography.bodySmall)
            }
            Spacer(Modifier.height(12.dp))
            Button(onClick = onRetry) { Text("Retry") }
        }
    }
}

@Composable
private fun ReadyContent(ui: DashboardUiState, now: Long) {
    // Plain status text, not a chip: it isn't interactive, so it shouldn't look tappable.
    val liveText = if (ui.socketConnected) "Live" else "Reconnecting…"
    Row(
        verticalAlignment = Alignment.CenterVertically,
        modifier = Modifier.semantics { contentDescription = "Connection status: $liveText" },
    ) {
        Icon(
            if (ui.socketConnected) Icons.Filled.CheckCircle else Icons.Filled.Warning,
            contentDescription = null,
            tint = if (ui.socketConnected) Green else Amber,
            modifier = Modifier.size(14.dp),
        )
        Spacer(Modifier.width(6.dp))
        Text(liveText, style = MaterialTheme.typography.labelMedium)
        lastUpdatedLabel(ui.lastUpdatedMillis, now)?.let {
            Spacer(Modifier.width(12.dp))
            Text(it, style = MaterialTheme.typography.labelMedium)
        }
    }
    Spacer(Modifier.height(12.dp))

    val grade = ui.serverGrade?.letter ?: letterGrade(ui.securityScore)
    val headline = overviewHeadline(ui.alerts, ui.devices, ui.securityScore, ui.openAlertCount)
    val reasons = ui.serverGrade?.reasons?.takeIf { it.isNotEmpty() } ?: localGradeReasons(ui.alerts, ui.devices)

    ElevatedCard(modifier = Modifier.fillMaxWidth()) {
        Column(modifier = Modifier.padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                if (ui.securityScore != null) {
                    ScoreRing(score = ui.securityScore, grade = grade)
                    Spacer(Modifier.width(16.dp))
                }
                Column {
                    if (grade != null) {
                        Text(gradeVerdict(grade), style = MaterialTheme.typography.titleMedium)
                    }
                    Text(
                        headline.text,
                        style = MaterialTheme.typography.bodyMedium,
                        color = when (headline.tone) {
                            Tone.GOOD -> MaterialTheme.colorScheme.onSurface
                            Tone.WARN -> Amber
                            Tone.DANGER -> Red
                        },
                    )
                }
            }
            if (reasons.isNotEmpty()) {
                Spacer(Modifier.height(8.dp))
                reasons.forEach { Text("• $it", style = MaterialTheme.typography.bodySmall) }
            }
        }
    }
    Spacer(Modifier.height(16.dp))

    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(16.dp)) {
        StatCard("Devices", ui.deviceCount.toString(), Modifier.weight(1f))
        StatCard("Open alerts", ui.openAlertCount.toString(), Modifier.weight(1f))
    }
    if (ui.threatsBlocked != null || ui.trackersBlocked != null) {
        Spacer(Modifier.height(16.dp))
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            ui.threatsBlocked?.let { StatCard("Threats blocked", it.toString(), Modifier.weight(1f)) }
            ui.trackersBlocked?.let { StatCard("Trackers blocked", it.toString(), Modifier.weight(1f)) }
        }
    }
    ui.protection?.let {
        Spacer(Modifier.height(16.dp))
        ProtectionCard(it)
    }
    ui.health?.let {
        Spacer(Modifier.height(16.dp))
        HealthCard(it)
    }
}

private data class ScoreStyle(val color: Color, val label: String, val icon: ImageVector)

private fun styleFor(score: Int): ScoreStyle = when {
    score >= 85 -> ScoreStyle(Green, "Looking strong", Icons.Filled.CheckCircle)
    score >= 65 -> ScoreStyle(Amber, "Needs attention", Icons.Filled.Warning)
    else -> ScoreStyle(Red, "Action recommended", Icons.Filled.Error)
}

/** Score ring with a colour AND a text/icon cue, announced as one element to screen readers. */
@Composable
fun ScoreRing(score: Int, grade: String?) {
    val animatedProgress by animateFloatAsState(targetValue = score.coerceIn(0, 100) / 100f, label = "score_ring")
    val style = remember(score) { styleFor(score) }
    val description = "Household security score $score out of 100" +
        (grade?.let { ", grade $it" } ?: "") + ". ${style.label}."

    Row(
        modifier = Modifier.semantics(mergeDescendants = true) { contentDescription = description },
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(modifier = Modifier.size(80.dp), contentAlignment = Alignment.Center) {
            CircularProgressIndicator(
                progress = { 1f },
                modifier = Modifier.fillMaxSize(),
                color = MaterialTheme.colorScheme.surfaceVariant,
                strokeWidth = 6.dp,
            )
            CircularProgressIndicator(
                progress = { animatedProgress },
                modifier = Modifier.fillMaxSize(),
                color = style.color,
                strokeWidth = 6.dp,
            )
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Text(grade ?: score.toString(), style = MaterialTheme.typography.headlineSmall, color = style.color)
                Text(score.toString(), style = MaterialTheme.typography.labelSmall)
            }
        }
        Spacer(Modifier.width(12.dp))
        Column {
            Icon(style.icon, contentDescription = null, tint = style.color)
            Text(style.label, style = MaterialTheme.typography.labelMedium, color = style.color)
        }
    }
}

@Composable
private fun StatCard(label: String, value: String, modifier: Modifier = Modifier) {
    ElevatedCard(modifier = modifier) {
        Column(modifier = Modifier.padding(16.dp)) {
            Text(label, style = MaterialTheme.typography.bodyMedium)
            Text(value, style = MaterialTheme.typography.headlineMedium)
        }
    }
}

@Composable
private fun HealthCard(health: Health) {
    ElevatedCard(modifier = Modifier.fillMaxWidth()) {
        Column(modifier = Modifier.padding(16.dp)) {
            Text("Appliance health", style = MaterialTheme.typography.titleMedium)
            Spacer(Modifier.height(4.dp))
            val statusText = if (health.healthy) "Healthy" else "Needs attention"
            Text(statusText, color = if (health.healthy) Green else Amber, style = MaterialTheme.typography.titleSmall)
            Spacer(Modifier.height(4.dp))
            Text("Disk: ${health.disk.free_percent.toInt()}% free", style = MaterialTheme.typography.bodyMedium)
            val dns = when {
                !health.dns.enabled -> "off"
                health.dns.listening == false -> "enabled but not running"
                else -> "on"
            }
            Text("DNS filtering: $dns", style = MaterialTheme.typography.bodyMedium)
            Text("Backups: ${health.backup_count}", style = MaterialTheme.typography.bodyMedium)
            health.warnings.forEach {
                Text("⚠ $it", style = MaterialTheme.typography.bodySmall, color = Amber)
            }
        }
    }
}

/** "Am I protected?" card: the appliance's headline with a colour AND a word, so colour is never the only cue. */
@Composable
private fun ProtectionCard(protection: ProtectionStatus) {
    val (label, color) = when (protection.levelKind) {
        ProtectionLevel.PROTECTED -> "Protected" to Green
        ProtectionLevel.PARTIAL -> "Partly protected" to Amber
        ProtectionLevel.UNPROTECTED -> "Not protected" to Red
        ProtectionLevel.OFF -> "Off" to MaterialTheme.colorScheme.onSurfaceVariant
        ProtectionLevel.UNKNOWN -> "Unknown" to MaterialTheme.colorScheme.onSurfaceVariant
    }
    ElevatedCard(modifier = Modifier.fillMaxWidth()) {
        Column(
            modifier = Modifier
                .padding(16.dp)
                .semantics(mergeDescendants = true) {},
        ) {
            Text("Protection", style = MaterialTheme.typography.titleMedium)
            Spacer(Modifier.height(4.dp))
            Text(label, color = color, style = MaterialTheme.typography.titleSmall)
            Spacer(Modifier.height(4.dp))
            Text(protection.displayHeadline, style = MaterialTheme.typography.bodyMedium)
            protection.coverageLine?.let {
                Text(it, style = MaterialTheme.typography.bodySmall)
            }
        }
    }
}
