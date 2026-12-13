package com.indoornav.app

import android.annotation.SuppressLint
import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.os.VibrationEffect
import android.os.Vibrator
import android.view.KeyEvent
import android.speech.tts.TextToSpeech
import android.view.WindowManager
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.AdapterView
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.Spinner
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import java.util.Locale
import java.util.concurrent.Executors

/**
 * Phone-controlled 3D indoor navigation demo.
 *
 * The backend (Python) stays the navigation brain. This app only (1) lets the user pick building, floor, start and
 * destination, (2) estimates the walking position with the phone's sensors or, in DEMO mode, simulates it, (3) sends the
 * estimate to /phone/pose, and (4) speaks the backend's instructions with Android Text-to-Speech. The 3D viewer in the
 * WebView shows the avatar at the position the backend reports.
 */
class MainActivity : AppCompatActivity(), SensorEventListener {

    private enum class Mode { IDLE, LIVE, DEMO }

    private val main = Handler(Looper.getMainLooper())
    private val net = Executors.newSingleThreadExecutor()

    private lateinit var tvStatus: TextView
    private lateinit var etServer: EditText
    private lateinit var etStep: EditText
    private lateinit var cbVoice: CheckBox
    private lateinit var spBuilding: Spinner
    private lateinit var spFloor: Spinner
    private lateinit var spStart: Spinner
    private lateinit var spCategory: Spinner
    private lateinit var spDest: Spinner
    private lateinit var spMode: Spinner
    private lateinit var webView: WebView

    private var api: ApiClient? = null
    private var building: BuildingInfo? = null
    private var places: List<Place> = emptyList()
    private var startList: List<Place> = emptyList()
    private var destLabels: List<String> = emptyList()
    private var destQueries: List<String> = emptyList()

    private var mode = Mode.IDLE
    private var polyline: List<PlacePoint> = emptyList()
    private var dr: DeadReckoning? = null
    private var demo: DemoWalker? = null
    private val stepDetector = AccelStepDetector()
    private val speech = SpeechPolicy()
    private var safety = SafetyAnnouncer()
    private val conn = ConnectionMonitor()
    private val floorAnn = FloorAnnouncer()
    private val headingFilter = HeadingFilter()
    private var azimuth = 0.0
    private var haveAzimuth = false
    private var routeId = 0L
    private var pendingFloor: Int? = null
    private var pendingPromptedAt = 0L
    private var lastCompassWarnAt = Long.MIN_VALUE / 2
    private var lastInstruction = ""
    private var lastState: NavState? = null
    private val pendingSpeech = ArrayList<Utterance>()
    private var ttsFailed = false

    private var tts: TextToSpeech? = null
    private var ttsReady = false

    private fun now(): Long = SystemClock.elapsedRealtime()

    @Volatile private var poseInFlight = false
    @Volatile private var latestPose: Pose? = null
    @Volatile private var latestSource = "phone"

    private val routeModes = listOf("auto", "accessible", "elevator", "stairs")

    private val pollRunnable = object : Runnable {
        override fun run() {
            if (mode != Mode.IDLE) {
                pollState()
                main.postDelayed(this, 1000L)
            }
        }
    }

