# Indoor Navigation System with Embedded Systems

Indoor navigation for visually impaired people: a multi-floor building graph, Dijkstra/A* routing (stairs, elevator and accessible modes), obstacle-aware guidance, a Flask backend, a 3D building viewer, and a cane built around an ultrasonic sensor with an LCD and buzzer.

## What is in this repository

| Part | Files | Notes |
| --- | --- | --- |
| Navigation engine | `nav_engine.py`, `building_sample.json`, `tools/generate_sample_building.py` | Python is the navigation brain |
| Session and sensor safety | `nav_session.py`, `sensor.py` | Strict by default: no movement without a fresh valid reading |
| Cane display text | `device_display.py` | Turns state into 2x16 LCD text and a beep code |
| Web API | `navigation.py` | Port 5000; see the docstring for every endpoint |
| 3D viewer | `viewer/` | Open `http://<server>:5000/viewer/` |
| ESP32 + Wokwi | `wokwi/` | Firmware, circuit, serial bridge, see `wokwi/README.md` |
| Android phone app | `android/` | Kotlin app: pick start/destination, walk with phone sensors or run the demo, spoken guidance. See `android/README.md` |
| Localization notes | `docs/BLE_LOCALIZATION.md` | BLE/other options: investigation only, nothing implemented |
| Original hardware (preserved) | `Indoor Navigation.pdsprj`, `navigation_cane.hex`, `uart_test.hex`, `bridge.py`, `navigation_legacy.py` | AT89C51 + Proteus, unchanged |

Not in this repository: the old phone page (`index.html`). Camera/ARCore tracking and BLE beacons are **not** implemented.

## Run it

```powershell
python -m pip install flask
python navigation.py          # http://localhost:5000/viewer/
```

Strict sensor mode is on, so nothing moves until readings arrive. Send one by hand: `http://localhost:5000/obstacle/300` (repeat at least every 5 s), or connect the cane (see `wokwi/README.md`).

| Setting | Meaning |
| --- | --- |
| `NAV_SENSOR_TIMEOUT` | Seconds before a silent sensor counts as stale (default 5) |
| `NAV_SENSOR_REQUIRED=0` | Turn strict mode off (development/testing only) |
| `NAV_DEVICE_TOKEN` | If set, `/obstacle` and `/device*` need header `X-Device-Token` |
| `NAV_SPEED`, `NAV_PORT`, `NAV_BUILDING` | Simulation speed, port, building file |

## Hardware paths

- **Original Proteus/AT89C51:** `bridge.py` reads the COM port and calls `/obstacle/<cm>`. Works with the new backend unchanged (the old backend is kept as `navigation_legacy.py`).
- **ESP32, Wokwi for VS Code:** serial over RFC2217 with `wokwi/bridge.py`.
- **ESP32, Wokwi in the browser:** needs the Private IoT Gateway (paid) or a public HTTPS backend. Not tested live. Details in `wokwi/README.md`.

## Tests

```powershell
python -m pip install flask requests
python -m unittest test_nav_engine test_nav_server test_nav_sensor test_nav_device test_integration test_nav_phone test_android_contract
python wokwi/test_bridge.py
```

GitHub Actions runs these (plus `android-build.yml`: Kotlin unit tests and the debug APK), checks both backends start, and compiles the ESP32 firmware (serial and WiFi variants). Automated tests use a Python stand-in for the cane; a live Wokwi run and physical hardware are manual tests that have **not** been performed.


## Status: implemented, simulated, still needing physical tests

| Area | Implemented and automatically tested | Simulated only | Needs physical testing (NOT done) |
| --- | --- | --- | --- |
| Routing, multi-floor, 3D viewer | Python tests, headless-browser state check | | Looking at it on a phone screen |
| Obstacle safety (strict) | Backend tests: missing/stale/invalid never "clear"; Kotlin tests: app never says clear | Python stand-in for the cane | Real HC-SR04 + ESP32, live Wokwi, WiFi mode on real hardware |
| Android app | Compiles, unit tests and APK build in CI | Demo mode (simulated walker) | Install and run on a real phone, TTS voices, vibration, TalkBack |
| Phone positioning | Maths unit-tested with synthetic data | | Step counting accuracy, compass drift, floor confirmation while really walking |
| BLE / camera tracking | | | Not implemented |

The project is **not** end-to-end verified: no physical phone or hardware test has been done.
