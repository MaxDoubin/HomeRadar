package com.homeradar.core.state

import com.homeradar.core.model.Alert
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/** Outcome of diffing a fetched alert list against the persisted last-seen id. */
data class CatchUpResult(
    /** Unresolved alerts newer than the last-seen id, oldest first. Empty on the seeding pass. */
    val toNotify: List<Alert>,
    /** The id to persist; never lower than what was stored. */
    val newLastSeenId: Int,
    /** True when this was the first look at an appliance: state was seeded, nothing notified. */
    val seeded: Boolean,
)

/**
 * Pure diff used by the foreground catch-up, the websocket path and the WorkManager poll.
 *
 * - [lastSeenId] null means "never looked at this appliance": seed from the current maximum
 *   and notify nothing, so pairing doesn't replay history.
 * - Afterwards, anything unresolved with `id > lastSeenId` is new. A restart does NOT
 *   re-baseline, so alerts that arrived while the app was dead still notify.
 */
fun computeCatchUp(alerts: List<Alert>, lastSeenId: Int?): CatchUpResult {
    val maxId = alerts.maxOfOrNull { it.id }
    if (lastSeenId == null) {
        return CatchUpResult(emptyList(), maxId ?: 0, seeded = true)
    }
    val fresh = alerts.filter { it.is_resolved == 0 && it.id > lastSeenId }.sortedBy { it.id }
    return CatchUpResult(fresh, maxOf(lastSeenId, maxId ?: lastSeenId), seeded = false)
}

/** Persistence for last-seen alert ids, keyed by appliance address. DataStore-backed in the app. */
interface SeenAlertStore {
    suspend fun lastSeenId(address: String): Int?
    suspend fun saveLastSeenId(address: String, id: Int)
    suspend fun reset(address: String)
}

class InMemorySeenAlertStore : SeenAlertStore {
    private val ids = mutableMapOf<String, Int>()
    override suspend fun lastSeenId(address: String): Int? = ids[address]
    override suspend fun saveLastSeenId(address: String, id: Int) { ids[address] = id }
    override suspend fun reset(address: String) { ids.remove(address) }
}

/**
 * Glue: load the persisted id, diff, persist the new id, return what to notify. A
 * process-wide mutex stops the websocket path and a background poll from both
 * notifying for the same alerts.
 */
class AlertCatchUp(private val store: SeenAlertStore) {
    suspend fun process(address: String, alerts: List<Alert>): List<Alert> = lock.withLock {
        val result = computeCatchUp(alerts, store.lastSeenId(address))
        val previous = store.lastSeenId(address)
        if (previous == null || result.newLastSeenId != previous) {
            store.saveLastSeenId(address, result.newLastSeenId)
        }
        result.toNotify
    }

    private companion object {
        val lock = Mutex()
    }
}
