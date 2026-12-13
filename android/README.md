# Android app: phone-controlled 3D indoor navigation demo

A Kotlin app that talks to the existing Python backend (`navigation.py`). The backend still does all routing. The app:

1. lets you pick building, floor, start, destination type (toilets, classrooms, library, exits, offices, labs) and destination;
2. estimates your position and sends it to the backend (`/phone/pose`);
3. shows the existing 3D viewer (`/viewer/?embed=1`) in a WebView, so the avatar moves where the backend says you are;
4. speaks the instructions with Android Text-to-Speech.

## Two positioning modes

| Mode | What it does | Status |
| --- | --- | --- |
| **DEMO** | A simulated walker follows the route (1.2 m/s, 3 s pause on stairs/lifts). No sensors, no beacons. | Logic unit-tested; not yet run on a phone |
| **Phone sensors** | Step detection from the accelerometer + compass heading from the rotation-vector sensor (pedestrian dead reckoning). | **Accuracy NOT measured.** Not yet run on a phone |

Not implemented: camera or ARCore tracking, BLE beacons, a real floor sensor (you tap "I am one floor up/down" yourself). Only one building exists (the sample building).

## Run the demo on your Android phone

1. **PC:** `python navigation.py` (Windows: allow Python through the firewall on private networks).
2. **Network:** put the PC and phone on the same Wi-Fi (or the PC's mobile hotspot). Find the PC address with `ipconfig` (IPv4).
3. **Install the app:** open the GitHub pull request, then *Actions* then *Android app*, and download the artifact `indoor-navigation-debug-apk`. Unzip it, copy `app-debug.apk` to the phone, open it and allow "install unknown apps". (Or build it with Android Studio: open the `android/` folder, Run.)
4. **App:** type the PC address (for example `192.168.1.20`; port 5000 is added automatically), tap **Connect**. The 3D building appears.
5. Pick the floor and start, a destination type and destination.
6. **Demo:** tap **Start DEMO**. The avatar walks the route and the phone speaks each instruction.
7. **Live walking:** tap **Start walking**, face along the first part of the route (the app says so), tap **Align heading**, then walk. Hold the phone upright or flat in front of you. At stairs or lifts, walk, then tap "I am one floor up/down" on arrival.

## Safety notes

- The cane's strict obstacle-sensor rules are unchanged. A real person cannot be stopped by software, so with no sensor the app announces "Obstacle sensor not responding: path unknown" instead of saying the path is clear.
- The phone endpoints have no login: use a private network only.
- Dead reckoning drifts; the backend snaps it to the route and reroutes after 3 off-route updates. Real indoor accuracy has not been tested.

## Tests

- Kotlin JVM unit tests (`android/app/src/test`): heading maths, dead reckoning, step detector (synthetic data only), demo walker, speech policy, URL building, JSON parsing of fixtures captured from the real backend. Run in CI: `cd android && ./gradlew testDebugUnitTest`.
- `test_android_contract.py` checks those fixtures still match the live backend.
- `test_nav_phone.py` tests the backend's phone endpoints.
- The Kotlin code could not be compiled in the authoring sandbox (no Gradle downloads); CI is the first compile.
