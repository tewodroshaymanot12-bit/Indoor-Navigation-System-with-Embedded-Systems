package com.indoornav.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SafetyAnnouncerTest {
    private fun noClearWord(list: List<Utterance>) =
        list.none { Regex("\\b(clear|safe)\\b", RegexOption.IGNORE_CASE).containsMatchIn(it.text) }

    @Test fun unknownSensorIsAnnouncedUrgentlyAndNeverAsClear() {
        val a = SafetyAnnouncer()
        val out = a.onState(0, null, "Obstacle sensor not responding: path unknown")
        assertEquals(1, out.size)
        assertTrue(out[0].urgent)
        assertTrue(out[0].text.contains("unknown"))
        assertTrue(noClearWord(out))
        assertTrue(a.unsafeNow())
    }

    @Test fun unknownIsRepeatedOnlyAfterTheReminderInterval() {
        val a = SafetyAnnouncer(unknownReminderMs = 30_000L)
        assertEquals(1, a.onState(0, null, "").size)
        assertTrue(a.onState(10_000, null, "").isEmpty())
        val again = a.onState(31_000, null, "")
        assertEquals(1, again.size)
        assertFalse(again[0].urgent)
        assertTrue(noClearWord(again))
    }

    @Test fun demoModeSaysItOnceAndIsNotAlarming() {
        val a = SafetyAnnouncer(demo = true)
        val first = a.onState(0, null, "")
        assertEquals(1, first.size)
        assertFalse(first[0].urgent)
        assertTrue(first[0].text.contains("Demonstration"))
        assertTrue(a.onState(120_000, null, "").isEmpty())
    }

    @Test fun obstacleWarnsImmediatelyAndRepeatsWhileItStays() {
        val a = SafetyAnnouncer(obstacleRepeatMs = 4_000L)
        val first = a.onState(0, false, "Careful, obstacle ahead")
        assertEquals("Careful. Obstacle ahead.", first[0].text)
        assertTrue(first[0].urgent)
        assertTrue(a.onState(2_000, false, "Careful, obstacle ahead").isEmpty())
        assertEquals(1, a.onState(4_500, false, "Careful, obstacle ahead").size)
    }

    @Test fun veryCloseObstacleIsAStopAndInterruptsTheCarefulWarning() {
        val a = SafetyAnnouncer()
        a.onState(0, false, "Careful, obstacle ahead")
        val out = a.onState(500, false, "STOP! Obstacle very close")
        assertEquals(1, out.size)
        assertEquals("Stop. Obstacle very close.", out[0].text)
    }

    @Test fun obstacleEndingIsReportedWithoutClaimingSafety() {
        val a = SafetyAnnouncer()
        a.onState(0, false, "STOP! Obstacle very close")
        val out = a.onState(1_000, true, "")
        assertEquals(1, out.size)
        assertEquals("Obstacle no longer detected.", out[0].text)
        assertTrue(noClearWord(out))
        assertFalse(a.unsafeNow())
    }

    @Test fun sensorLostAfterObstacleWarnsAgain() {
        val a = SafetyAnnouncer()
        a.onState(0, false, "STOP! Obstacle very close")
        val out = a.onState(1_000, null, "Obstacle sensor not responding: path unknown")
        assertEquals(1, out.size)
        assertTrue(out[0].text.contains("unknown"))
        assertTrue(a.unsafeNow())
    }

    @Test fun sensorComingBackIsReportedOnce() {
        val a = SafetyAnnouncer()
        a.onState(0, null, "")
        val out = a.onState(1_000, true, "")
        assertEquals("Obstacle sensor connected.", out[0].text)
        assertTrue(a.onState(2_000, true, "").isEmpty())
    }

    @Test fun healthyReadingStaysSilent() {
        val a = SafetyAnnouncer()
        assertTrue(a.onState(0, true, "").isEmpty())
        assertFalse(a.unsafeNow())
    }
}
