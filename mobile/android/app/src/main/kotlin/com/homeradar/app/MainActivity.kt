package com.homeradar.app

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Devices
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarDuration
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.SnackbarResult
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.MutableState
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.homeradar.app.alerts.AlertsScreen
import com.homeradar.app.connect.ConnectScreen
import com.homeradar.app.devices.DevicesScreen
import com.homeradar.app.notify.AlertNotifier
import com.homeradar.app.overview.OverviewScreen
import com.homeradar.app.settings.SettingsScreen

class MainActivity : ComponentActivity() {
    /** Set when a notification asks to open a tab; consumed by the tab UI. */
    private val requestedTab = mutableStateOf<String?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        requestedTab.value = intent?.getStringExtra(AlertNotifier.EXTRA_OPEN_TAB)
        setContent {
            MaterialTheme {
                Surface {
                    HomeRadarRoot(requestedTab = requestedTab)
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        requestedTab.value = intent.getStringExtra(AlertNotifier.EXTRA_OPEN_TAB)
    }
}

/** Bottom-nav destinations, in the same order used across the whole HomeRadar mobile effort. */
private enum class Tab(val label: String, val icon: ImageVector) {
    OVERVIEW("Overview", Icons.Filled.Home),
    DEVICES("Devices", Icons.Filled.Devices),
    ALERTS("Alerts", Icons.Filled.Notifications),
    SETTINGS("Settings", Icons.Filled.Settings),
}

/**
 * Root of the UI: shows [ConnectScreen] whenever no saved address+token
 * exists yet, otherwise the four-tab bottom-nav UI. A plain `when` over
 * [ConnectionState] and a `when` over [Tab] -- deliberately no
 * Navigation-Compose, this app doesn't need it.
 */
@Composable
private fun HomeRadarRoot(requestedTab: MutableState<String?>, viewModel: DashboardViewModel = viewModel()) {
    val connectionState by viewModel.connectionState.collectAsStateWithLifecycle()
    val pairingNotice by viewModel.pairingNotice.collectAsStateWithLifecycle()

    when (connectionState) {
        is ConnectionState.Loading -> {
            // Reading the saved address is effectively instant (local DataStore); nothing to show.
        }
        is ConnectionState.NotConnected -> ConnectScreen(
            notice = pairingNotice,
            onConnected = { viewModel.refresh() },
        )
        is ConnectionState.Connected -> ConnectedTabs(viewModel, requestedTab)
    }
}

@Composable
private fun ConnectedTabs(viewModel: DashboardViewModel, requestedTab: MutableState<String?>) {
    var selectedTab by rememberSaveable { mutableStateOf(Tab.OVERVIEW) }
    val snackbarHost = remember { SnackbarHostState() }
    RequestNotificationPermission()

    // A tapped notification opens the Alerts tab.
    LaunchedEffect(requestedTab.value) {
        if (requestedTab.value == AlertNotifier.TAB_ALERTS) selectedTab = Tab.ALERTS
        requestedTab.value = null
    }

    // One-shot messages (errors, "Blocked X" with Undo).
    LaunchedEffect(Unit) {
        viewModel.events.collect { message ->
            val result = snackbarHost.showSnackbar(
                message = message.text,
                actionLabel = if (message.undoDeviceId != null) "Undo" else null,
                duration = SnackbarDuration.Long,
            )
            if (result == SnackbarResult.ActionPerformed && message.undoDeviceId != null && message.undoState != null) {
                viewModel.setDeviceAuthorization(message.undoDeviceId, message.undoState)
            }
        }
    }

    Scaffold(
        snackbarHost = { SnackbarHost(snackbarHost) },
        bottomBar = {
            NavigationBar {
                Tab.entries.forEach { tab ->
                    NavigationBarItem(
                        selected = selectedTab == tab,
                        onClick = { selectedTab = tab },
                        icon = { Icon(tab.icon, contentDescription = tab.label) },
                        label = { Text(tab.label) },
                    )
                }
            }
        },
    ) { innerPadding ->
        Box(modifier = Modifier.padding(innerPadding)) {
            when (selectedTab) {
                Tab.OVERVIEW -> OverviewScreen(viewModel)
                Tab.DEVICES -> DevicesScreen(viewModel)
                Tab.ALERTS -> AlertsScreen(viewModel)
                Tab.SETTINGS -> SettingsScreen(viewModel)
            }
        }
    }
}

/**
 * Android 13+ needs a runtime grant before alert notifications can appear.
 * Asked once the phone is paired, when the request makes sense; if the user
 * declines, alerts still show in the app and Settings explains how to turn
 * notifications on later.
 */
@Composable
private fun RequestNotificationPermission() {
    if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) return
    val context = LocalContext.current
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { }
    LaunchedEffect(Unit) {
        val granted = ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) ==
            PackageManager.PERMISSION_GRANTED
        if (!granted) launcher.launch(Manifest.permission.POST_NOTIFICATIONS)
    }
}
