package com.indoornav.app

import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.sin

/**
 * Pedestrian dead reckoning: every detected step moves the estimate by one step length in the current heading.
 * This is an ESTIMATE that drifts. Its real accuracy has not been measured; the backend snaps it to the route.
 */
class DeadReckoning(startX: Double, startY: Double, startFloor: Int, var stepLengthM: Double = 0.70) {
    var x: Double = startX
        private set
    var y: Double = startY
        private set
    var floor: Int = startFloor
        private set
    var headingOffsetDeg: Double = 0.0
        private set
    var aligned: Boolean = false
        private set
    var steps: Int = 0
        private set

    /** The user faces along the first part of the route: remember how the compass maps onto the building. */
    fun align(routeHeadingDeg: Double, azimuthDeg: Double) {
        headingOffsetDeg = HeadingMath.offsetFor(routeHeadingDeg, azimuthDeg)
        aligned = true
    }

    fun setFloor(newFloor: Int) {
        floor = newFloor
    }

    fun moveTo(newX: Double, newY: Double, newFloor: Int) {
        x = newX
        y = newY
        floor = newFloor
    }

    /** One detected step with the compass azimuth at that moment. Returns the new pose. */
    fun onStep(azimuthDeg: Double): Pose {
        val h = HeadingMath.buildingHeadingDeg(azimuthDeg, headingOffsetDeg)
        val rad = Math.toRadians(h)
        x += stepLengthM * cos(rad)
        y += stepLengthM * sin(rad)
        steps += 1
        return Pose(x, y, floor, h)
    }

    /**
     * Drift handling: the backend tells us where on the route it placed us. If that is on the same floor and close
     * (default 2 m, under the backend's 2.5 m off-route limit), pull the estimate part of the way there. A larger
     * gap is NOT corrected, so the backend can still notice that the person really left the route.
     * Returns true if a correction was applied.
     */
    fun correctToRoute(snapX: Double, snapY: Double, snapFloor: Int, gain: Double = 0.5, maxGapM: Double = 2.0): Boolean {
        if (snapFloor != floor) return false
        val gap = hypot(snapX - x, snapY - y)
        if (gap > maxGapM) return false
        x += gain * (snapX - x)
        y += gain * (snapY - y)
        return true
    }

    /**
     * Gently turns the heading offset so that the walking direction agrees with the route segment the person is on.
     * Only for small differences (default under 30 degrees), so real turns are never "corrected" away.
     */
    fun nudgeHeading(routeHeadingDeg: Double, azimuthDeg: Double, gain: Double = 0.1, maxErrDeg: Double = 30.0): Boolean {
        val current = HeadingMath.buildingHeadingDeg(azimuthDeg, headingOffsetDeg)
        var err = HeadingMath.normalize360(routeHeadingDeg - current)
        if (err > 180.0) err -= 360.0
        if (kotlin.math.abs(err) > maxErrDeg) return false
        headingOffsetDeg = HeadingMath.normalize360(headingOffsetDeg + gain * err)
        return true
    }
}
