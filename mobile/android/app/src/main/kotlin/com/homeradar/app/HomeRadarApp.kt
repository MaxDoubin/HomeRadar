package com.homeradar.app

import android.app.Application
import android.util.Log
import com.homeradar.app.connect.PhonePrefs
import com.homeradar.app.notify.AlertNotifier
import com.homeradar.app.notify.BackgroundMonitor
import com.homeradar.core.model.DecodeLog
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

/**
 * Application subclass: creates the notification channels, routes lenient-decode drops to
 * Logcat, and (re)applies the opt-in background poll schedule from the saved per-phone pref.
 */
class HomeRadarApp : Application() {
    override fun onCreate() {
        super.onCreate()
        DecodeLog.sink = { Log.w("HomeRadarDecode", it) }
        AlertNotifier.ensureChannels(this)
        CoroutineScope(SupervisorJob() + Dispatchers.IO).launch {
            BackgroundMonitor.apply(this@HomeRadarApp, PhonePrefs(this@HomeRadarApp).backgroundMonitoringEnabledNow())
        }
    }
}
