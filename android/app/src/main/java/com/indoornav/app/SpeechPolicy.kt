package com.indoornav.app

data class Utterance(val text: String, val urgent: Boolean)

/**
 * Decides which backend instruction to speak. A new instruction (message id grows) is spoken once; a server reset
 * is resynchronised silently. Safety alerts are NOT handled here (see SafetyAnnouncer).
 *
 * Safety rule: a backend message that says the way is "clear" is only spoken when the backend reports a fresh valid
 * sensor reading (pathClear == true). If the sensor went stale in the meantime the sentence is dropped, so the app
 * can never tell a user that the path is clear on old or missing data.
 */
class SpeechPolicy {
    private var lastMsgId = -1L

    /** Call before a new navigation starts, with the message id the backend has now. */
    fun begin(currentMsgId: Long) {
        lastMsgId = currentMsgId
    }

    fun onState(msgId: Long, message: String, pathClear: Boolean?): List<Utterance> {
        if (msgId < lastMsgId) {                         // the server was reset: resynchronise silently
            lastMsgId = msgId
            return emptyList()
        }
        if (msgId == lastMsgId) return emptyList()
        lastMsgId = msgId
        if (message.isEmpty()) return emptyList()
        if (pathClear != true && CLEAR_WORD.containsMatchIn(message)) return emptyList()
        return listOf(Utterance(message, false))
    }

    companion object {
        private val CLEAR_WORD = Regex("\\bclear(s|ed)?\\b", RegexOption.IGNORE_CASE)
    }
}
