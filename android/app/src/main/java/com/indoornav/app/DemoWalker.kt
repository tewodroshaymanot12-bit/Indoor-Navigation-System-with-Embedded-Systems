package com.indoornav.app

import kotlin.math.atan2
import kotlin.math.hypot
import kotlin.math.min

/**
 * Demonstration positioning: walks a route polyline at a fixed speed, with no sensors and no beacons.
 * It produces the same Pose values as the real sensor path and goes through the same backend endpoint.
 * It is a simulation, never a measurement.
 */
class DemoWalker(
    private val pts: List<PlacePoint>,
    private val speedMps: Double = 1.2,
    private val floorChangePauseS: Double = 3.0,
) {
    private var seg = 0
    private var along = 0.0
    private var waited = 0.0
    private var lastHeading = 90.0

    var finished: Boolean = pts.size < 2
        private set

    init {
        HeadingMath.initialRouteHeadingDeg(pts)?.let { lastHeading = it }
    }

    fun advance(dtS: Double): Pose {
        var remaining = dtS
        while (remaining > 1e-9 && !finished) {
            val a = pts[seg]
            val b = pts[seg + 1]
            if (a.floor != b.floor) {                    // lift or stairs: wait, then appear on the new floor
                val use = min(floorChangePauseS - waited, remaining)
                waited += use
                remaining -= use
                if (waited >= floorChangePauseS - 1e-9) nextSegment()
                continue
            }
            val len = hypot(b.x - a.x, b.y - a.y)
            if (len < 1e-9) {
                nextSegment()
                continue
            }
            lastHeading = Math.toDegrees(atan2(b.y - a.y, b.x - a.x))
            val move = min(remaining * speedMps, len - along)
            along += move
            remaining -= move / speedMps
            if (along >= len - 1e-9) nextSegment()
        }
        return current()
    }

    fun current(): Pose {
        if (pts.isEmpty()) return Pose(0.0, 0.0, 0, lastHeading)
        if (finished) {
            val p = pts.last()
            return Pose(p.x, p.y, p.floor, lastHeading)
        }
        val a = pts[seg]
        val b = pts[seg + 1]
        if (a.floor != b.floor) return Pose(a.x, a.y, a.floor, lastHeading)
        val len = hypot(b.x - a.x, b.y - a.y)
        val f = if (len < 1e-9) 0.0 else along / len
        return Pose(a.x + (b.x - a.x) * f, a.y + (b.y - a.y) * f, a.floor, lastHeading)
    }

    private fun nextSegment() {
        seg += 1
        along = 0.0
        waited = 0.0
        if (seg >= pts.size - 1) finished = true
    }
}
