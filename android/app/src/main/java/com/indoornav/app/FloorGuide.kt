package com.indoornav.app

import kotlin.math.hypot

/** Floor-change helpers. The phone has no floor sensor: the person confirms arrival on the new floor. */
object FloorGuide {
    /**
     * If the person stands at the start of a stairs/lift segment of the route (within [radiusM]), returns the floor
     * they must confirm, otherwise null.
     */
    fun pendingFloor(polyline: List<PlacePoint>, x: Double, y: Double, floor: Int, radiusM: Double = 2.0): Int? {
        for (i in 0 until polyline.size - 1) {
            val a = polyline[i]
            val b = polyline[i + 1]
            if (a.floor == floor && b.floor != floor && hypot(a.x - x, a.y - y) <= radiusM) return b.floor
        }
        return null
    }

    fun announceFloor(label: String) = "You are now on $label."

    fun prompt(targetLabel: String) =
        "When you arrive on $targetLabel, press the Confirm new floor button, or the volume down key."
}

/** Speaks a floor change once. The first call only remembers the floor. */
class FloorAnnouncer {
    private var floor: Int? = null
    fun onFloor(floor: Int, label: String): Utterance? {
        val before = this.floor
        this.floor = floor
        return if (before != null && before != floor) Utterance(FloorGuide.announceFloor(label), false) else null
    }
}
