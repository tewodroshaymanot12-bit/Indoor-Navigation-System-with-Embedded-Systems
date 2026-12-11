"""Forward numeric distance readings from a serial device to the Flask API."""
import os
import time
import requests
import serial

PORT = os.getenv("INDOOR_NAV_SERIAL_PORT", "COM6")
BAUD_RATE = 9600
SERVER = os.getenv("INDOOR_NAV_SERVER", "http://127.0.0.1:5000")
RECONNECT_DELAY_SECONDS = 2

def main():
    last_sent = None
    while True:
        try:
            with serial.serial_for_url(PORT, baudrate=BAUD_RATE, timeout=1) as ser:
                print(f"Bridge connected to {PORT} at {BAUD_RATE} baud")
                while True:
                    line = ser.readline().decode("utf-8", errors="ignore").strip()
                    if not line:
                        continue
                    try:
                        cm = int(line)
                    except ValueError:
                        continue
                    if not 0 <= cm <= 400 or cm == last_sent:
                        continue
                    try:
                        response = requests.get(f"{SERVER}/obstacle/{cm}", timeout=2)
                        response.raise_for_status()
                        print(f"Distance {cm} cm sent to navigation server")
                        last_sent = cm
                    except requests.RequestException as exc:
                        print(f"Cannot reach navigation server: {exc}")
        except (serial.SerialException, OSError) as exc:
            print(f"Cannot open/read {PORT}: {exc}. Retrying in {RECONNECT_DELAY_SECONDS}s")
            time.sleep(RECONNECT_DELAY_SECONDS)

if __name__ == "__main__":
    main()
