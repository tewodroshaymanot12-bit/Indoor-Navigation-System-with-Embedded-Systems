package com.indoornav.app

import kotlin.math.cos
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
}
