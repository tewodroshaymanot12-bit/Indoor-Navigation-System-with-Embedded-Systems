package com.indoornav.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test

class HeadingMathTest {
    private val eps = 1e-6

    @Test fun normalizeWraps() {
        assertEquals(350.0, HeadingMath.normalize360(-10.0), eps)
        assertEquals(10.0, HeadingMath.normalize360(370.0), eps)
        assertEquals(0.0, HeadingMath.normalize360(360.0), eps)
    }

    @Test fun flatPhoneTopNorth() {
        val r = floatArrayOf(1f, 0f, 0f, 0f, 1f, 0f, 0f, 0f, 1f)
        assertEquals(0.0, HeadingMath.azimuthDeg(r), 1e-4)
    }

    @Test fun flatPhoneTopEast() {
        val r = floatArrayOf(0f, 1f, 0f, -1f, 0f, 0f, 0f, 0f, 1f)
        assertEquals(90.0, HeadingMath.azimuthDeg(r), 1e-4)
    }

    @Test fun uprightPhoneFacingNorth() {
        val r = floatArrayOf(1f, 0f, 0f, 0f, 0f, -1f, 0f, 1f, 0f)
        assertEquals(0.0, HeadingMath.azimuthDeg(r), 1e-4)
    }

    @Test fun uprightPhoneFacingEast() {
        val r = floatArrayOf(0f, 0f, -1f, -1f, 0f, 0f, 0f, 1f, 0f)
        assertEquals(90.0, HeadingMath.azimuthDeg(r), 1e-4)
    }

    @Test fun alignmentMakesCompassMatchRoute() {
        val offset = HeadingMath.offsetFor(90.0, 30.0)
        assertEquals(90.0, HeadingMath.buildingHeadingDeg(30.0, offset), eps)
        // turning 30 degrees clockwise (compass up) turns the building heading 30 degrees clockwise (down)
        assertEquals(60.0, HeadingMath.buildingHeadingDeg(60.0, offset), eps)
    }

    @Test fun initialRouteHeadingSkipsFloorChange() {
        val pts = listOf(PlacePoint(0.0, 0.0, 0), PlacePoint(0.0, 0.0, 1), PlacePoint(0.0, 5.0, 1))
        assertEquals(90.0, HeadingMath.initialRouteHeadingDeg(pts)!!, eps)
        assertNull(HeadingMath.initialRouteHeadingDeg(listOf(PlacePoint(0.0, 0.0, 0))))
        assertNotNull(HeadingMath.initialRouteHeadingDeg(listOf(PlacePoint(0.0, 0.0, 0), PlacePoint(1.0, 0.0, 0))))
    }
}

class HeadingFilterAndRouteTest {
    @Test fun filterAveragesAcrossNorthNotThroughSouth() {
        val f = HeadingFilter(alpha = 0.5)
        f.update(350.0)
        val v = f.update(10.0)
        assertTrue("v=$v", v < 5.0 || v > 355.0)
    }

    @Test fun filterConvergesToASteadyValue() {
        val f = HeadingFilter(alpha = 0.3)
        var v = 0.0
        repeat(40) { v = f.update(120.0) }
        assertEquals(120.0, v, 1e-6)
    }

    @Test fun segmentHeadingPicksTheNearestSegmentOnTheSameFloor() {
        val pts = listOf(
            PlacePoint(0.0, 0.0, 0), PlacePoint(10.0, 0.0, 0), PlacePoint(10.0, 10.0, 0),
            PlacePoint(10.0, 10.0, 1), PlacePoint(0.0, 10.0, 1),
        )
        assertEquals(0.0, HeadingMath.segmentHeadingAt(pts, 5.0, 0.5, 0)!!, 1e-6)
        assertEquals(90.0, HeadingMath.segmentHeadingAt(pts, 10.4, 6.0, 0)!!, 1e-6)
        assertEquals(180.0, HeadingMath.segmentHeadingAt(pts, 4.0, 10.0, 1)!!, 1e-6)
        assertNull(HeadingMath.segmentHeadingAt(pts, 5.0, 8.0, 0))
    }
}
