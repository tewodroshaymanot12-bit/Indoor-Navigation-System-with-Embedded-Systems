"""Forward Wokwi UART0 distance readings to the existing Flask API.

Data flow: ESP32 (Wokwi) -> RFC2217 serial (localhost:4000) -> this script
-> GET http://127.0.0.1:5000/obstacle/<cm>.

Serial protocol (9600 baud): one line per sample.
  * "123"  -> a valid distance in cm (1-400)
  * "ERR"  -> the sensor failed; ignored here, never forwarded as "clear"
Anything else (boot messages, debug text) is ignored.

The original root bridge.py (Proteus / COM port) is not touched by this file.
"""
import re
import time

SERIAL_URL = "rfc2217://localhost:4000"
SERVER = "http://127.0.0.1:5000"
BAUD_RATE = 9600
MIN_CM, MAX_CM = 1, 400
# Re-send an unchanged value this often, so a backend that tracks sensor
# freshness (e.g. a timeout) keeps seeing a live sensor.
HEARTBEAT_S = 2.0
RETRY_S = 2.0

_DIGITS = re.compile(r"[0-9]{1,4}\Z")


def parse_distance(line):
    """Return an int distance in cm, or None if the line is not a valid reading."""
    text = line.strip()
    if not _DIGITS.match(text):
        return None
    cm = int(text)
    return cm if MIN_CM <= cm <= MAX_CM else None


class Forwarder:
    """Decides when a reading must be sent (changed value, or heartbeat due)."""

    def __init__(self, send, clock=time.monotonic, heartbeat_s=HEARTBEAT_S):
        self.send = send          # callable(cm); must raise on failure
        self.clock = clock
        self.heartbeat_s = heartbeat_s
        self.last_cm = None
        self.last_sent_at = None

    def handle(self, line):
        """Process one serial line. Returns True only if a reading was delivered."""
        cm = parse_distance(line)
        if cm is None:
            return False
        now = self.clock()
        due = self.last_sent_at is None or now - self.last_sent_at >= self.heartbeat_s
        if cm == self.last_cm and not due:
            return False
        try:
            self.send(cm)
        except Exception as exc:  # network/HTTP failure: do not pretend success
            print(f"Navigation API unavailable: {exc}")
            return False
        self.last_cm, self.last_sent_at = cm, now
        print(f"Obstacle distance {cm} cm forwarded")
        return True


def http_send(cm):
    import requests
    requests.get(f"{SERVER}/obstacle/{cm}", timeout=2).raise_for_status()


def main():
    import serial
    forwarder = Forwarder(http_send)
    while True:
        try:
            with serial.serial_for_url(SERIAL_URL, baudrate=BAUD_RATE, timeout=1) as port:
                print(f"Wokwi bridge connected: {SERIAL_URL}")
                while True:
                    forwarder.handle(port.readline().decode("utf-8", errors="ignore"))
        except (serial.SerialException, OSError) as exc:
            print(f"Wokwi serial unavailable: {exc}; retrying in {RETRY_S:.0f} seconds")
            time.sleep(RETRY_S)


if __name__ == "__main__":
    main()
