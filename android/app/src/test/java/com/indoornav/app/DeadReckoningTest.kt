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
