package com.indoornav.app

import kotlin.math.sqrt

/**
 * Simple step detector for phones without a hardware step sensor: finds peaks in the acceleration magnitude
 * above the slowly changing gravity level. It is a basic detector and has not been calibrated on real walking.
 */
class AccelStepDetector(
    private val minIntervalMs: Long = 320L,
    private val threshold: Double = 1.3,
) {
    private var gravity = 9.81
    private var smooth = 0.0
    private var prev = 0.0
    private var prev2 = 0.0
    private var lastStepMs = Long.MIN_VALUE / 2

    /** Feed one accelerometer sample (m/s^2). Returns true when a step was just detected. */
    fun onSample(tMs: Long, ax: Double, ay: Double, az: Double): Boolean {
        val mag = sqrt(ax * ax + ay * ay + az * az)
        gravity = 0.98 * gravity + 0.02 * mag
        smooth = 0.6 * smooth + 0.4 * (mag - gravity)
        var step = false
        if (prev > threshold && prev >= prev2 && prev >= smooth && tMs - lastStepMs >= minIntervalMs) {
            step = true
            lastStepMs = tMs
        }
        prev2 = prev
        prev = smooth
        return step
    }
}
