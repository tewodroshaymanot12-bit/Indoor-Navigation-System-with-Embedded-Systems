package com.indoornav.app

/** Tells the user, aloud, when the phone cannot reach the navigation server and when it can again. */
class ConnectionMonitor(
    private val failuresToLose: Int = 3,
    private val reminderMs: Long = 15_000L,
) {
    private var failures = 0
    var lost: Boolean = false
        private set
    private var lastSpokenAt = 0L

    fun onSuccess(): List<Utterance> {
        failures = 0
        if (!lost) return emptyList()
        lost = false
        return listOf(Utterance("Connection to the navigation server restored.", false))
    }

    fun onFailure(nowMs: Long): List<Utterance> {
        failures += 1
        if (failures < failuresToLose) return emptyList()
        if (!lost) {
            lost = true
            lastSpokenAt = nowMs
            return listOf(Utterance("Connection to the navigation server lost. Stop and wait. Your position is not being updated.", true))
        }
        if (nowMs - lastSpokenAt >= reminderMs) {
            lastSpokenAt = nowMs
            return listOf(Utterance("Still no connection to the navigation server.", false))
        }
        return emptyList()
    }
}
