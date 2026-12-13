package com.indoornav.app

/**
 * Turns the obstacle-sensor facts from the backend into spoken warnings.
 *
 * pathClear: true  = a fresh, valid reading says nothing is close
 *            false = a fresh, valid reading says something is close
 *            null  = unknown (no sensor, stale, invalid): treated as UNSAFE TO ASSUME CLEAR
 *
 * It never says "clear" or "safe". When the sensor is unknown it says so and tells the user to use the cane.
 * Obstacle warnings repeat while the obstacle remains. `demo` = simulated walking: the unknown state is announced
 * once and not repeated.
 */
class SafetyAnnouncer(
    private val demo: Boolean = false,
    private val obstacleRepeatMs: Long = 4_000L,
    private val unknownReminderMs: Long = 30_000L,
) {
    private enum class Kind { NONE, OBSTACLE, UNKNOWN, OK }

    private var kind = Kind.NONE
    private var lastText = ""
    private var lastSpokenAt = 0L

    fun onState(nowMs: Long, pathClear: Boolean?, alert: String): List<Utterance> {
        val out = ArrayList<Utterance>()
        when (pathClear) {
            false -> {
                val text = if (alert.contains("STOP", ignoreCase = true)) "Stop. Obstacle very close."
                else "Careful. Obstacle ahead."
                val changed = kind != Kind.OBSTACLE || text != lastText
                if (changed || nowMs - lastSpokenAt >= obstacleRepeatMs) {
                    out.add(Utterance(text, true))
                    lastSpokenAt = nowMs
                }
                lastText = text
                kind = Kind.OBSTACLE
            }
            null -> {
                val text = if (demo) "Demonstration mode. No obstacle sensor is connected."
                else "Obstacle sensor not available. The path ahead is unknown. Use your cane and walk slowly."
                if (kind != Kind.UNKNOWN) {
                    out.add(Utterance(text, !demo))
                    lastSpokenAt = nowMs
                } else if (!demo && nowMs - lastSpokenAt >= unknownReminderMs) {
                    out.add(Utterance(text, false))
                    lastSpokenAt = nowMs
                }
                lastText = text
                kind = Kind.UNKNOWN
            }
            true -> {
                if (kind == Kind.OBSTACLE) out.add(Utterance("Obstacle no longer detected.", false))
                else if (kind == Kind.UNKNOWN && !demo) out.add(Utterance("Obstacle sensor connected.", false))
                kind = Kind.OK
                lastText = ""
            }
        }
        return out
    }

    /** True while the user must be warned (obstacle or unknown). The UI uses it for a visible warning. */
    fun unsafeNow(): Boolean = kind == Kind.OBSTACLE || kind == Kind.UNKNOWN
}
