package com.indoornav.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class UrlsTest {
    @Test fun normalizeBase() {
        assertEquals("http://192.168.1.5:5000", Urls.normalizeBase("192.168.1.5"))
        assertEquals("http://192.168.1.5:5000", Urls.normalizeBase("  192.168.1.5  "))
        assertEquals("http://10.0.0.2:8080", Urls.normalizeBase("http://10.0.0.2:8080/"))
        assertEquals("https://example.com:443", Urls.normalizeBase("https://example.com"))
        assertNull(Urls.normalizeBase(""))
        assertNull(Urls.normalizeBase("ftp://host"))
        assertNull(Urls.normalizeBase("not a host"))
    }

    @Test fun viewerIsEmbedded() {
        assertEquals("http://h:5000/viewer/?embed=1", Urls.viewer("http://h:5000"))
    }

    @Test fun poseUrl() {
        assertEquals(
            "http://h:5000/phone/pose?x=1.500&y=2.000&floor=1&heading=90.000&source=pdr",
            Urls.pose("http://h:5000", Pose(1.5, 2.0, 1, 90.0), "pdr"),
        )
    }

    @Test fun startUrlEncodesPathWithPercent20() {
        assertEquals("b/phone/start/Restroom?via=auto", Urls.start("b", "Restroom", "auto", null))
        assertEquals("b/phone/start/Classroom%20101?via=stairs&from=F0-101", Urls.start("b", "Classroom 101", "stairs", "F0-101"))
    }
}

class ParsersTest {
    @Test fun places() {
        val p = Parsers.places(Fixtures.read("places.json"))
        assertEquals(45, p.size)
        assertTrue(p.any { it.type == "restroom" })
        assertTrue(p.any { it.id == "F0-101" && it.name == "Classroom 101" && it.floor == 0 })
    }

    @Test fun buildings() {
        val b = Parsers.buildings(Fixtures.read("buildings.json"))
        assertEquals(1, b.size)
        assertEquals(listOf("Floor 1", "Floor 2", "Floor 3"), b[0].floors.map { it.label })
        assertEquals(listOf(0, 1, 2), b[0].floors.map { it.index })
    }

    @Test fun polylineFromRealRoute() {
        val line = Parsers.polyline(Fixtures.read("navigation.json"))
        assertTrue(line.size >= 2)
        assertEquals(0, line.first().floor)
        assertEquals(2, line.last().floor)
        assertNotNull(HeadingMath.initialRouteHeadingDeg(line))
    }

    @Test fun stateAndPoseAnswers() {
        for (name in listOf("state.json", "pose.json")) {
            val s = Parsers.state(Fixtures.read(name))
            assertTrue(name, s.external)
            assertTrue(name, s.message.isNotEmpty())
            assertEquals(name, "Floor 1", s.floorLabel)
            assertTrue(name, s.msgId > 0)
        }
    }

    @Test fun categoriesFindRealPlaces() {
        val p = Parsers.places(Fixtures.read("places.json"))
        val toilets = Categories.placesFor(Categories.ALL.first { it.label == "Toilets" }, p)
        assertTrue(toilets.isNotEmpty() && toilets.all { it.type == "restroom" })
        val any = Categories.placesFor(Categories.ALL.first(), p)
        assertTrue(any.none { it.type == "stairwell" || it.type == "elevator" })
        val exits = Categories.placesFor(Categories.ALL.first { it.label == "Exits" }, p)
        assertTrue(exits.any { it.type == "exit" })
    }

    @Test fun pathClearIsTriStateAndMissingMeansUnknown() {
        fun json(extra: String) =
            """{"msg_id":1,"message":"m","alert":"","nav_state":"walking","position":{"x":1,"y":2,"floor":0},""" +
                """"floor_label":"Floor 1","progress":{"percent":10.0,"current_step":"Go"}$extra}"""
        assertEquals(true, Parsers.state(json(""","path_clear":true""")).pathClear)
        assertEquals(false, Parsers.state(json(""","path_clear":false""")).pathClear)
        assertNull(Parsers.state(json(""","path_clear":null""")).pathClear)
        assertNull(Parsers.state(json("")).pathClear)
    }

    @Test fun realBackendStateGivesUnknownPathWithoutASensor() {
        val s = Parsers.state(Fixtures.read("state.json"))
        assertNull(s.pathClear)                       // the fixture was captured with no sensor connected
        assertTrue(s.alert.contains("path unknown"))
        assertEquals("no_sensor", s.sensorStatus)
        assertTrue(s.routeId > 0)
        assertTrue(s.location.isNotEmpty())
        assertTrue(s.currentStep.isNotEmpty())
    }
}
