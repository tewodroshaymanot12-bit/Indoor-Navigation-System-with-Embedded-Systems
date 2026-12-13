package com.indoornav.app

import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.sin

/** Smooths a compass azimuth (degrees) as a circle, so 359 and 1 average to 0, not 180. */
class HeadingFilter(private val alpha: Double = 0.2) {
    private var s = 0.0
    private var c = 0.0
    private var has = false

    fun update(azimuthDeg: Double): Double {
        val r = Math.toRadians(azimuthDeg)
        if (!has) {
            s = sin(r); c = cos(r); has = true
        } else {
            s += alpha * (sin(r) - s)
            c += alpha * (cos(r) - c)
        }
        return HeadingMath.normalize360(Math.toDegrees(atan2(s, c)))
    }

    fun reset() {
        has = false
    }
}
