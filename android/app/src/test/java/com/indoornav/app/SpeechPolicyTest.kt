package com.indoornav.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SpeechPolicyTest {
    @Test fun speaksEachNewInstructionOnce() {
        val s = SpeechPolicy()
        s.begin(5)
        assertTrue(s.onState(5, "old", null).isEmpty())
        val first = s.onState(6, "Turn left", null)
        assertEquals(1, first.size)
        assertEquals("Turn left", first[0].text)
        assertFalse(first[0].urgent)
        assertTrue(s.onState(6, "Turn left", null).isEmpty())
    }

    @Test fun serverResetIsSilentThenSpeaksAgain() {
        val s = SpeechPolicy()
        s.begin(10)
        assertTrue(s.onState(1, "after reset", true).isEmpty())
        assertEquals("next", s.onState(2, "next", true)[0].text)
    }

    @Test fun neverSpeaksAClearSentenceWithoutAFreshReading() {
        val s = SpeechPolicy()
        s.begin(0)
        assertTrue(s.onState(1, "The way is clear. Continue", null).isEmpty())
        assertTrue(s.onState(2, "The corridor is clear. Updated route.", false).isEmpty())
        assertEquals(1, s.onState(3, "The way is clear. Continue", true).size)
    }

    @Test fun ordinaryWordsContainingClearAreNotConfusedWithSafetyClaims() {
        val s = SpeechPolicy()
        s.begin(0)
        assertEquals(1, s.onState(1, "Turn left at the nuclear lab", null).size)
        assertEquals(1, s.onState(2, "Walk to the Clearwater office", null).size)
    }
}