    private val demoRunnable = object : Runnable {
        override fun run() {
            val walker = demo
            if (mode == Mode.DEMO && walker != null) {
                val pose = walker.advance(DEMO_TICK_S)
                sendPose(pose, "demo")
                if (!walker.finished) main.postDelayed(this, (DEMO_TICK_S * 1000).toLong())
            }
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        tvStatus = findViewById(R.id.tvStatus)
        etServer = findViewById(R.id.etServer)
        etStep = findViewById(R.id.etStep)
        cbVoice = findViewById(R.id.cbVoice)
        spBuilding = findViewById(R.id.spBuilding)
        spFloor = findViewById(R.id.spFloor)
        spStart = findViewById(R.id.spStart)
        spCategory = findViewById(R.id.spCategory)
        spDest = findViewById(R.id.spDest)
        spMode = findViewById(R.id.spMode)
        webView = findViewById(R.id.webView)
        webView.webViewClient = object : WebViewClient() {
            override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                if (request.isForMainFrame) {
                    announce("The 3D view could not be loaded. Navigation instructions still work.", false)
                }
            }
        }
        webView.settings.javaScriptEnabled = true
        webView.settings.domStorageEnabled = true

        etServer.setText(getPreferences(Context.MODE_PRIVATE).getString("server", ""))
        spMode.adapter = ArrayAdapter(this, android.R.layout.simple_spinner_dropdown_item, routeModes)
        spCategory.adapter = ArrayAdapter(
            this, android.R.layout.simple_spinner_dropdown_item, Categories.ALL.map { it.label },
        )
        spCategory.onItemSelectedListener = onSelected { fillDestinations() }
        spFloor.onItemSelectedListener = onSelected { fillStarts() }

        findViewById<Button>(R.id.btnConnect).setOnClickListener { connect() }
        findViewById<Button>(R.id.btnStartLive).setOnClickListener { startNavigation(false) }
        findViewById<Button>(R.id.btnStartDemo).setOnClickListener { startNavigation(true) }
        findViewById<Button>(R.id.btnAlign).setOnClickListener { alignHeading() }
        findViewById<Button>(R.id.btnStop).setOnClickListener { stopNavigation(true) }
        findViewById<Button>(R.id.btnFloorUp).setOnClickListener { changeFloor(+1) }
        findViewById<Button>(R.id.btnFloorDown).setOnClickListener { changeFloor(-1) }
        findViewById<Button>(R.id.btnConfirmFloor).setOnClickListener { confirmFloor() }
        findViewById<Button>(R.id.btnRepeat).setOnClickListener { repeatInstruction() }
        findViewById<Button>(R.id.btnWhere).setOnClickListener { whereAmI() }

        tts = TextToSpeech(this) { code ->
            if (code == TextToSpeech.SUCCESS) {
                val r = tts?.setLanguage(Locale.getDefault())
                if (r == TextToSpeech.LANG_MISSING_DATA || r == TextToSpeech.LANG_NOT_SUPPORTED) tts?.setLanguage(Locale.US)
                ttsReady = true
                val queued = ArrayList(pendingSpeech)
                pendingSpeech.clear()
                queued.forEach { speak(it) }
            } else {
                ttsFailed = true
                status("Speech is not available on this phone. Install a text-to-speech engine in Android settings. Instructions are shown on screen only.")
            }
        }
        status("Enter the server address (the PC running navigation.py) and tap Connect.")
    }

    override fun onDestroy() {
        stopNavigation(false)
        tts?.shutdown()
        net.shutdownNow()
        super.onDestroy()
    }

    // ------------------------------------------------------------------ connection and selection
    private fun connect() {
        val base = Urls.normalizeBase(etServer.text.toString())
        if (base == null) {
            announce("That is not a valid server address.", true)
            return
        }
        getPreferences(Context.MODE_PRIVATE).edit().putString("server", etServer.text.toString().trim()).apply()
        val client = ApiClient(base)
        status("Connecting to $base ...")
        net.execute {
            try {
                client.get(Urls.health(base))
                val b = Parsers.buildings(client.get(Urls.buildings(base)))
                val p = Parsers.places(client.get(Urls.places(base)))
                val sensor = try { Parsers.state(client.get(Urls.state(base))).sensorStatus } catch (e: Exception) { "unknown" }
                main.post {
                    api = client
                    building = b.firstOrNull()
                    places = p
                    spBuilding.adapter = ArrayAdapter(
                        this, android.R.layout.simple_spinner_dropdown_item, b.map { it.name },
                    )
                    spFloor.adapter = ArrayAdapter(
                        this, android.R.layout.simple_spinner_dropdown_item,
                        (building?.floors ?: emptyList()).map { it.label },
                    )
                    fillStarts()
                    fillDestinations()
                    webView.loadUrl(Urls.viewer(base))
                    announce(
                        "Connected to ${building?.name ?: base}. Obstacle sensor: ${sensorWords(sensor)}. " +
                            "Choose where you are and where to go.", false,
                    )
                }
            } catch (e: Exception) {
                main.post {
                    announce("Could not reach the server at $base. Check the address and that the computer is on the same Wi-Fi.", true)
                }
            }
        }
    }

    private fun selectedFloorIndex(): Int =
        building?.floors?.getOrNull(spFloor.selectedItemPosition)?.index ?: 0

    private fun fillStarts() {
        val floor = selectedFloorIndex()
        startList = places.filter { it.floor == floor && it.type != "stairwell" && it.type != "elevator" }
        spStart.adapter = ArrayAdapter(
            this, android.R.layout.simple_spinner_dropdown_item, startList.map { it.name },
        )
    }

