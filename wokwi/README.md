# ESP32 Wokwi migration

This is an additional simulation target. The original AT89C51/Proteus project, HEX files, Python backend, and root `bridge.py` remain unchanged.

## Hardware

- ESP32 DevKit V1
- HC-SR04 ultrasonic distance sensor
- 16x2 LCD in I2C mode (address `0x27`)
- Buzzer

| Function | ESP32 GPIO |
| --- | ---: |
| HC-SR04 TRIG / ECHO | 5 / 18 |
| LCD SDA / SCL | 21 / 22 |
| Buzzer | 25 |
| UART0 | 9600 baud |

The I2C LCD wiring matches the browser Wokwi setup previously confirmed by the project owner. The diagram uses the I2C LCD mode rather than the earlier 4-bit parallel wiring.

**Physical hardware warning:** HC-SR04 ECHO can output 5V. ESP32 GPIO is not 5V tolerant. Use a voltage divider or level shifter before connecting a real sensor to GPIO18.

## Build

From the repository root:

```powershell
cd wokwi
python -m pip install platformio
pio run
```

GitHub Actions validates the diagram JSON, Python bridge tests, and ESP32 firmware build. A successful compile does not prove live simulator or hardware integration.

## Connect Wokwi for VS Code to the Python backend

The `rfc2217ServerPort = 4000` setting in `wokwi.toml` exposes UART0 through Wokwi for VS Code. This workflow is for the VS Code simulator, not the browser-only simulator.

Start the Flask backend from the repository root:

```powershell
python navigation.py
```

In another terminal, install the adapter dependencies and start the dedicated Wokwi bridge:

```powershell
python -m pip install pyserial requests
python wokwi/bridge.py
```

The adapter reads lines from `rfc2217://localhost:4000` at 9600 baud and forwards valid distances (1-400 cm) to `/obstacle/<cm>`. It sends a heartbeat every 2 seconds while the value remains unchanged. Failed HTTP requests are not counted as delivered.

**Sensor errors:** the firmware displays a warning, beeps, and prints `ERR`. The serial adapter ignores invalid lines. With the strict navigation backend, the last valid reading therefore becomes stale after the configured sensor timeout (5 seconds by default), and navigation stops. This is timeout-based fail-safe behavior, not an immediate error notification.

## Browser-based Wokwi (wokwi.com) and the Flask backend

The browser simulator is **not** Wokwi for VS Code. The RFC2217 port and `wokwi/bridge.py` above do **not** work with it, and `localhost` is not reachable from it. The public Wi-Fi gateway (`Wokwi-GUEST`) can only reach internet services. Two routes are possible; **neither has been tested end to end in a live Wokwi session** (see "What is tested" below).

| Route | What you need | Notes |
| --- | --- | --- |
| A. Private IoT Gateway | A Wokwi plan that includes the Private Gateway (paid), the `wokwigw` program running on your PC, Flask running on that PC | The ESP32 reaches your PC as `http://host.wokwi.internal:5000`. Plain HTTP stays on your machine. Docs: https://docs.wokwi.com/guides/esp32-wifi |
| B. Public HTTPS backend | The backend deployed somewhere with a valid HTTPS certificate, `NAV_DEVICE_TOKEN` set, and the server's root CA compiled into the firmware (`NAV_ROOT_CA`) | The firmware refuses `https://` URLs without a CA (no insecure TLS). Do not expose the backend without the token. |

### WiFi firmware (`esp32dev_wifi` environment)

`-DNAV_USE_WIFI=1` makes the ESP32 call, about twice a second:

1. `GET <server>/obstacle/<cm>` for every **valid** measurement. A failed measurement (`ERR`) is never sent, so the backend's sensor-freshness check stops the person after the timeout.
2. `GET <server>/device/text`, four plain lines: LCD line 1, LCD line 2, beep code, message id.

Local rules in the firmware always win: under 50 cm it shows `STOP! Obstacle` and sounds the alarm; a failed measurement shows `Sensor error!`; if no instruction arrived for 5 s it shows `NO NAV LINK` and plays no turn beeps. The network runs in its own task so a dead network cannot delay these warnings.

Beep codes: `left` (one beep), `right` (two), `arrive` (rising three), `warn`, `emergency` (repeat while the state lasts).

### Secrets

Never commit a token. Set `NAV_DEVICE_TOKEN` in the backend's environment and give the same value to the firmware **at build time**:

```powershell
$env:NAV_DEVICE_TOKEN = "choose-a-long-random-value"
python navigation.py                      # backend reads NAV_DEVICE_TOKEN
pio run -d wokwi -e esp32dev_wifi         # firmware gets it from the same variable
```

In the browser editor, put the value only in a **private** Wokwi project; anyone who can open a shared project can read it. When the token is set, the backend answers `401` to `/obstacle` and `/device*` without the `X-Device-Token` header. If it is not set, those endpoints stay open as before (the original Proteus bridge sends no token), so only use that on a trusted network.

### Using the browser editor

Create an ESP32 project at wokwi.com, import `diagram.json`, paste `src/main.cpp` as `sketch.ino`, add `#define NAV_USE_WIFI 1` (and optionally `#define NAV_SERVER_URL "..."`, `#define NAV_DEVICE_TOKEN "..."`) above the first `#include`, and put `LiquidCrystal I2C` in `libraries.txt`.

### What is tested

| Item | Status |
| --- | --- |
| Both firmware environments compile (`esp32dev`, `esp32dev_wifi`) | GitHub Actions |
| `/obstacle`, `/device`, `/device/text`, token, strict sensor safety over real HTTP, with a Python stand-in for the cane (`test_integration.py`) | automated, passes |
| Wokwi serial bridge into the live backend | automated, passes (Python only) |
| The compiled firmware talking to the backend inside a live Wokwi simulation | **not tested** |
| Private Gateway or public HTTPS route | **not tested** |
| Physical ESP32, real HC-SR04, real LCD and buzzer | **not tested** |

## Tests

```powershell
python -m py_compile wokwi/bridge.py
python wokwi/test_bridge.py
```

These run without a serial port, Wokwi or Flask. GitHub Actions runs them and also compiles the firmware.

For the original Proteus/AT89C51 hardware on a Windows COM port, continue using the unchanged root `bridge.py`. The Wokwi adapter is separate so the original workflow remains intact.

## Firmware behavior and scope

The ESP32 samples the ultrasonic sensor every 300 ms, displays distance and warning text, and outputs one integer distance per line (or `ERR` for an invalid measurement). Below 50 cm it displays STOP and sounds the buzzer; below 100 cm it displays caution.

This adds an ESP32 sensor/controller simulation and serial adapter. It does not replace the route graph, navigation algorithms, or mobile application. Live Wokwi simulation, serial forwarding, and physical hardware remain separate integration tests.

## Sensor safety (strict by default)

`navigation.py` requires a fresh valid sensor reading before anyone moves. With no reading, or readings stopped for longer than `NAV_SENSOR_TIMEOUT` (5 s by default), the simulated person stops; it resumes only after a fresh valid reading. `ERR` and invalid values never count as a clear path. `NAV_SENSOR_REQUIRED=0` turns strict mode off for development and testing only.
