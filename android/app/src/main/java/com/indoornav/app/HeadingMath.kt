package com.indoornav.app

import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.hypot

/** Compass and building-heading maths. No Android classes, so it is unit-tested on the JVM. */
object HeadingMath {
    fun normalize360(deg: Double): Double {
        var v = deg % 360.0
        if (v < 0) v += 360.0
        return v
    }

    /**
     * Compass azimuth (degrees clockwise from north) of the direction the person faces, from the 3x3 row-major
     * rotation matrix of SensorManager.getRotationMatrixFromVector (device -> world: east, north, up).
     * Phone upright (camera forward): uses the back-camera axis (-Z). Phone flat: uses the top edge (+Y).
     */
    fun azimuthDeg(r: FloatArray): Double {
        require(r.size >= 9) { "rotation matrix needs 9 values" }
        val flat = abs(r[8]) > 0.7f
        val east: Double
        val north: Double
        if (flat) {
            east = r[1].toDouble()
            north = r[4].toDouble()
        } else {
            east = -r[2].toDouble()
            north = -r[5].toDouble()
        }
        return normalize360(Math.toDegrees(atan2(east, north)))
    }

    /** Building heading (counter-clockwise from +x) for a compass azimuth, given the calibrated offset. */
    fun buildingHeadingDeg(azimuthDeg: Double, offsetDeg: Double): Double = normalize360(offsetDeg - azimuthDeg)

    /** Offset that makes the current compass azimuth point along the given route heading. */
    fun offsetFor(routeHeadingDeg: Double, azimuthDeg: Double): Double = normalize360(routeHeadingDeg + azimuthDeg)

    /** Heading of the first usable segment of a route polyline (same floor, longer than 5 cm), or null. */
    fun initialRouteHeadingDeg(polyline: List<PlacePoint>): Double? {
        for (i in 0 until polyline.size - 1) {
            val a = polyline[i]
            val b = polyline[i + 1]
            if (a.floor == b.floor && hypot(b.x - a.x, b.y - a.y) > 0.05) {
                return normalize360(Math.toDegrees(atan2(b.y - a.y, b.x - a.x)))
            }
        }
        return null
    }

    /** Heading of the same-floor route segment nearest to (x, y), or null if none is within maxDistM. */
    fun segmentHeadingAt(polyline: List<PlacePoint>, x: Double, y: Double, floor: Int, maxDistM: Double = 3.0): Double? {
        var best: Double? = null
        var bestD = maxDistM
        for (i in 0 until polyline.size - 1) {
            val a = polyline[i]
            val b = polyline[i + 1]
            if (a.floor != floor || b.floor != floor) continue
            val dx = b.x - a.x
            val dy = b.y - a.y
            val len2 = dx * dx + dy * dy
            if (len2 < 0.0025) continue
            val t = (((x - a.x) * dx + (y - a.y) * dy) / len2).coerceIn(0.0, 1.0)
            val d = hypot(x - (a.x + t * dx), y - (a.y + t * dy))
            if (d <= bestD) {
                bestD = d
                best = normalize360(Math.toDegrees(atan2(dy, dx)))
            }
        }
        return best
    }
}
