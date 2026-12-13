package com.indoornav.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ConnectionMonitorTest {
    @Test fun oneOrTwoFailuresAreSilentThirdIsUrgent() {
        val m = ConnectionMonitor()
        assertTrue(m.onFailure(0).isEmpty())
        assertTrue(m.onFailure(1_000).isEmpty())
        val out = m.onFailure(2_000)
        assertEquals(1, out.size)
        assertTrue(out[0].urgent)
        assertTrue(m.lost)
    }

    @Test fun successResetsTheCounter() {
        val m = ConnectionMonitor()
        m.onFailure(0); m.onFailure(1_000)
        assertTrue(m.onSuccess().isEmpty())
        assertTrue(m.onFailure(2_000).isEmpty())
        assertFalse(m.lost)
    }

    @Test fun remindsWhileLostThenReportsRestoration() {
        val m = ConnectionMonitor(reminderMs = 15_000L)
        repeat(3) { m.onFailure(it * 1_000L) }
        assertTrue(m.onFailure(5_000).isEmpty())
        assertEquals(1, m.onFailure(20_000).size)
        val back = m.onSuccess()
        assertEquals(1, back.size)
        assertTrue(back[0].text.contains("restored"))
        assertTrue(m.onSuccess().isEmpty())
    }
}
