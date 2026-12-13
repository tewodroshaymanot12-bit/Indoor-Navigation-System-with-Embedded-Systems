"""End-to-end tests over REAL HTTP: a live Flask server (navigation.make_app) and software stand-ins for the cane.

What this proves: the backend contract the ESP32 firmware relies on (/obstacle/<cm>, /device/text, X-Device-Token),
the Wokwi serial bridge forwarding into the real server, and the strict sensor-safety behaviour seen from outside.

What it does NOT prove: that the compiled ESP32 firmware or the Wokwi simulator behave this way. FakeCane is a
Python twin of the firmware rules (wokwi/src/main.cpp). A live Wokwi run is a separate manual test.
"""
import importlib.util
import os
import sys
import threading
import unittest
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from werkzeug.serving import make_server            # noqa: E402
import navigation                                   # noqa: E402
from test_nav_device import parse_like_firmware     # noqa: E402


class Clock:
    def __init__(self):
        self.t = 2000.0

    def __call__(self):
        return self.t


def load_wokwi_bridge():
    spec = importlib.util.spec_from_file_location("wokwi_bridge", os.path.join(HERE, "wokwi", "bridge.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class LiveServer:
    def __init__(self, **kw):
        self.clock = Clock()
        self.app = navigation.make_app(clock=self.clock, **kw)
        self.session = self.app.session
        self.httpd = make_server("127.0.0.1", 0, self.app, threaded=True)
        self.base = "http://127.0.0.1:%d" % self.httpd.server_port
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        self.httpd.shutdown()
        self.thread.join(5)

    def advance(self, seconds, step=0.1):
        """Move simulated time and let the walker move (the real server does this in a background thread)."""
        for _ in range(int(round(seconds / step))):
            self.clock.t += step
            self.session.tick(step)


def http_get(url, token=None):
    req = urllib.request.Request(url)
    if token:
        req.add_header("X-Device-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=3) as r:
            return r.status, r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8")


class FakeCane:
    """Python twin of the firmware loop: one cycle = send a valid reading, fetch the instruction, decide the LCD."""

    def __init__(self, base, token=None):
        self.base, self.token = base, token
        self.instruction = None
        self.sent = []

    def cycle(self, cm):
        """cm = int for a valid measurement, None for a failed one (firmware prints ERR and sends nothing)."""
        if cm is not None:
            code, _ = http_get("%s/obstacle/%d" % (self.base, cm), self.token)
            self.sent.append((cm, code))
        code, body = http_get(self.base + "/device/text", self.token)
        self.instruction = parse_like_firmware(body) if code == 200 else None
        return self.lcd(cm)

    def lcd(self, cm):
        """Same priority as updateOutputs() in main.cpp: local safety first, then the backend instruction."""
        if cm is None:
            return ("Sensor error!", "No clear path")
        if cm < 50:
            return ("STOP! Obstacle", "Dist: %d cm" % cm)
        if self.instruction is None:
            return ("NO NAV LINK", "Dist: %d cm" % cm)
        if cm < 100:
            return (self.instruction[0], "Careful %d cm" % cm)
        return self.instruction[:2]


class EndToEnd(unittest.TestCase):
    def setUp(self):
        os.environ.pop("NAV_DEVICE_TOKEN", None)
        os.environ.pop("NAV_SENSOR_REQUIRED", None)
        self.srv = LiveServer()                                  # production defaults: strict, open (no token)
        self.cane = FakeCane(self.srv.base)

    def tearDown(self):
        self.srv.stop()

    def state(self):
        return http_get(self.srv.base + "/state")[1]

    def jstate(self):
        import json
        return json.loads(self.state())

    def pos(self):
        p = self.srv.session.pos
        return (round(p["x"], 2), round(p["y"], 2), p["floor"])

    def test_full_walk_with_live_cane_reaches_the_destination(self):
        self.assertEqual(http_get(self.srv.base + "/walk/F0-101")[0], 200)
        shown = set()
        for _ in range(400):                                     # 400 cycles x 0.5 s of simulated time
            lcd = self.cane.cycle(250)
            shown.add(lcd)
            self.srv.advance(0.5)
            if not self.srv.session.nav_active:
                break
        self.assertTrue(self.srv.session.arrived)
        lcd = self.cane.cycle(250)
        self.assertEqual(lcd[0], "ARRIVED")
        self.assertTrue(any("Straight" in a or "Left" in a or "Right" in a for a, _ in shown), shown)
        self.assertTrue(all(code == 200 for _, code in self.cane.sent))

    def test_no_movement_until_the_cane_reports(self):
        http_get(self.srv.base + "/walk/F0-101")
        start = self.pos(); self.srv.advance(10)
        self.assertEqual(self.pos(), start)
        self.assertEqual(self.cane.cycle(None), ("Sensor error!", "No clear path"))   # failed reads send nothing
        self.assertEqual(self.cane.sent, [])
        self.assertEqual(self.cane.instruction[0], "SENSOR STOPPED")
        self.cane.cycle(250); self.srv.advance(3)
        self.assertNotEqual(self.pos(), start)

    def test_disconnect_stops_and_only_fresh_readings_resume(self):
        http_get(self.srv.base + "/walk/F0-101")
        for _ in range(8):
            self.cane.cycle(250); self.srv.advance(0.5)
        moving = self.pos()
        self.assertNotEqual(self.cane.instruction[0], "SENSOR STOPPED")
        for _ in range(20):                                      # cane silent / only ERR for 10 s
            self.cane.cycle(None); self.srv.advance(0.5)
        stopped = self.pos()
        self.assertEqual(self.cane.instruction[0], "SENSOR STOPPED")
        self.assertIsNone(self.jstate()["path_clear"])
        self.srv.advance(5); self.assertEqual(self.pos(), stopped)
        self.cane.cycle(250); self.srv.advance(2)
        self.assertNotEqual(self.pos(), stopped)
        self.cane.cycle(250)                                     # next poll: the server has moved on
        self.assertNotEqual(self.cane.instruction[0], "SENSOR STOPPED")
        self.assertNotEqual(stopped, (0, 0, 0))
        self.assertTrue(moving)

    def test_close_obstacle_is_local_stop_and_backend_stops_too(self):
        http_get(self.srv.base + "/walk/F0-101")
        for _ in range(6):
            self.cane.cycle(250); self.srv.advance(0.5)
        lcd = self.cane.cycle(30); self.srv.advance(0.5)
        self.assertEqual(lcd[0], "STOP! Obstacle")                # local, immediate, before any backend answer
        self.cane.cycle(30)
        self.assertEqual(self.cane.instruction[0], "STOP! Obstacle")
        held = self.pos(); self.srv.advance(1)
        self.assertEqual(self.pos(), held)
        self.cane.cycle(250); self.srv.advance(0.5)
        self.assertNotEqual(self.cane.cycle(250)[0], "STOP! Obstacle")

    def test_pause_resume_reset_over_http(self):
        http_get(self.srv.base + "/walk/F0-101")
        for _ in range(4):
            self.cane.cycle(250); self.srv.advance(0.5)
        http_get(self.srv.base + "/pause")
        self.cane.cycle(250); self.assertEqual(self.cane.instruction[0], "PAUSED")
        held = self.pos(); self.srv.advance(3); self.assertEqual(self.pos(), held)
        http_get(self.srv.base + "/resume")
        self.cane.cycle(250); self.srv.advance(2)
        self.assertNotEqual(self.pos(), held)
        http_get(self.srv.base + "/reset")
        self.cane.cycle(250)
        self.assertEqual(self.cane.instruction[0], "Choose a place")

    def test_backend_down_cane_shows_no_nav_link(self):
        self.srv.stop()
        cane = FakeCane("http://127.0.0.1:9")                    # nothing listens there
        try:
            cane.cycle(250)
        except OSError:
            pass
        cane.instruction = None
        self.assertEqual(cane.lcd(250), ("NO NAV LINK", "Dist: 250 cm"))
        self.assertEqual(cane.lcd(20)[0], "STOP! Obstacle")       # local safety still works with no network
        self.srv = LiveServer()                                  # so tearDown has something to stop


class WokwiBridgeToLiveServer(unittest.TestCase):
    def setUp(self):
        os.environ.pop("NAV_SENSOR_REQUIRED", None)
        self.srv = LiveServer()
        self.bridge = load_wokwi_bridge()
        self.bridge.SERVER = self.srv.base
        self.fwd = self.bridge.Forwarder(self.bridge.http_send, clock=self.srv.clock)

    def tearDown(self):
        self.srv.stop()

    def test_serial_lines_reach_the_backend_and_err_never_does(self):
        http_get(self.srv.base + "/walk/F0-101")
        start = self.srv.session.pos["x"], self.srv.session.pos["y"]
        self.assertFalse(self.fwd.handle("ERR"))
        self.assertFalse(self.fwd.handle("boot message"))
        self.srv.advance(2)
        self.assertEqual((self.srv.session.pos["x"], self.srv.session.pos["y"]), start)   # still no reading
        self.assertTrue(self.fwd.handle("300"))
        self.srv.advance(2)
        self.assertNotEqual((self.srv.session.pos["x"], self.srv.session.pos["y"]), start)
        self.assertTrue(self.fwd.handle("80"))
        self.assertEqual(self.srv.session.obstacle_cm, 80)

    def test_heartbeat_keeps_a_steady_sensor_fresh_and_silence_goes_stale(self):
        http_get(self.srv.base + "/walk/F0-101")
        for _ in range(20):                                      # 20 s of an unchanged value, one line per second
            self.srv.clock.t += 1.0
            self.fwd.handle("300")
            self.srv.session.tick(1.0)
        self.assertNotEqual(self.srv.session._nav_state(), "sensor_stop")
        for _ in range(7):                                       # then only ERR lines
            self.srv.clock.t += 1.0
            self.fwd.handle("ERR")
            self.srv.session.tick(1.0)
        self.assertEqual(self.srv.session._nav_state(), "sensor_stop")


class TokenAndLegacy(unittest.TestCase):
    def tearDown(self):
        self.srv.stop()

    def test_token_end_to_end(self):
        self.srv = LiveServer(device_token="live-test-token")
        no_token = FakeCane(self.srv.base)
        no_token.cycle(250)
        self.assertEqual(no_token.sent, [(250, 401)])
        self.assertIsNone(no_token.instruction)
        self.assertEqual(self.srv.session.obstacle_cm, 300)       # untouched default
        with_token = FakeCane(self.srv.base, token="live-test-token")
        with_token.cycle(250)
        self.assertEqual(with_token.sent, [(250, 200)])
        self.assertIsNotNone(with_token.instruction)
        self.assertEqual(self.srv.session.obstacle_cm, 250)

    def test_original_proteus_bridge_request_still_works(self):
        """The original root bridge.py calls GET <server>/obstacle/<int> with no headers."""
        src = open(os.path.join(HERE, "bridge.py"), encoding="utf-8").read()
        self.assertIn('SERVER + "/obstacle/" + str(cm)', src)
        self.srv = LiveServer(sensor_required=False)
        for cm in (300, 80, 30):
            code, body = http_get("%s/obstacle/%d" % (self.srv.base, cm))
            self.assertEqual(code, 200)
            self.assertEqual(self.srv.session.obstacle_cm, cm)


if __name__ == "__main__":
    unittest.main()
