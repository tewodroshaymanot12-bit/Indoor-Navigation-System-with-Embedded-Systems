package com.indoornav.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class DeadReckoningTest {
    @Test fun stepsMoveAlongAlignedHeading() {
        val d = DeadReckoning(0.0, 0.0, 0, 0.70)
        assertFalse(d.aligned)
        d.align(0.0, 0.0)
        assertTrue(d.aligned)
        repeat(3) { d.onStep(0.0) }
        assertEquals(2.1, d.x, 1e-9)
        assertEquals(0.0, d.y, 1e-9)
        assertEquals(3, d.steps)
    }

    @Test fun turningRightGoesDownTheMap() {
        val d = DeadReckoning(0.0, 0.0, 0, 1.0)
        d.align(0.0, 0.0)                       // facing +x
        d.onStep(90.0)                          // compass 90 degrees clockwise: heading -90 -> -y
        assertEquals(0.0, d.x, 1e-9)
        assertEquals(-1.0, d.y, 1e-9)
    }

    @Test fun floorAndMoveTo() {
        val d = DeadReckoning(1.0, 1.0, 0)
        d.setFloor(2)
        assertEquals(2, d.floor)
        d.moveTo(5.0, 6.0, 1)
        assertEquals(5.0, d.x, 0.0)
        assertEquals(6.0, d.y, 0.0)
        assertEquals(1, d.floor)
        assertEquals(1, d.onStep(0.0).floor)
    }
}

class DriftHandlingTest {
    @Test fun smallGapIsPulledTowardTheRouteHalfWay() {
        val d = DeadReckoning(0.0, 1.0, 0)
        assertTrue(d.correctToRoute(0.0, 0.0, 0))
        assertEquals(0.5, d.y, 1e-9)
    }

    @Test fun bigGapOrOtherFloorIsNotCorrectedSoRealDeviationStaysVisible() {
        val d = DeadReckoning(0.0, 3.0, 0)
        assertFalse(d.correctToRoute(0.0, 0.0, 0))
        assertEquals(3.0, d.y, 0.0)
        assertFalse(d.correctToRoute(0.0, 3.0, 1))
    }

    @Test fun headingNudgeIsSmallAndIgnoresRealTurns() {
        val d = DeadReckoning(0.0, 0.0, 0)
        d.align(0.0, 0.0)                                   // offset 0, azimuth 0 -> heading 0
        assertTrue(d.nudgeHeading(10.0, 0.0))               // route is 10 degrees to the left of our heading
        assertEquals(1.0, d.headingOffsetDeg, 1e-9)         // offset moves 10% of the error
        assertFalse(d.nudgeHeading(90.0, 0.0))              // a 90 degree difference is a turn, not drift
        assertEquals(1.0, d.headingOffsetDeg, 1e-9)
    }

    @Test fun repeatedNudgesConvergeOnTheRouteHeading() {
        val d = DeadReckoning(0.0, 0.0, 0)
        d.align(0.0, 0.0)
        repeat(60) { d.nudgeHeading(20.0, 0.0) }
        assertEquals(20.0, HeadingMath.buildingHeadingDeg(0.0, d.headingOffsetDeg), 0.5)
    }
}
