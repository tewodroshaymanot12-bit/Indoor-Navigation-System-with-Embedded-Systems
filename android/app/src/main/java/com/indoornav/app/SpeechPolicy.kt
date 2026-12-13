package com.indoornav.app

data class Utterance(val text: String, val urgent: Boolean)

/**
 * Decides what to say from the backend state. A new instruction is spoken once (message id grows); a changed
 * safety alert is spoken first and interrupts. Nothing is spoken twice, and a server reset is not spoken.
 */
class SpeechPolicy {
    private var lastMsgId = -1L
    private var lastAlert = ""

    /** Call before a new navigation starts, with the message id the backend has now. */
    fun begin(currentMsgId: Long) {
        lastMsgId = currentMsgId
        lastAlert = ""
    }

    fun onState(msgId: Long, message: String, alert: String): List<Utterance> {
        val out = ArrayList<Utterance>()
        if (alert.isNotEmpty() && alert != lastAlert) out.add(Utterance(alert, true))
        lastAlert = alert
        if (msgId < lastMsgId) {                         // the server was reset: resynchronise silently
            lastMsgId = msgId
        } else if (msgId > lastMsgId) {
            lastMsgId = msgId
            if (message.isNotEmpty()) out.add(Utterance(message, false))
        }
        return out
    }
}
