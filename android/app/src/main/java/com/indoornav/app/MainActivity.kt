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
import android.speech.tts.TextToSpeech
import android.view.WindowManager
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
    private var azimuth = 0.0
    private var haveAzimuth = false

    private var tts: TextToSpeech? = null
    private var ttsReady = false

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
        webView.webViewClient = WebViewClient()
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

        tts = TextToSpeech(this) { status ->
            if (status == TextToSpeech.SUCCESS) {
                tts?.language = Locale.getDefault()
                ttsReady = true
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
            status("That is not a valid server address.")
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
                    status("Connected to ${building?.name ?: base}. Choose where you are and where to go.")
                }
            } catch (e: Exception) {
                main.post { status("Cannot reach $base: ${e.message}") }
            }
        }
    }

    private fun selectedFloorIndex(): Int =
        building?.floors?.getOrNull(spFloor.selectedItemPosition)?.index ?: 0

    private fun fillStarts() {
        val floor = selectedFloorIndex()
        startList = places.filter { it.floor == floor && it.type != "stairwell" }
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
            status("Connect to the server first.")
            return
        }
        val start = startList.getOrNull(spStart.selectedItemPosition)
        val dest = destQueries.getOrNull(spDest.selectedItemPosition)
        if (start == null || dest == null) {
            status("Choose a starting location and a destination.")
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
                    polyline = route
                    if (useDemo) {
                        demo = DemoWalker(route)
                        mode = Mode.DEMO
                        status("DEMO: simulated walking along the route. No sensors are used.")
                        main.post(demoRunnable)
                    } else {
                        dr = DeadReckoning(s.x, s.y, s.floor, stepLen)
                        mode = Mode.LIVE
                        registerSensors()
                        status("Hold the phone upright, face along the first part of the route, then tap Align heading.")
                    }
                    main.post(pollRunnable)
                    handleState(s)
                }
            } catch (e: ApiException) {
                main.post { status("Cannot start: ${e.body}") }
            } catch (e: Exception) {
                main.post { status("Cannot start: ${e.message}") }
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
        val client = api
        if (tellServer && wasActive && client != null) {
            net.execute { try { client.get(Urls.stop(client.base)) } catch (e: Exception) { /* ignore */ } }
            status("Stopped.")
        }
    }

    private fun alignHeading() {
        val d = dr
        if (mode != Mode.LIVE || d == null) {
            status("Alignment is only needed when walking with the phone sensors.")
            return
        }
        if (!haveAzimuth) {
            status("No compass reading yet. This phone may not have a rotation sensor. Use DEMO mode.")
            return
        }
        val routeHeading = HeadingMath.initialRouteHeadingDeg(polyline)
        if (routeHeading == null) {
            status("The route has no walking segment to align with.")
            return
        }
        d.align(routeHeading, azimuth)
        status("Aligned. Start walking. Step length ${"%.2f".format(Locale.US, d.stepLengthM)} m.")
    }

    private fun changeFloor(delta: Int) {
        val d = dr
        val floors = building?.floors?.map { it.index } ?: return
        if (mode != Mode.LIVE || d == null) {
            Toast.makeText(this, "Only used while walking with the sensors.", Toast.LENGTH_SHORT).show()
            return
        }
        val target = d.floor + delta
        if (target !in floors) return
        d.setFloor(target)
        sendPose(Pose(d.x, d.y, d.floor, 0.0), "floor-confirm")
        status("You said you are on Floor ${target + 1}.")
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
                    main.post { handleState(s) }
                    if (latestPose == null) break
                }
            } catch (e: Exception) {
                main.post { status("Position not delivered: ${e.message}") }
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
                main.post { handleState(s) }
            } catch (e: Exception) {
                main.post { status("Connection lost: ${e.message}") }
            }
        }
    }

    private fun handleState(s: NavState) {
        if (mode == Mode.IDLE) return
        for (u in speech.onState(s.msgId, s.message, s.alert)) speak(u)
        val src = if (mode == Mode.DEMO) "DEMO" else "Phone sensors"
        val alert = if (s.alert.isNotEmpty()) "\n! ${s.alert}" else ""
        status("$src | ${s.floorLabel} | ${s.percent.toInt()}%\n${s.message}$alert")
        if (s.navState == "arrived") stopNavigation(false)
    }

    private fun speak(u: Utterance) {
        if (!cbVoice.isChecked || !ttsReady) return
        tts?.speak(
            u.text,
            if (u.urgent) TextToSpeech.QUEUE_FLUSH else TextToSpeech.QUEUE_ADD,
            null,
            "nav-${System.nanoTime()}",
        )
    }

    private fun status(text: String) {
        tvStatus.text = text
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
                azimuth = HeadingMath.azimuthDeg(r)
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

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {}

    companion object {
        private const val DEMO_TICK_S = 0.5
    }
}
