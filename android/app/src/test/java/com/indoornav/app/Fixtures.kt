package com.indoornav.app

/** Loads the JSON captured from the real Python backend (checked against it by test_android_contract.py). */
object Fixtures {
    fun read(name: String): String =
        Fixtures::class.java.classLoader!!.getResourceAsStream(name)!!.bufferedReader().use { it.readText() }
}
