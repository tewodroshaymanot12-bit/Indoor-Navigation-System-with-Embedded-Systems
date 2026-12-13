package com.indoornav.app

import kotlin.math.PI
import kotlin.math.sin
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** Synthetic signals only. This does NOT show the detector is accurate on a real person walking. */
class AccelStepDetectorTest {
    private fun count(hz: Double, amp: Double, seconds: Int): Int {
        val d = AccelStepDetector()
        var steps = 0
        val n = seconds * 50
        for (i in 0 until n) {
            val t = i * 20L
            val az = 9.81 + amp * sin(2 * PI * hz * i / 50.0)
            if (d.onSample(t, 0.0, 0.0, az)) steps++
        }
        return steps
    }

    @Test fun standingStillIsNotAStep() {
        assertEquals(0, count(2.0, 0.0, 10))
    }

    @Test fun walkingPaceGivesAboutOneStepPerCycle() {
        val steps = count(2.0, 3.0, 10)
        assertTrue("steps=$steps", steps in 16..24)
    }

    @Test fun tooFastShakingIsLimitedByMinimumInterval() {
        val steps = count(10.0, 6.0, 10)
        assertTrue("steps=$steps", steps <= 32)
    }
}
