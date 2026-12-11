# ESP32 Wokwi migration

This is a new simulation target. The original AT89C51/Proteus project and its HEX files remain unchanged.

## Hardware

- ESP32 DevKitC V4
- HC-SR04 ultrasonic distance sensor
- 16x2 LCD (4-bit parallel interface)
- Buzzer

## Pin mapping

| Function | ESP32 GPIO |
| --- | ---: |
| HC-SR04 TRIG | 5 |
| HC-SR04 ECHO | 18 |
| LCD RS / E / D4-D7 | 22 / 23 / 19 / 21 / 16 / 17 |
| Buzzer | 25 |
| Serial | UART0, 9600 baud |

The HC-SR04 ECHO output is 5V on physical modules. Use a resistor divider or level shifter before connecting it to an actual ESP32 GPIO. Wokwi's simulated wiring does not model this electrical risk.

## Build and simulate

From this directory:

```sh
python -m pip install platformio
pio run
wokwi-cli .
```

Wokwi CLI simulation requires a Wokwi CI token in `WOKWI_CLI_TOKEN`. Do not commit the token.

The firmware writes exactly one numeric distance followed by a newline every 300 ms at 9600 baud. This intentionally matches the existing `bridge.py` input protocol. Distances below 50 cm trigger a stop warning; distances below 100 cm trigger caution.

## Current migration scope

This first slice replaces the distance-sensor/controller demonstration only. It does not yet connect the Wokwi simulation's virtual UART to the host Python process. The existing Windows COM-port bridge cannot directly read the Wokwi browser/CLI serial stream without a separate serial-forwarding adapter. That integration is a later step.
