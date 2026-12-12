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

## Browser-based Wokwi and local Flask

The browser simulator's public Wi-Fi gateway can reach internet services but cannot reach your computer's localhost. Wokwi documents `host.wokwi.internal` for reaching a local service when the Private IoT Gateway is enabled; that gateway is a paid feature. The current firmware does not yet implement this Wi-Fi HTTP transport, and browser-to-Flask integration is not claimed as tested. See the official guide: https://docs.wokwi.com/guides/esp32-wifi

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
