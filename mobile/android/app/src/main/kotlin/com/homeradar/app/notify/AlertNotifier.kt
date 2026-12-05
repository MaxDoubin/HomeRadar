package com.homeradar.app.notify

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import com.homeradar.app.MainActivity
import com.homeradar.app.R
import com.homeradar.core.insights.Severity
import com.homeradar.core.insights.explainAlert
import com.homeradar.core.model.Alert

/**
 * Turns the alerts the catch-up logic says are new into real notifications, honouring the
 * per-phone preference. Used both by the live websocket path and the background worker.
 */
object AlertNotifier {

    const val GROUP_KEY: String = "homeradar_alerts_group"
    const val EXTRA_OPEN_TAB: String = "com.homeradar.app.OPEN_TAB"
    const val TAB_ALERTS: String = "alerts"
    private const val SUMMARY_ID = 0x7fff_0001

    /** Safe to call repeatedly: creating an existing channel is a no-op. */
    fun ensureChannels(context: Context) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val manager = context.getSystemService(NotificationManager::class.java) ?: return
        ALL_CHANNELS.forEach { spec ->
            manager.createNotificationChannel(
                NotificationChannel(spec.id, spec.name, spec.importance.androidValue).apply {
                    description = "New ${spec.name.lowercase()} detected on your home network"
                },
            )
        }
        // The single pre-severity channel is gone; remove it so settings don't show a dead entry.
        manager.deleteNotificationChannel("homeradar_alerts")
    }

    fun hasPermission(context: Context): Boolean =
        Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU ||
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) ==
            PackageManager.PERMISSION_GRANTED

    /** Tapping a notification opens the Alerts tab. FLAG_IMMUTABLE as required on Android 12+. */
    private fun contentIntent(context: Context, requestCode: Int): PendingIntent {
        val intent = Intent(context, MainActivity::class.java)
            .putExtra(EXTRA_OPEN_TAB, TAB_ALERTS)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        return PendingIntent.getActivity(
            context,
            requestCode,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
    }

    fun notifyNewAlerts(context: Context, alerts: List<Alert>, phoneEnabled: Boolean) {
        val plan = planNotifications(alerts, phoneEnabled, hasPermission(context))
        if (plan is NotificationPlan.None) return
        ensureChannels(context)
        val manager = NotificationManagerCompat.from(context)
        try {
            when (plan) {
                NotificationPlan.None -> Unit
                is NotificationPlan.Individual -> plan.alerts.forEach { alert ->
                    val explanation = explainAlert(alert)
                    val channel = channelFor(Severity.parse(alert.severity))
                    val notification = NotificationCompat.Builder(context, channel.id)
                        .setSmallIcon(R.drawable.ic_stat_homeradar)
                        .setContentTitle(alert.title.ifBlank { "Home Radar alert" })
                        .setContentText(explanation.meaning)
                        .setStyle(NotificationCompat.BigTextStyle().bigText(explanation.meaning))
                        .setGroup(GROUP_KEY)
                        .setPriority(priorityFor(channel))
                        .setContentIntent(contentIntent(context, alert.id))
                        .setAutoCancel(true)
                        .build()
                    manager.notify(alert.id, notification)
                }

                is NotificationPlan.Summary -> {
                    val inbox = NotificationCompat.InboxStyle()
                        .setBigContentTitle("${plan.count} new Home Radar alerts")
                        .setSummaryText(plan.text)
                    plan.topAlerts.forEach { inbox.addLine(it.title.ifBlank { "Alert ${it.id}" }) }
                    val notification = NotificationCompat.Builder(context, plan.channel.id)
                        .setSmallIcon(R.drawable.ic_stat_homeradar)
                        .setContentTitle("${plan.count} new alerts on your network")
                        .setContentText(plan.text)
                        .setStyle(inbox)
                        .setGroup(GROUP_KEY)
                        .setGroupSummary(true)
                        .setPriority(priorityFor(plan.channel))
                        .setContentIntent(contentIntent(context, SUMMARY_ID))
                        .setAutoCancel(true)
                        .build()
                    manager.notify(SUMMARY_ID, notification)
                }
            }
        } catch (_: SecurityException) {
            // POST_NOTIFICATIONS revoked between the check and the post; drop rather than crash.
        }
    }

    private fun priorityFor(channel: ChannelSpec): Int = when (channel.importance) {
        ChannelImportance.HIGH -> NotificationCompat.PRIORITY_HIGH
        ChannelImportance.DEFAULT -> NotificationCompat.PRIORITY_DEFAULT
        ChannelImportance.LOW -> NotificationCompat.PRIORITY_LOW
    }
}
