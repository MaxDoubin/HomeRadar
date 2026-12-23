package com.homeradar.app.connect

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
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
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.homeradar.core.net.ErrorContext
import com.homeradar.core.net.HomeRadarClient
import com.homeradar.core.net.TokenProvider
import com.homeradar.core.net.friendlyErrorMessage
import com.homeradar.core.net.hostOfAddress
import com.homeradar.core.net.needsCleartextConfirmation
import com.homeradar.core.net.normalizeApplianceAddress
import kotlinx.coroutines.flow.firstOrNull
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

private enum class ConnectStep { ADDRESS, PAIR }

private const val CODE_LENGTH = 6

/** Pairing itself needs no auth header -- this is only used for the one-off claim call. */
private object NoTokenProvider : TokenProvider {
    override fun currentToken(): String? = null
}

/**
 * Two-step "connect to an appliance" flow, shown whenever no saved address+token exists:
 *  1. enter or discover the appliance address (non-private hosts need an explicit OK)
 *  2. enter the 6-digit pairing code shown on the appliance and claim it
 *
 * The address is only saved after the claim succeeds, so a typo never sticks. [onConnected]
 * is called once both address and token are saved.
 */
@Composable
fun ConnectScreen(notice: String? = null, onConnected: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val connectionStore = remember { ConnectionStore(context) }
    val phonePrefs = remember { PhonePrefs(context) }

    var step by remember { mutableStateOf(ConnectStep.ADDRESS) }
    var address by remember { mutableStateOf("") }
    var code by remember { mutableStateOf("") }
    var isScanning by remember { mutableStateOf(false) }
    var isSubmitting by remember { mutableStateOf(false) }
    var errorMessage by remember { mutableStateOf<String?>(null) }
    var discovered by remember { mutableStateOf(listOf<DiscoveredHost>()) }
    var confirmPublicHost by remember { mutableStateOf(false) }

    // Re-pairing after an unpair keeps the old address, so the user only needs a new code.
    LaunchedEffect(Unit) {
        if (address.isBlank()) address = connectionStore.addressFlow.firstOrNull().orEmpty()
    }

    if (confirmPublicHost) {
        val host = hostOfAddress(address)
        AlertDialog(
            onDismissRequest = { confirmPublicHost = false },
            title = { Text("This isn't a home-network address") },
            text = {
                Text(
                    "$host doesn't look like a device on your home network. Home Radar talks over plain HTTP, " +
                        "so anyone between you and that address could read your pairing token and take control. " +
                        "Only continue if you trust the path, for example a private VPN.",
                )
            },
            confirmButton = {
                TextButton(onClick = {
                    confirmPublicHost = false
                    step = ConnectStep.PAIR
                }) { Text("Continue anyway") }
            },
            dismissButton = { TextButton(onClick = { confirmPublicHost = false }) { Text("Cancel") } },
        )
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(24.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center,
    ) {
        Text("Connect to HomeRadar", style = MaterialTheme.typography.headlineSmall)
        notice?.let {
            Spacer(Modifier.height(12.dp))
            Text(it, color = MaterialTheme.colorScheme.error)
        }
        Spacer(Modifier.height(24.dp))

        when (step) {
            ConnectStep.ADDRESS -> AddressStep(
                address = address,
                onAddressChange = { address = it; errorMessage = null },
                isScanning = isScanning,
                discovered = discovered,
                onScan = {
                    scope.launch {
                        isScanning = true
                        errorMessage = null
                        discovered = emptyList()
                        withTimeoutOrNull(5_000) {
                            discoverHomeRadarHosts(context).collect { host ->
                                if (discovered.none { it.address == host.address }) discovered = discovered + host
                            }
                        }
                        isScanning = false
                    }
                },
                onPickDiscovered = { address = it },
                onNext = {
                    when {
                        address.isBlank() -> errorMessage = "Enter an address first"
                        needsCleartextConfirmation(address) -> confirmPublicHost = true
                        else -> step = ConnectStep.PAIR
                    }
                },
            )

            ConnectStep.PAIR -> PairStep(
                address = address.trim(),
                code = code,
                onCodeChange = { value ->
                    code = value.filter { it.isDigit() }.take(CODE_LENGTH)
                    errorMessage = null
                },
                isSubmitting = isSubmitting,
                onBack = { step = ConnectStep.ADDRESS },
                onPair = {
                    scope.launch {
                        isSubmitting = true
                        errorMessage = null
                        try {
                            val baseUrl = normalizeApplianceAddress(address)
                            val result = HomeRadarClient(baseUrl, NoTokenProvider).claimPairingCode(code)
                            // A fresh pairing seeds alert notifications from the current state.
                            phonePrefs.reset(baseUrl)
                            connectionStore.saveToken(result.token)
                            // Only now is the address worth remembering.
                            connectionStore.saveAddress(address.trim())
                            onConnected()
                        } catch (t: Throwable) {
                            errorMessage = friendlyErrorMessage(t, ErrorContext.PAIRING)
                        } finally {
                            isSubmitting = false
                        }
                    }
                },
            )
        }

        errorMessage?.let {
            Spacer(Modifier.height(16.dp))
            Text(it, color = MaterialTheme.colorScheme.error)
        }
    }
}

@Composable
private fun AddressStep(
    address: String,
    onAddressChange: (String) -> Unit,
    isScanning: Boolean,
    discovered: List<DiscoveredHost>,
    onScan: () -> Unit,
    onPickDiscovered: (String) -> Unit,
    onNext: () -> Unit,
) {
    OutlinedTextField(
        value = address,
        onValueChange = onAddressChange,
        label = { Text("Appliance address") },
        placeholder = { Text("e.g. 192.168.1.20:8000") },
        singleLine = true,
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
        modifier = Modifier.fillMaxWidth(),
    )
    Spacer(Modifier.height(12.dp))
    OutlinedButton(
        onClick = onScan,
        enabled = !isScanning,
        modifier = Modifier.fillMaxWidth(),
    ) {
        Icon(Icons.Filled.Search, contentDescription = null)
        Spacer(Modifier.width(8.dp))
        Text(if (isScanning) "Scanning..." else "Scan network for HomeRadar")
    }

    if (discovered.size > 1) {
        Spacer(Modifier.height(12.dp))
        Text(
            "More than one device calls itself HomeRadar. Pick the address your HomeRadar screen shows.",
            color = MaterialTheme.colorScheme.error,
        )
    }

    // A plain column (not a LazyColumn): the screen scrolls, and the list is only ever a few rows.
    discovered.forEach { host ->
        OutlinedButton(
            onClick = { onPickDiscovered(host.address) },
            modifier = Modifier
                .fillMaxWidth()
                .padding(top = 8.dp),
        ) {
            Text("${host.name} (${host.address})")
        }
    }

    Spacer(Modifier.height(20.dp))
    Button(onClick = onNext, modifier = Modifier.fillMaxWidth()) {
        Text("Next")
    }
}

@Composable
private fun PairStep(
    address: String,
    code: String,
    onCodeChange: (String) -> Unit,
    isSubmitting: Boolean,
    onBack: () -> Unit,
    onPair: () -> Unit,
) {
    // Any device on the Wi-Fi can call itself HomeRadar, and it would receive the code.
    Text("Does your HomeRadar screen show this address next to the code?")
    Text(address, style = MaterialTheme.typography.titleMedium)
    Text("If not, go back and type the address from the screen.")
    Spacer(Modifier.height(12.dp))
    Text("Enter the 6-digit pairing code. You can make one in Settings on your HomeRadar dashboard.")
    Spacer(Modifier.height(12.dp))
    OutlinedTextField(
        value = code,
        onValueChange = onCodeChange,
        label = { Text("Pairing code") },
        singleLine = true,
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword),
        modifier = Modifier.fillMaxWidth(),
    )
    Spacer(Modifier.height(20.dp))
    Button(
        onClick = onPair,
        enabled = !isSubmitting && code.length == CODE_LENGTH,
        modifier = Modifier.fillMaxWidth(),
    ) {
        Text(if (isSubmitting) "Pairing..." else "Pair")
    }
    TextButton(onClick = onBack) {
        Text("Back")
    }
}