    private fun fillDestinations() {
        val cat = Categories.ALL[spCategory.selectedItemPosition.coerceAtLeast(0)]
        val labels = ArrayList<String>()
        val queries = ArrayList<String>()
        if (cat.nearestLabel != null && cat.nearestQuery != null) {
            labels.add(cat.nearestLabel)
            queries.add(cat.nearestQuery)
        }
        for (p in Categories.placesFor(cat, places)) {
            labels.add("${p.name} (Floor ${p.floor + 1})")
            queries.add(p.id)
        }
        destLabels = labels
        destQueries = queries
        spDest.adapter = ArrayAdapter(this, android.R.layout.simple_spinner_dropdown_item, labels)
    }

    private fun onSelected(action: () -> Unit) = object : AdapterView.OnItemSelectedListener {
        override fun onItemSelected(parent: AdapterView<*>?, view: android.view.View?, position: Int, id: Long) = action()
        override fun onNothingSelected(parent: AdapterView<*>?) {}
    }

    // ------------------------------------------------------------------ navigation
    private fun startNavigation(useDemo: Boolean) {
        val client = api
        if (client == null) {
            announce("Connect to the server first.", true)
            return
        }
        val start = startList.getOrNull(spStart.selectedItemPosition)
        val dest = destQueries.getOrNull(spDest.selectedItemPosition)
        if (start == null || dest == null) {
            announce("Choose a starting location and a destination.", true)
            return
        }
        val via = routeModes[spMode.selectedItemPosition.coerceAtLeast(0)]
        val stepLen = etStep.text.toString().toDoubleOrNull()?.takeIf { it in 0.3..1.2 } ?: 0.70
        stopNavigation(false)
        status("Starting ...")
        net.execute {
            try {
                val before = Parsers.state(client.get(Urls.state(client.base)))
                client.get(Urls.position(client.base, start.id))
                client.get(Urls.start(client.base, dest, via, start.id))
                val route = Parsers.polyline(client.get(Urls.navigation(client.base)))
                val s = Parsers.state(client.get(Urls.state(client.base)))
                main.post {
                    speech.begin(before.msgId)
                    safety = SafetyAnnouncer(demo = useDemo)
                    floorAnn.onFloor(s.floor, s.floorLabel)
                    headingFilter.reset()
                    routeId = s.routeId
                    pendingFloor = null
                    polyline = route
                    if (useDemo) {
                        demo = DemoWalker(route)
                        mode = Mode.DEMO
                        announce("Demonstration started. Simulated walking, no sensors are used.", false)
                        main.post(demoRunnable)
                    } else {
                        dr = DeadReckoning(s.x, s.y, s.floor, stepLen)
                        mode = Mode.LIVE
                        registerSensors()
                        announce("Hold the phone upright, face along the first part of the route, then press Align heading.", false)
                    }
                    main.post(pollRunnable)
                    handleState(s)
                }
            } catch (e: ApiException) {
                main.post { announce("Cannot start navigation. The server said: ${e.body}", true) }
            } catch (e: Exception) {
                main.post { announce("Cannot start navigation: ${e.message}", true) }
            }
        }
    }

    private fun stopNavigation(tellServer: Boolean) {
        val wasActive = mode != Mode.IDLE
        mode = Mode.IDLE
        main.removeCallbacks(pollRunnable)
        main.removeCallbacks(demoRunnable)
        unregisterSensors()
        dr = null
        demo = null
        pendingFloor = null
        val client = api
        if (tellServer && wasActive && client != null) {
            net.execute { try { client.get(Urls.stop(client.base)) } catch (e: Exception) { /* ignore */ } }
            announce("Navigation stopped.", false)
        }
    }

    private fun alignHeading() {
        val d = dr
        if (mode != Mode.LIVE || d == null) {
            announce("Alignment is only needed when walking with the phone sensors.", false)
            return
        }
        if (!haveAzimuth) {
            announce("No compass reading yet. This phone may not have a rotation sensor. Use demonstration mode.", true)
            return
        }
        val routeHeading = HeadingMath.initialRouteHeadingDeg(polyline)
        if (routeHeading == null) {
            announce("The route has no walking segment to align with.", true)
            return
        }
        d.align(routeHeading, azimuth)
        announce("Aligned. Start walking.", false)
    }

    private fun changeFloor(delta: Int) {
        val d = dr
        val floors = building?.floors?.map { it.index } ?: return
        if (mode != Mode.LIVE || d == null) {
            announce("Floor buttons are only used while walking with the phone sensors.", false)
            return
        }
        val target = d.floor + delta
        if (target !in floors) {
            announce("There is no floor in that direction.", false)
            return
        }
        applyFloor(d, target)
    }

