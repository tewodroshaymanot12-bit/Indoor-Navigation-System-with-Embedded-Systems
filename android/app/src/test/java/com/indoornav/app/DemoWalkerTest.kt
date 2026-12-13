package com.indoornav.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class DemoWalkerTest {
    private fun run(w: DemoWalker, seconds: Double): Pose {
        var p = w.current()
        var t = 0.0
        while (t < seconds - 1e-9) {
            p = w.advance(0.5)
            t += 0.5
        }
        return p
    }

    @Test fun walksCornerAtFixedSpeed() {
        val w = DemoWalker(listOf(PlacePoint(0.0, 0.0, 0), PlacePoint(6.0, 0.0, 0), PlacePoint(6.0, 8.0, 0)))
        val p5 = run(w, 5.0)
        assertEquals(6.0, p5.x, 1e-6)
        assertEquals(0.0, p5.y, 1e-6)
        assertFalse(w.finished)
        val end = run(DemoWalker(listOf(PlacePoint(0.0, 0.0, 0), PlacePoint(6.0, 0.0, 0), PlacePoint(6.0, 8.0, 0))), 12.0)
        assertEquals(6.0, end.x, 1e-6)
        assertEquals(8.0, end.y, 1e-6)
    }

    @Test fun finishesAndStaysAtTheEnd() {
        val w = DemoWalker(listOf(PlacePoint(0.0, 0.0, 0), PlacePoint(3.0, 0.0, 0)))
        run(w, 5.0)
        assertTrue(w.finished)
        val p = w.advance(1.0)
        assertEquals(3.0, p.x, 1e-9)
    }

    @Test fun waitsOnFloorChangeThenContinuesOnNewFloor() {
        val pts = listOf(
            PlacePoint(0.0, 0.0, 0), PlacePoint(10.0, 0.0, 0),
            PlacePoint(10.0, 0.0, 1), PlacePoint(10.0, 5.0, 1),
        )
        val w = DemoWalker(pts)
        val waiting = run(w, 9.5)
        assertEquals(0, waiting.floor)
        assertEquals(10.0, waiting.x, 1e-6)
        val after = run(w, 3.0)
        assertEquals(1, after.floor)
        assertTrue(after.y > 0.0)
        run(w, 6.0)
        assertTrue(w.finished)
        assertEquals(5.0, w.current().y, 1e-6)
    }

    @Test fun tooShortRouteIsFinishedImmediately() {
        assertTrue(DemoWalker(listOf(PlacePoint(0.0, 0.0, 0))).finished)
        assertTrue(DemoWalker(emptyList()).finished)
    }
}
