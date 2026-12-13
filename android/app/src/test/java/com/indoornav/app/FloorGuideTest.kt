package com.indoornav.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class FloorGuideTest {
    private val route = listOf(
        PlacePoint(0.0, 0.0, 0), PlacePoint(10.0, 0.0, 0),
        PlacePoint(10.0, 0.0, 1), PlacePoint(10.0, 5.0, 1),
    )

    @Test fun pendingOnlyNearTheStairsOnTheRightFloor() {
        assertEquals(1, FloorGuide.pendingFloor(route, 9.5, 0.0, 0))
        assertEquals(1, FloorGuide.pendingFloor(route, 10.0, 0.0, 0))
        assertNull(FloorGuide.pendingFloor(route, 3.0, 0.0, 0))
        assertNull(FloorGuide.pendingFloor(route, 10.0, 3.0, 1))
    }

    @Test fun promptNamesTheFloorAndTheKeys() {
        val p = FloorGuide.prompt("Floor 2")
        assertTrue(p.contains("Floor 2") && p.contains("Confirm new floor") && p.contains("volume down"))
    }

    @Test fun announcerSpeaksOnlyRealChanges() {
        val a = FloorAnnouncer()
        assertNull(a.onFloor(0, "Floor 1"))
        assertNull(a.onFloor(0, "Floor 1"))
        val u = a.onFloor(1, "Floor 2")
        assertNotNull(u)
        assertEquals("You are now on Floor 2.", u!!.text)
        assertNull(a.onFloor(1, "Floor 2"))
    }
}
