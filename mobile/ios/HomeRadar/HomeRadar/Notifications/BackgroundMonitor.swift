import BackgroundTasks
import Foundation
import os

/// Opt-in background alert polling via `BGAppRefreshTask`.
///
/// iOS decides when (and whether) a refresh task actually runs; the earliest
/// begin date below is only a request. Expect runs every few hours at best,
/// less often with Low Power Mode, a rarely opened app, or no network.
/// Alerts are not guaranteed to arrive promptly in the background; the app
/// also catches up every time it is opened.
enum BackgroundMonitor {
    /// Must match `BGTaskSchedulerPermittedIdentifiers` in project.yml.
    static let taskIdentifier = "org.homeradar.app.alertRefresh"
    static let requestedInterval: TimeInterval = 15 * 60

    private static let log = Logger(subsystem: "org.homeradar.app", category: "background")

    /// Registers the launch handler. Must be called before the app finishes
    /// launching (from `App.init`).
    static func register() {
        let registered = BGTaskScheduler.shared.register(forTaskWithIdentifier: taskIdentifier, using: nil) { task in
            guard let refreshTask = task as? BGAppRefreshTask else {
                task.setTaskCompleted(success: false)
                return
            }
            BackgroundMonitor.handle(refreshTask)
        }
        if !registered {
            log.error("Could not register the background refresh task")
        }
    }

    /// Asks iOS for another refresh. Call when the app moves to the background
    /// and again at the end of each refresh.
    static func schedule() {
        let request = BGAppRefreshTaskRequest(identifier: taskIdentifier)
        request.earliestBeginDate = Date(timeIntervalSinceNow: requestedInterval)
        do {
            try BGTaskScheduler.shared.submit(request)
        } catch {
            log.error("Could not schedule background refresh: \(error.localizedDescription)")
        }
    }

    static func cancel() {
        BGTaskScheduler.shared.cancel(taskRequestWithIdentifier: taskIdentifier)
    }

    private static func handle(_ task: BGAppRefreshTask) {
        // Queue the next run first so a crash or expiry doesn't end the chain.
        BackgroundMonitor.schedule()
        let work = Task {
            let success = await BackgroundMonitor.pollOnce()
            task.setTaskCompleted(success: success)
        }
        task.expirationHandler = {
            work.cancel()
        }
    }

    /// One poll: fetch unresolved alerts for the saved appliance and notify
    /// about anything newer than the persisted last-seen id. Returns false
    /// only when the fetch failed.
    static func pollOnce(
        preferences: PhonePreferences = PhonePreferences(),
        connectionStore: ConnectionStore = ConnectionStore()
    ) async -> Bool {
        guard preferences.backgroundMonitoringEnabled else { return true }
        guard let address = connectionStore.address, !address.isEmpty,
              let token = connectionStore.token, !token.isEmpty else { return true }

        let client = HomeRadarClient(baseAddress: address, token: token)
        let notifier = LocalAlertNotifier(address: address)
        notifier.notificationsEnabled = preferences.notificationsEnabled
        do {
            try await notifier.catchUp(using: client)
            return true
        } catch {
            log.error("Background poll failed: \(error.localizedDescription)")
            return false
        }
    }
}
