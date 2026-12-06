package com.homeradar.app.connect

import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow

/** One resolved candidate appliance found via mDNS/NSD discovery. */
data class DiscoveredHost(
    val name: String,
    /** "host:port", ready to drop straight into the address field. */
    val address: String,
)

private const val SERVICE_TYPE = "_http._tcp."

/**
 * Discovers HomeRadar-looking `_http._tcp` services on the local network via
 * Android's [NsdManager]. Filters to service names that look like "homeradar".
 *
 * NsdManager only allows one `resolveService` in flight at a time (a second returns
 * FAILURE_ALREADY_ACTIVE), so found services are queued and resolved one after another.
 *
 * The flow stays open until the collecting coroutine is cancelled, at which point
 * discovery is stopped.
 */
fun discoverHomeRadarHosts(context: Context): Flow<DiscoveredHost> = callbackFlow {
    val nsdManager = context.applicationContext.getSystemService(Context.NSD_SERVICE) as NsdManager

    val lock = Any()
    val pending = ArrayDeque<NsdServiceInfo>()
    var resolving = false

    fun resolveNext() {
        val next = synchronized(lock) {
            if (resolving || pending.isEmpty()) return
            resolving = true
            pending.removeFirst()
        }
        fun finished() {
            synchronized(lock) { resolving = false }
            resolveNext()
        }
        // A fresh ResolveListener is required per resolve call.
        nsdManager.resolveService(
            next,
            object : NsdManager.ResolveListener {
                override fun onResolveFailed(serviceInfo: NsdServiceInfo, errorCode: Int) = finished()

                override fun onServiceResolved(serviceInfo: NsdServiceInfo) {
                    val host = serviceInfo.host?.hostAddress
                    if (host != null) {
                        // IPv6 literals need brackets before the port to form a valid URL.
                        val hostPart = if (host.contains(':')) "[$host]" else host
                        trySend(DiscoveredHost(name = serviceInfo.serviceName, address = "$hostPart:${serviceInfo.port}"))
                    }
                    finished()
                }
            },
        )
    }

    val discoveryListener = object : NsdManager.DiscoveryListener {
        override fun onDiscoveryStarted(serviceType: String) = Unit
        override fun onDiscoveryStopped(serviceType: String) = Unit
        override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) = Unit

        override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) {
            close()
        }

        override fun onServiceFound(serviceInfo: NsdServiceInfo) {
            if (!serviceInfo.serviceName.contains("homeradar", ignoreCase = true)) return
            synchronized(lock) { pending.addLast(serviceInfo) }
            resolveNext()
        }

        override fun onServiceLost(serviceInfo: NsdServiceInfo) = Unit
    }

    nsdManager.discoverServices(SERVICE_TYPE, NsdManager.PROTOCOL_DNS_SD, discoveryListener)

    awaitClose {
        try {
            nsdManager.stopServiceDiscovery(discoveryListener)
        } catch (_: IllegalArgumentException) {
            // Discovery was already stopped (or never fully started) -- fine to ignore.
        }
    }
}
