# ESP32 Wokwi migration

This is an additional simulation target. The original AT89C51/Proteus project, HEX files, Python backend, and root `bridge.py` remain unchanged.

## Hardware

- ESP32 DevKit V1
- HC-SR04 ultrasonic distance sensor
- 16x2 LCD (4-bit interface)
- Buzzer

| Function | ESP32 GPIO |
| --- | ---: |
| HC-SR04 TRIG / ECHO | 5 / 18 |
| LCD RS / E / D4-D7 | 22 / 23 / 19 / 21 / 16 / 17 |
| Buzzer | 25 |
| UART0 | 9600 baud |

**Physical hardware warning:** HC-SR04 ECHO can output 5V. ESP32 GPIO is not 5V tolerant. Use a voltage divider or level shifter before connecting a real sensor to GPIO18.

## Build

From the repository root:

```powershell
cd wokwi
python -m pip install platformio
pio run
```

Wokwi CLI runtime simulation requires a Wokwi CI token in `WOKWI_CLI_TOKEN`. Never commit the token. GitHub Actions validates the diagram JSON and compiles the firmware.

## Connect Wokwi to the Python backend

The `rfc2217ServerPort = 4000` setting in `wokwi.toml` exposes UART0 through Wokwi for VS Code. Open the `wokwi` folder as the VS Code workspace (or use **Wokwi: Select Config File** and choose `wokwi/wokwi.toml`). Open `diagram.json` and start the Wokwi simulator. Keep the simulator tab visible so it continues running.

In a terminal at the repository root, start the existing Flask backend:

```powershell
python navigation.py
```

In another terminal at the repository root, install the adapter dependencies and start the dedicated Wokwi bridge:

```powershell
python -m pip install pyserial requests
python wokwi/bridge.py
```

The adapter reads numeric distance lines from `rfc2217://localhost:4000` at 9600 baud and forwards changed values to the existing `/obstacle/<cm>` endpoint. It ignores non-numeric output and retries if the simulator or server is temporarily unavailable.

For the original Proteus/AT89C51 hardware on a Windows COM port, continue using the unchanged root `bridge.py`. The Wokwi adapter is separate so the original workflow remains intact.

## Firmware behavior and scope

The ESP32 samples the ultrasonic sensor every 300 ms, displays distance and warning text, and outputs one integer distance per line. Below 50 cm it displays STOP and sounds the buzzer; below 100 cm it displays caution.

This adds an ESP32 sensor/controller simulation and serial adapter. It does not replace the route graph, navigation algorithms, or mobile application. End-to-end serial integration still requires a live Wokwi VS Code simulation on the local computer.
