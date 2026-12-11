"""Forward Wokwi UART0 distance readings to the existing Flask API."""
import time
import requests
import serial

SERIAL_URL = "rfc2217://localhost:4000"
SERVER = "http://127.0.0.1:5000"
BAUD_RATE = 9600

def main():
    last_sent = None
    while True:
        try:
            with serial.serial_for_url(SERIAL_URL, baudrate=BAUD_RATE, timeout=1) as port:
                print(f"Wokwi bridge connected: {SERIAL_URL}")
                while True:
                    line = port.readline().decode("utf-8", errors="ignore").strip()
                    try:
                        cm = int(line)
                    except ValueError:
                        continue
                    if not 0 <= cm <= 400 or cm == last_sent:
                        continue
                    try:
                        response = requests.get(f"{SERVER}/obstacle/{cm}", timeout=2)
                        response.raise_for_status()
                        print(f"Obstacle distance {cm} cm forwarded")
                        last_sent = cm
                    except requests.RequestException as exc:
                        print(f"Navigation API unavailable: {exc}")
        except (serial.SerialException, OSError) as exc:
            print(f"Wokwi serial unavailable: {exc}; retrying in 2 seconds")
            time.sleep(2)

if __name__ == "__main__":
    main()