    private fun confirmFloor() {
        val d = dr
        val target = pendingFloor
        if (mode != Mode.LIVE || d == null) {
            announce("Floor confirmation is only used while walking with the phone sensors.", false)
            return
        }
        if (target == null) {
            announce("No floor change is expected at your position.", false)
            return
        }
        applyFloor(d, target)
    }

    private fun applyFloor(d: DeadReckoning, target: Int) {
        d.setFloor(target)
        pendingFloor = null
        sendPose(Pose(d.x, d.y, d.floor, 0.0), "floor-confirm")
    }

    private fun repeatInstruction() {
        if (lastInstruction.isEmpty()) announce("There is no instruction yet.", false)
        else announce(lastInstruction, false)
    }

    private fun whereAmI() {
        val s = lastState
        if (s == null || mode == Mode.IDLE) {
            announce("Navigation is not running.", false)
            return
        }
        val sensor = when (s.pathClear) {
            false -> "An obstacle is detected."
            true -> "The obstacle sensor reports nothing close."
            null -> "The obstacle sensor is not available, so the path ahead is unknown."
        }
        val where = if (s.location.isNotEmpty()) "near ${s.location}" else "on the route"
        announce("You are on ${s.floorLabel}, $where. The route is ${s.percent.toInt()} percent done. ${s.currentStep}. $sensor", false)
    }

    // ------------------------------------------------------------------ poses and state
    private fun sendPose(pose: Pose, source: String) {
        val client = api ?: return
        latestPose = pose
        latestSource = source
        if (poseInFlight) return
        poseInFlight = true
        net.execute {
            try {
                while (true) {
                    val p = latestPose ?: break
                    latestPose = null
                    val answer = client.get(Urls.pose(client.base, p, latestSource))
                    val s = Parsers.state(answer)
                    main.post {
                        speakAll(conn.onSuccess())
                        handleState(s)
                    }
                    if (latestPose == null) break
                }
            } catch (e: Exception) {
                main.post { onNetworkFailure("Position not delivered", e) }
            } finally {
                poseInFlight = false
            }
        }
    }

    private fun pollState() {
        val client = api ?: return
        net.execute {
            try {
                val s = Parsers.state(client.get(Urls.state(client.base)))
                main.post {
                    speakAll(conn.onSuccess())
                    handleState(s)
                }
            } catch (e: Exception) {
                main.post { onNetworkFailure("Connection problem", e) }
            }
        }
    }

    private fun onNetworkFailure(what: String, e: Exception) {
        if (mode == Mode.IDLE) return
        status("$what: ${e.message}")
        speakAll(conn.onFailure(now()))
    }

    private fun refreshRoute() {
        val client = api ?: return
        net.execute {
            try {
                val route = Parsers.polyline(client.get(Urls.navigation(client.base)))
                main.post { if (mode != Mode.IDLE && route.isNotEmpty()) polyline = route }
            } catch (e: Exception) {
                // the next state update will try again through the route id check
                main.post { routeId = 0L }
            }
        }
    }

    private fun handleState(s: NavState) {
        if (mode == Mode.IDLE) return
        lastState = s
        val t = now()
        speakAll(speech.onState(s.msgId, s.message, s.pathClear))
        speakAll(safety.onState(t, s.pathClear, s.alert))
        floorAnn.onFloor(s.floor, s.floorLabel)?.let { speak(it) }
        if (s.message.isNotEmpty()) lastInstruction = s.message

        if (s.routeId != 0L && s.routeId != routeId) {      // the backend recalculated: fetch the new route
            routeId = s.routeId
            refreshRoute()
        }

        val d = dr
        if (mode == Mode.LIVE && d != null) {
            if (s.floor != d.floor) d.moveTo(s.x, s.y, s.floor) else d.correctToRoute(s.x, s.y, s.floor)
            if (d.aligned && haveAzimuth) {
                HeadingMath.segmentHeadingAt(polyline, s.x, s.y, s.floor)?.let { d.nudgeHeading(it, azimuth) }
            }
            val target = FloorGuide.pendingFloor(polyline, s.x, s.y, s.floor)
            val label = building?.floors?.firstOrNull { it.index == target }?.label
            if (target != null && label != null) {
                if (target != pendingFloor || t - pendingPromptedAt > FLOOR_PROMPT_REPEAT_MS) {
                    speak(Utterance(FloorGuide.prompt(label), false))
                    pendingPromptedAt = t
                }
                pendingFloor = target
            } else {
                pendingFloor = null
            }
        }

        val src = if (mode == Mode.DEMO) "DEMO" else "Phone sensors"
        val warn = if (safety.unsafeNow()) "\nWARNING: ${if (s.pathClear == false) "obstacle detected" else "path ahead unknown (no obstacle sensor)"}" else ""
        status("$src | ${s.floorLabel} | ${s.percent.toInt()}%\n${s.message}$warn")
        if (s.navState == "arrived") stopNavigation(false)
    }

