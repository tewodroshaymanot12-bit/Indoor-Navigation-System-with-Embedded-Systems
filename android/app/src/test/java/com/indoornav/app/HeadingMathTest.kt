package com.indoornav.app

import org.junit.Assert.assertEquals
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
