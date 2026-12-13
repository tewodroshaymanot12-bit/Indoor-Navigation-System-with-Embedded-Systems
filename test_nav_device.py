"""Tests for the cane display text (device_display.py) and the /device endpoints."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import navigation                                   # noqa: E402
import device_display as dd                         # noqa: E402


class Clock:
    def __init__(self):
        self.t = 500.0

    def __call__(self):
        return self.t


def parse_like_firmware(text):
    """Python twin of parseInstruction() in wokwi/src/main.cpp: exactly 4 lines, beep word, numeric id."""
    parts = text.split("\n")
    if len(parts) < 4:
        return None
    l1, l2, beep, mid = parts[0], parts[1], parts[2].strip(), parts[3].strip()
    if not mid.isdigit() or not beep or len(beep) > 10 or len(l1) > 16 or len(l2) > 16:
        return None
    return l1, l2, beep, int(mid)


class DisplayText(unittest.TestCase):
    def test_every_real_instruction_fits_the_lcd_and_is_ascii(self):
        app = navigation.make_app(sensor_required=False)
        c, s = app.test_client(), app.session
        places = [p["id"] for p in c.get("/places").get_json()["items"]]
        seen = set()
        for p in places:
            for via in ("auto", "stairs", "elevator", "accessible"):
                c.get("/reset")
                if c.get("/walk/%s?via=%s" % (p, via)).status_code != 200:
                    continue
                for _ in range(900):
                    s.tick(0.5)
                    seen.add(s.message)
                    if not s.nav_active:
                        break
        self.assertGreater(len(seen), 30)
        for message in seen:
            v = dd.build_device_view({"nav_state": "walking", "message": message, "msg_id": 1})
            for line in (v["lcd1"], v["lcd2"]):
                self.assertLessEqual(len(line), 16, message)
                self.assertTrue(all(32 <= ord(ch) < 127 for ch in line), message)
            self.assertIn(v["beep"], dd.BEEPS)
            self.assertTrue(v["lcd1"] or v["lcd2"], message)

    def test_turns_get_turn_beeps(self):
        self.assertEqual(dd.build_device_view({"nav_state": "walking", "message": "Turn left and walk 6 meters to Office"})["beep"], "left")
        self.assertEqual(dd.build_device_view({"nav_state": "walking", "message": "Turn right and walk 6 meters"})["beep"], "right")
        self.assertEqual(dd.build_device_view({"nav_state": "walking", "message": "Walk straight 10 meters"})["beep"], "none")

    def test_safety_states_never_show_an_old_instruction(self):
        old = "Turn left and walk 6 meters to Office 108"
        sensor = dd.build_device_view({"nav_state": "sensor_stop", "message": old})
        self.assertEqual((sensor["lcd1"], sensor["beep"]), ("SENSOR STOPPED", "emergency"))
        obst = dd.build_device_view({"nav_state": "obstacle_stop", "message": old})
        self.assertEqual((obst["lcd1"], obst["beep"]), ("STOP! Obstacle", "emergency"))
        blocked = dd.build_device_view({"nav_state": "blocked_waiting", "message": old})
        self.assertEqual((blocked["lcd1"], blocked["beep"]), ("PATH BLOCKED", "warn"))
        for v in (sensor, obst, blocked):
            self.assertNotIn("Office", v["lcd1"] + v["lcd2"])

    def test_idle_arrived_paused(self):
        self.assertEqual(dd.build_device_view({"nav_state": "idle"})["lcd1"], "Choose a place")
        a = dd.build_device_view({"nav_state": "arrived", "destination": "Classroom 101"})
        self.assertEqual((a["lcd1"], a["lcd2"], a["beep"]), ("ARRIVED", "Classroom 101", "arrive"))
        self.assertEqual(dd.build_device_view({"nav_state": "paused", "destination": "Lab"})["lcd1"], "PAUSED")

    def test_text_format_round_trips_through_the_firmware_parser(self):
        v = dd.build_device_view({"nav_state": "walking", "message": "Turn right and walk 6 meters to West Stairs", "msg_id": 12})
        self.assertEqual(parse_like_firmware(dd.to_text(v)), (v["lcd1"], v["lcd2"], "right", 12))
        for bad in ("", "only one line", "a\nb\nc\nnotnumber\n", "a\nb\n\n5\n", "x" * 17 + "\nb\nnone\n1\n"):
            self.assertIsNone(parse_like_firmware(bad), repr(bad))

    def test_odd_input_is_made_safe(self):
        v = dd.build_device_view({"nav_state": "walking", "message": "Zurück\nrechts ☃ " * 5, "msg_id": None})
        self.assertNotIn("\n", v["lcd1"] + v["lcd2"])
        self.assertLessEqual(len(v["lcd1"]), 16)
        self.assertEqual(v["msg_id"], 0)


class DeviceEndpoints(unittest.TestCase):
    def setUp(self):
        self._old = os.environ.pop("NAV_DEVICE_TOKEN", None)
        self.clock = Clock()
        self.app = navigation.make_app(clock=self.clock)
        self.c, self.s = self.app.test_client(), self.app.session

    def tearDown(self):
        if self._old is not None:
            os.environ["NAV_DEVICE_TOKEN"] = self._old

    def test_device_json_and_text_agree(self):
        j = self.c.get("/device").get_json()
        self.assertTrue(j["ok"])
        t = self.c.get("/device/text")
        self.assertEqual(t.mimetype, "text/plain")
        self.assertEqual(parse_like_firmware(t.get_data(as_text=True)), (j["lcd1"], j["lcd2"], j["beep"], j["msg_id"]))

    def test_strict_default_shows_sensor_stopped_on_the_lcd(self):
        self.c.get("/walk/F0-101"); self.s.tick(0.2)
        j = self.c.get("/device").get_json()
        self.assertEqual((j["lcd1"], j["beep"]), ("SENSOR STOPPED", "emergency"))
        self.c.get("/obstacle/300"); self.s.tick(0.2)
        self.assertNotEqual(self.c.get("/device").get_json()["lcd1"], "SENSOR STOPPED")

    def test_device_endpoints_do_not_change_state(self):
        self.c.get("/obstacle/300"); self.c.get("/walk/F0-101")
        before = self.c.get("/state").get_json()
        for _ in range(5):
            self.c.get("/device"); self.c.get("/device/text")
        after = self.c.get("/state").get_json()
        for k in ("sim_time", "location", "nav_state", "obstacle_cm", "msg_id"):
            self.assertEqual(before[k], after[k], k)


class DeviceToken(unittest.TestCase):
    def setUp(self):
        self._old = os.environ.pop("NAV_DEVICE_TOKEN", None)

    def tearDown(self):
        os.environ.pop("NAV_DEVICE_TOKEN", None)
        if self._old is not None:
            os.environ["NAV_DEVICE_TOKEN"] = self._old

    def test_default_is_open_for_the_original_proteus_bridge(self):
        c = navigation.make_app(sensor_required=False).test_client()
        self.assertEqual(c.get("/obstacle/120").status_code, 200)       # no header, as root bridge.py sends it
        self.assertEqual(c.get("/device").status_code, 200)

    def test_token_protects_only_the_device_endpoints(self):
        c = navigation.make_app(sensor_required=False, device_token="s3cret-test-token").test_client()
        for url in ("/obstacle/120", "/device", "/device/text"):
            r = c.get(url)
            self.assertEqual(r.status_code, 401, url)
            self.assertFalse(r.get_json()["ok"])
            self.assertEqual(c.get(url, headers={"X-Device-Token": "wrong"}).status_code, 401, url)
            self.assertEqual(c.get(url, headers={"X-Device-Token": "s3cret-test-token"}).status_code, 200, url)
        self.assertEqual(c.get("/state").status_code, 200)               # phone and viewer are unaffected
        self.assertEqual(c.get("/health").status_code, 200)

    def test_rejected_request_does_not_change_the_reading(self):
        app = navigation.make_app(sensor_required=False, device_token="tok")
        c = app.test_client()
        c.get("/obstacle/200", headers={"X-Device-Token": "tok"})
        c.get("/obstacle/10")                                            # no token: rejected
        self.assertEqual(app.session.obstacle_cm, 200)

    def test_token_from_environment_and_never_in_answers(self):
        os.environ["NAV_DEVICE_TOKEN"] = "env-token-value"
        app = navigation.make_app(sensor_required=False)
        self.assertTrue(app.device_token_required)
        c = app.test_client()
        for url in ("/health", "/state", "/sensor", "/obstacle/90"):
            body = c.get(url, headers={"X-Device-Token": "env-token-value"}).get_data(as_text=True)
            self.assertNotIn("env-token-value", body, url)


if __name__ == "__main__":
    unittest.main()
