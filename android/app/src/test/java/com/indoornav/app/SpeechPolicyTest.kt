package com.indoornav.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SpeechPolicyTest {
    @Test fun speaksEachNewInstructionOnce() {
        val s = SpeechPolicy()
        s.begin(5)
        assertTrue(s.onState(5, "old", "").isEmpty())
        val first = s.onState(6, "Turn left", "")
        assertEquals(1, first.size)
        assertEquals("Turn left", first[0].text)
        assertFalse(first[0].urgent)
        assertTrue(s.onState(6, "Turn left", "").isEmpty())
    }

    @Test fun alertIsUrgentAndSpokenOnlyWhenItChanges() {
        val s = SpeechPolicy()
        s.begin(1)
        val a = s.onState(1, "x", "Obstacle ahead")
        assertEquals(1, a.size)
        assertTrue(a[0].urgent)
        assertTrue(s.onState(1, "x", "Obstacle ahead").isEmpty())
        assertTrue(s.onState(1, "x", "").isEmpty())
        assertEquals(1, s.onState(1, "x", "Obstacle ahead").size)
    }

    @Test fun serverResetIsSilentThenSpeaksAgain() {
        val s = SpeechPolicy()
        s.begin(10)
        assertTrue(s.onState(1, "after reset", "").isEmpty())
        assertEquals("next", s.onState(2, "next", "")[0].text)
    }

    @Test fun alertComesBeforeInstruction() {
        val s = SpeechPolicy()
        s.begin(0)
        val out = s.onState(1, "Go", "Stop")
        assertEquals(listOf("Stop", "Go"), out.map { it.text })
    }
}