    private fun speakAll(list: List<Utterance>) = list.forEach { speak(it) }

    /** Show on screen and speak. */
    private fun announce(text: String, urgent: Boolean) {
        status(text)
        speak(Utterance(text, urgent))
    }

    private fun speak(u: Utterance) {
        if (u.urgent) buzz()
        if (!cbVoice.isChecked) return
        if (ttsFailed) return
        if (!ttsReady) {
            pendingSpeech.add(u)
            return
        }
        tts?.speak(
            u.text,
            if (u.urgent) TextToSpeech.QUEUE_FLUSH else TextToSpeech.QUEUE_ADD,
            null,
            "nav-${System.nanoTime()}",
        )
    }

    @Suppress("DEPRECATION")
    private fun buzz() {
        try {
            val v = getSystemService(Context.VIBRATOR_SERVICE) as? Vibrator
            v?.vibrate(VibrationEffect.createOneShot(300, VibrationEffect.DEFAULT_AMPLITUDE))
        } catch (e: Exception) {
            // vibration is a bonus; speech and text still work
        }
    }

    private fun sensorWords(status: String) = when (status) {
        "ok" -> "connected"
        "stale" -> "not responding"
        "no_sensor" -> "not connected"
        else -> "unknown"
    }

    private fun status(text: String) {
        tvStatus.text = text
    }

    // ------------------------------------------------------------------ hardware keys (no need to look at the screen)
    override fun onKeyDown(keyCode: Int, event: KeyEvent?): Boolean {
        if (mode != Mode.IDLE) {
            when (keyCode) {
                KeyEvent.KEYCODE_VOLUME_UP -> { repeatInstruction(); return true }
                KeyEvent.KEYCODE_VOLUME_DOWN -> {
                    if (pendingFloor != null) confirmFloor() else whereAmI()
                    return true
                }
            }
        }
        return super.onKeyDown(keyCode, event)
    }

    // ------------------------------------------------------------------ sensors (live mode)
    private fun registerSensors() {
        val sm = getSystemService(Context.SENSOR_SERVICE) as SensorManager
        haveAzimuth = false
        sm.getDefaultSensor(Sensor.TYPE_ROTATION_VECTOR)?.let {
            sm.registerListener(this, it, SensorManager.SENSOR_DELAY_GAME)
        }
        sm.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)?.let {
            sm.registerListener(this, it, SensorManager.SENSOR_DELAY_GAME)
        }
    }

    private fun unregisterSensors() {
        val sm = getSystemService(Context.SENSOR_SERVICE) as SensorManager
        sm.unregisterListener(this)
    }

    override fun onSensorChanged(event: SensorEvent) {
        when (event.sensor.type) {
            Sensor.TYPE_ROTATION_VECTOR -> {
                val r = FloatArray(9)
                SensorManager.getRotationMatrixFromVector(r, event.values)
                azimuth = headingFilter.update(HeadingMath.azimuthDeg(r))
                haveAzimuth = true
            }
            Sensor.TYPE_ACCELEROMETER -> {
                val t = event.timestamp / 1_000_000L
                val step = stepDetector.onSample(
                    t, event.values[0].toDouble(), event.values[1].toDouble(), event.values[2].toDouble(),
                )
                val d = dr
                if (step && mode == Mode.LIVE && d != null && d.aligned && haveAzimuth) {
                    sendPose(d.onStep(azimuth), "pdr")
                }
            }
        }
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {
        if (sensor?.type == Sensor.TYPE_ROTATION_VECTOR && mode == Mode.LIVE &&
            accuracy <= SensorManager.SENSOR_STATUS_ACCURACY_LOW && now() - lastCompassWarnAt > 60_000L
        ) {
            lastCompassWarnAt = now()
            announce("The compass needs calibration. Move the phone in a figure eight, then press Align heading again.", false)
        }
    }

    companion object {
        private const val DEMO_TICK_S = 0.5
        private const val FLOOR_PROMPT_REPEAT_MS = 20_000L
    }
}
