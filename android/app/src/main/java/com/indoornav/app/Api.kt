package com.indoornav.app

import java.net.HttpURLConnection
import java.net.URI
import java.net.URL
import java.net.URLEncoder
import java.util.Locale
import org.json.JSONObject

/** Builds backend URLs. Pure functions, unit-tested. */
object Urls {
    /** "192.168.1.5" -> "http://192.168.1.5:5000". Returns null if the text is not a usable http(s) address. */
    fun normalizeBase(input: String): String? {
        var t = input.trim()
        if (t.isEmpty()) return null
        if (!t.contains("://")) t = "http://$t"
        val uri = try {
            URI(t)
        } catch (e: Exception) {
            return null
        }
        val scheme = uri.scheme?.lowercase(Locale.US)
        val host = uri.host
        if ((scheme != "http" && scheme != "https") || host.isNullOrEmpty()) return null
        val port = if (uri.port == -1) (if (scheme == "http") 5000 else 443) else uri.port
        return "$scheme://$host:$port"
    }

    private fun enc(s: String): String = URLEncoder.encode(s, "UTF-8")

    /** A path segment must use %20 for a space ("+" would be a literal plus in a path). */
    private fun encPath(s: String): String = enc(s).replace("+", "%20")

    private fun num(v: Double): String = String.format(Locale.US, "%.3f", v)

    fun health(base: String) = "$base/health"
    fun buildings(base: String) = "$base/buildings"
    fun places(base: String) = "$base/places"
    fun state(base: String) = "$base/state"
    fun navigation(base: String) = "$base/navigation"
    fun stop(base: String) = "$base/stop"
    fun viewer(base: String) = "$base/viewer/?embed=1"

    fun position(base: String, placeId: String) = "$base/position?place=${enc(placeId)}"

    fun start(base: String, dest: String, via: String, fromPlaceId: String?): String {
        val from = if (fromPlaceId.isNullOrEmpty()) "" else "&from=${enc(fromPlaceId)}"
        return "$base/phone/start/${encPath(dest)}?via=${enc(via)}$from"
    }

    fun pose(base: String, p: Pose, source: String): String =
        "$base/phone/pose?x=${num(p.x)}&y=${num(p.y)}&floor=${p.floor}&heading=${num(p.headingDeg)}&source=${enc(source)}"
}

object Parsers {
    private fun str(o: JSONObject, key: String): String = if (o.isNull(key)) "" else o.optString(key, "")

    fun places(json: String): List<Place> {
        val arr = JSONObject(json).getJSONArray("items")
        return (0 until arr.length()).map {
            val o = arr.getJSONObject(it)
            Place(o.getString("id"), o.getString("name"), o.getInt("floor"), str(o, "type"))
        }
    }

    fun buildings(json: String): List<BuildingInfo> {
        val arr = JSONObject(json).getJSONArray("buildings")
        return (0 until arr.length()).map { i ->
            val o = arr.getJSONObject(i)
            val fl = o.getJSONArray("floors")
            BuildingInfo(
                o.getString("id"), o.getString("name"),
                (0 until fl.length()).map { j ->
                    val f = fl.getJSONObject(j)
                    FloorInfo(f.getInt("floor"), f.getString("label"))
                },
            )
        }
    }

    fun polyline(json: String): List<PlacePoint> {
        val arr = JSONObject(json).optJSONArray("polyline") ?: return emptyList()
        return (0 until arr.length()).map {
            val p = arr.getJSONArray(it)
            PlacePoint(p.getDouble(0), p.getDouble(1), p.getInt(2))
        }
    }

    fun state(json: String): NavState {
        val o = JSONObject(json)
        val pos = o.getJSONObject("position")
        val progress = o.optJSONObject("progress")
        return NavState(
            msgId = o.optLong("msg_id", 0L),
            message = str(o, "message"),
            alert = str(o, "alert"),
            navState = str(o, "nav_state"),
            x = pos.getDouble("x"),
            y = pos.getDouble("y"),
            floor = pos.getInt("floor"),
            floorLabel = str(o, "floor_label"),
            percent = progress?.optDouble("percent", 0.0) ?: 0.0,
            sensorStatus = str(o, "sensor_status"),
            external = o.optBoolean("external", false),
            pathClear = if (!o.has("path_clear") || o.isNull("path_clear")) null else o.getBoolean("path_clear"),
            location = str(o, "location"),
            currentStep = if (progress == null) "" else str(progress, "current_step"),
            routeId = o.optLong("route_id", 0L),
        )
    }
}

class ApiException(val code: Int, val body: String) : Exception("HTTP $code: $body")

/** Plain blocking HTTP GET (call it from a background thread). */
class ApiClient(val base: String) {
    fun get(url: String, timeoutMs: Int = 4000): String {
        val c = URL(url).openConnection() as HttpURLConnection
        c.connectTimeout = timeoutMs
        c.readTimeout = timeoutMs
        try {
            val code = c.responseCode
            val stream = if (code in 200..299) c.inputStream else c.errorStream
            val text = stream?.bufferedReader()?.use { it.readText() } ?: ""
            if (code !in 200..299) throw ApiException(code, text)
            return text
        } finally {
            c.disconnect()
        }
    }
}
