"""
test_nav_sensor.py - tests for sensor.py and the sensor safety rules in nav_session.py / navigation.py

Run:  py test_nav_sensor.py
Everything here is an automated software test with a FAKE clock and the Flask test client.
It does NOT talk to bridge.py, a serial port, Proteus or real hardware.
"""
import math
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import navigation                                                   # noqa: E402
from sensor import SENSOR_MAX_CM, SensorError, SensorMonitor, parse_reading   # noqa: E402


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


def fresh(timeout=5.0, required=False):
    clock = FakeClock()
    app = navigation.make_app(sensor_timeout=timeout, sensor_required=required, clock=clock)
    return app, app.test_client(), app.session, clock


def get(c, url):
    r = c.get(url)
    return r.status_code, r.get_json()


def run(s, seconds, dt=0.1):
    for _ in range(int(round(seconds / dt))):
        s.tick(dt)


def pos(s):
    return (s.pos["x"], s.pos["y"], s.pos["z"])


# =====================================================================================
class ParseReading(unittest.TestCase):
    def test_valid_readings(self):
        for raw, want in (("0", 0), ("1", 1), ("49", 49), ("50", 50), ("99", 99), ("100", 100), ("300", 300),
                          ("1000", 1000), ("007", 7), (120, 120), (0, 0)):
            self.assertEqual(parse_reading(raw), want, raw)

    def test_invalid_readings(self):
        bad = ["", " ", "abc", "-5", "+5", "1.5", "1e3", "0x10", " 5", "5 ", "1 2", "nan", "inf", "-inf", "None",
               "99999999999", "1001", "100000", "٥", "５", "5\n", "null", "5;", "%20", "--1"]
        for raw in bad:
            with self.assertRaises(SensorError, msg=repr(raw)):
                parse_reading(raw)
        for raw in (-1, 1001, 2.5, float("nan"), float("inf"), None, True, False, [], {}, b"5"):
            with self.assertRaises(SensorError, msg=repr(raw)):
                parse_reading(raw)

    def test_range_limit_is_configurable(self):
        self.assertEqual(parse_reading("400", 400), 400)
        with self.assertRaises(SensorError):
            parse_reading("401", 400)
        self.assertEqual(SENSOR_MAX_CM, 1000)


class MonitorFreshness(unittest.TestCase):
    def test_no_sensor_ok_stale_ok_again(self):
        clock = FakeClock(); m = SensorMonitor(timeout_s=5.0, required=False, clock=clock)
        self.assertEqual(m.status(), "no_sensor")
        self.assertIsNone(m.age()); self.assertIsNone(m.value); self.assertIsNone(m.path_clear(100))
        self.assertFalse(m.unsafe())                                   # demo mode: not required
        m.submit("250")
        self.assertEqual(m.status(), "ok"); self.assertEqual(m.age(), 0.0); self.assertTrue(m.path_clear(100))
        clock.advance(4.9)
        self.assertEqual(m.status(), "ok"); self.assertAlmostEqual(m.age(), 4.9)
        clock.advance(0.1)
        self.assertEqual(m.status(), "ok")                              # exactly the timeout is still fresh
        clock.advance(0.01)
        self.assertEqual(m.status(), "stale"); self.assertTrue(m.unsafe())
        self.assertIsNone(m.path_clear(100))                            # an old "250" is NOT a clear path
        self.assertEqual(m.value, 250)                                  # the old value is kept, but flagged stale
        m.submit(30)
        self.assertEqual(m.status(), "ok"); self.assertFalse(m.path_clear(100))
        self.assertEqual(m.readings, 2)

    def test_invalid_readings_do_not_refresh_the_timestamp(self):
        clock = FakeClock(); m = SensorMonitor(timeout_s=5.0, required=False, clock=clock)
        m.submit("200"); clock.advance(4.0)
        with self.assertRaises(SensorError):
            m.submit("garbage")
        self.assertAlmostEqual(m.age(), 4.0)
        self.assertEqual(m.value, 200)
        self.assertEqual(m.invalid_count, 1)
        clock.advance(1.5)
        self.assertEqual(m.status(), "stale")                            # garbage alone never keeps the sensor "alive"
        snap = m.snapshot()
        self.assertEqual(snap["last_invalid"]["value"], "garbage")
        self.assertIn("digits", snap["last_invalid"]["reason"])

    def test_required_sensor_is_unsafe_until_first_reading(self):
        m = SensorMonitor(required=True, clock=FakeClock())
        self.assertTrue(m.unsafe())
        m.submit(200)
        self.assertFalse(m.unsafe())

    def test_snapshot_fields(self):
        clock = FakeClock(); m = SensorMonitor(timeout_s=3, required=False, clock=clock)
        s = m.snapshot()
        self.assertEqual((s["status"], s["connected"], s["valid"], s["reading_cm"], s["age_s"], s["path_clear"]),
                         ("no_sensor", False, False, None, None, None))
        m.submit(80); clock.advance(1.25); s = m.snapshot()
        self.assertEqual((s["status"], s["connected"], s["valid"], s["reading_cm"], s["age_s"], s["path_clear"], s["timeout_s"]),
                         ("ok", True, True, 80, 1.25, False, 3.0))

    def test_bad_timeout_is_rejected(self):
        for bad in (0, -1, float("nan"), float("inf"), "x"):
            with self.assertRaises((ValueError, TypeError), msg=repr(bad)):
                SensorMonitor(timeout_s=bad)


# =====================================================================================
class SensorInState(unittest.TestCase):
    def test_state_reports_sensor_before_any_reading(self):
        app, c, s, clock = fresh()
        _, st = get(c, "/state")
        for k in ("location", "obstacle_cm", "alert", "walking", "destination", "message", "msg_id"):
            self.assertIn(k, st)                                         # legacy fields still there
        sn = st["sensor"]
        self.assertEqual((sn["status"], sn["connected"], sn["valid"], sn["age_s"], sn["path_clear"], sn["readings"]),
                         ("no_sensor", False, False, None, None, 0))
        self.assertEqual(st["sensor_status"], "no_sensor"); self.assertIsNone(st["path_clear"])
        self.assertIsNot(st["path_clear"], True)                         # unknown is never "clear"

    def test_fresh_reading_then_age_grows_then_stale(self):
        app, c, s, clock = fresh(timeout=5.0)
        code, d = get(c, "/obstacle/250")
        self.assertEqual(code, 200)
        self.assertEqual((d["obstacle_cm"], d["sensor_status"], d["path_clear"]), (250, "ok", True))
        _, st = get(c, "/state")
        self.assertEqual((st["sensor"]["status"], st["sensor"]["valid"], st["sensor"]["connected"], st["sensor"]["age_s"]),
                         ("ok", True, True, 0.0))
        self.assertIs(st["path_clear"], True); self.assertEqual(st["alert"], "")
        clock.advance(3.0)
        _, st = get(c, "/state")
        self.assertEqual(st["sensor"]["age_s"], 3.0); self.assertEqual(st["sensor_status"], "ok")
        clock.advance(2.5)
        _, st = get(c, "/state")
        self.assertEqual((st["sensor_status"], st["sensor"]["valid"], st["sensor"]["connected"]), ("stale", False, False))
        self.assertIsNone(st["path_clear"])
        self.assertIn("not responding", st["alert"])                      # the old 250 must not look like "clear"
        self.assertEqual(st["obstacle_cm"], 250)                          # legacy number stays (last valid reading)
        code, d = get(c, "/sensor")
        self.assertEqual((code, d["sensor"]["status"]), (200, "stale"))
        self.assertEqual(get(c, "/health")[1]["sensor_status"], "stale")

    def test_obstacle_close_means_path_not_clear(self):
        app, c, s, clock = fresh()
        for cm, clear in ((30, False), (99, False), (100, True), (400, True)):
            get(c, "/obstacle/%d" % cm)
            self.assertIs(get(c, "/state")[1]["path_clear"], clear, cm)


class ObstacleValidation(unittest.TestCase):
    def test_invalid_readings_are_rejected_and_change_nothing(self):
        app, c, s, clock = fresh()
        get(c, "/obstacle/150"); clock.advance(2.0)
        for raw in ("abc", "-5", "1.5", "1e3", "99999999999", "1001", "nan", "%20", "0x1F", "+7"):
            code, d = get(c, "/obstacle/" + raw)
            self.assertEqual(code, 400, raw)
            self.assertFalse(d["ok"], raw); self.assertIn("error", d); self.assertIn("sensor_status", d)
        _, st = get(c, "/state")
        self.assertEqual(st["obstacle_cm"], 150)
        self.assertEqual(st["sensor"]["readings"], 1)
        self.assertEqual(st["sensor"]["invalid_count"], 10)
        self.assertEqual(st["sensor"]["age_s"], 2.0)                      # the timestamp was NOT refreshed
        self.assertIn("reason", st["sensor"]["last_invalid"])

    def test_boundaries(self):
        app, c, s, clock = fresh()
        for raw, code in (("0", 200), ("1000", 200), ("1001", 400), ("999", 200)):
            self.assertEqual(get(c, "/obstacle/" + raw)[0], code, raw)
        self.assertEqual(app.test_client().post("/obstacle/120").status_code, 200)      # POST still works
        self.assertEqual(c.get("/obstacle/").status_code, 404)

    def test_rejected_reading_does_not_clear_a_stop(self):
        app, c, s, clock = fresh()
        get(c, "/walk/F0-101"); run(s, 6)
        get(c, "/obstacle/20"); run(s, 0.3)
        self.assertEqual(s._nav_state(), "obstacle_stop")
        get(c, "/obstacle/xyz"); run(s, 0.3)
        self.assertEqual(s._nav_state(), "obstacle_stop")


# =====================================================================================
class StaleSensorBehaviour(unittest.TestCase):
    """Safe behaviour: when the path is unknown the person stops; nothing is blocked; it recovers by itself."""

    def start_walk(self, **kw):
        app, c, s, clock = fresh(**kw)
        get(c, "/obstacle/300")                                          # a healthy sensor says: clear
        get(c, "/walk/F0-101")
        return app, c, s, clock

    def test_person_stops_when_readings_stop_and_continues_when_they_return(self):
        app, c, s, clock = self.start_walk(timeout=5.0)
        run(s, 5)
        moved = pos(s)
        clock.advance(2.0); run(s, 1)
        self.assertNotEqual(s._nav_state(), "sensor_stop")                # 2 s of silence is still fresh
        clock.advance(4.0)                                                # now 6 s since the last reading: stale
        run(s, 0.2)
        self.assertEqual(s._nav_state(), "sensor_stop")
        self.assertEqual(s.message, "Obstacle sensor not responding. Stop and wait")
        at_stop = pos(s)
        run(s, 20)
        self.assertEqual(pos(s), at_stop)                                 # does not walk on while the path is unknown
        _, st = get(c, "/state")
        self.assertTrue(st["walking"])                                    # the navigation itself is still active
        self.assertEqual(st["nav_state"], "sensor_stop")
        self.assertIsNone(st["path_clear"]); self.assertIn("not responding", st["alert"])
        self.assertEqual(st["blocked"], [])                               # unknown is not an obstacle: nothing blocked
        get(c, "/obstacle/300"); run(s, 0.2)                              # the bridge is back
        self.assertEqual(s.message, "Obstacle sensor is working again. Continue")
        self.assertNotEqual(s._nav_state(), "sensor_stop")
        self.assertNotEqual(pos(s), at_stop)
        # keep the sensor alive while walking to the end
        for _ in range(400):
            clock.advance(0.1); get(c, "/obstacle/300") if _ % 20 == 0 else None
            s.tick(0.1)
            if not s.nav_active:
                break
        self.assertTrue(s.arrived)
        self.assertGreater(moved[0], 0)

    def test_stale_obstacle_value_is_not_used_to_block_corridors(self):
        app, c, s, clock = self.start_walk(timeout=5.0)
        run(s, 6)
        get(c, "/obstacle/20"); run(s, 2.0)                              # a real obstacle, shorter than 3 s
        self.assertEqual(s._nav_state(), "obstacle_stop")
        clock.advance(10.0)                                              # readings stop while "20 cm" is the last value
        run(s, 15.0)                                                      # far longer than the 3 s block time
        self.assertEqual(s._nav_state(), "sensor_stop")
        self.assertEqual(s.e.blocked, {})                                 # a stale reading never blocks a corridor
        get(c, "/obstacle/300"); run(s, 0.3)
        self.assertEqual(s.e.blocked, {})
        self.assertNotEqual(s._nav_state(), "sensor_stop")

    def test_garbage_does_not_keep_a_dead_sensor_alive(self):
        app, c, s, clock = self.start_walk(timeout=5.0)
        run(s, 3)
        for _ in range(8):
            clock.advance(1.0); get(c, "/obstacle/abc"); run(s, 0.1)
        self.assertEqual(s._nav_state(), "sensor_stop")

    def test_pause_and_resume_while_stale(self):
        app, c, s, clock = self.start_walk(timeout=5.0)
        run(s, 4)
        clock.advance(9.0); run(s, 0.3)
        self.assertEqual(s._nav_state(), "sensor_stop")
        get(c, "/pause"); self.assertEqual(s._nav_state(), "paused")
        get(c, "/resume"); run(s, 0.3)
        self.assertEqual(s._nav_state(), "sensor_stop")                   # resuming does not bypass the safety stop
        frozen = pos(s); run(s, 5)
        self.assertEqual(pos(s), frozen)

    def test_stop_and_reset_clear_the_sensor_stop_but_not_the_sensor_status(self):
        app, c, s, clock = self.start_walk(timeout=5.0)
        run(s, 4); clock.advance(9.0); run(s, 0.3)
        self.assertTrue(s.sensor_stop)
        get(c, "/stop"); run(s, 0.2)
        self.assertFalse(s.sensor_stop); self.assertEqual(s._nav_state(), "idle")
        self.assertEqual(get(c, "/state")[1]["sensor_status"], "stale")   # hardware status is independent of navigation
        get(c, "/walk/F0-102"); run(s, 0.3)
        self.assertEqual(s._nav_state(), "sensor_stop")                   # a new walk with a dead sensor is held, too
        get(c, "/reset"); self.assertFalse(s.sensor_stop)

    def test_lift_and_stairs_are_not_interrupted_by_a_stale_sensor(self):
        app, c, s, clock = fresh(timeout=5.0)
        get(c, "/obstacle/300"); get(c, "/move/F0-101"); get(c, "/walk/F2-304?via=elevator")
        for _ in range(3000):
            clock.advance(0.1); get(c, "/obstacle/300") if _ % 30 == 0 else None
            s.tick(0.1)
            if s.pos["state"] == "riding_elevator":
                break
        self.assertEqual(s.pos["state"], "riding_elevator")
        z0 = s.pos["z"]
        clock.advance(20.0); run(s, 2.0)                                  # sensor silent while in the lift
        self.assertEqual(s.pos["state"], "riding_elevator")
        self.assertGreater(s.pos["z"], z0)                                # the cabin keeps moving (nobody is walking)
        run(s, 10)                                                         # reaches the upper floor ...
        run(s, 0.5)
        self.assertEqual(s._nav_state(), "sensor_stop")                   # ... and must stop before walking out
        self.assertEqual(s.pos["floor"], 2)

    def test_unknown_state_is_never_reported_clear(self):
        app, c, s, clock = fresh(timeout=5.0)
        seen = []
        _, st = get(c, "/state"); seen.append(st["path_clear"])           # no sensor
        get(c, "/obstacle/300"); clock.advance(6)
        _, st = get(c, "/state"); seen.append(st["path_clear"])           # stale
        self.assertEqual(seen, [None, None])


class StrictByDefault(unittest.TestCase):
    """Production default: NAV_SENSOR_REQUIRED unset means STRICT. Nobody moves without a fresh valid reading."""

    def setUp(self):
        self._old = {k: os.environ.pop(k, None) for k in ("NAV_SENSOR_REQUIRED", "NAV_SENSOR_TIMEOUT")}
        self.clock = FakeClock()
        self.app = navigation.make_app(clock=self.clock)          # NO sensor arguments: the production default
        self.c, self.s = self.app.test_client(), self.app.session

    def tearDown(self):
        for k, v in self._old.items():
            if v is not None:
                os.environ[k] = v
            else:
                os.environ.pop(k, None)

    def test_default_is_strict_and_only_explicit_off_words_opt_out(self):
        from sensor import parse_required
        self.assertTrue(self.s.sensor.required)
        self.assertTrue(SensorMonitor().required)
        for v in (None, "", "1", "true", "yes", "on", "maybe", "  ", "2"):
            self.assertTrue(parse_required(v), repr(v))
        for v in ("0", "false", "False", "no", "OFF", " off "):
            self.assertFalse(parse_required(v), repr(v))

    def test_environment_opt_out_is_explicit(self):
        os.environ["NAV_SENSOR_REQUIRED"] = "0"
        self.assertFalse(navigation.make_app(clock=FakeClock()).session.sensor.required)
        os.environ["NAV_SENSOR_REQUIRED"] = "garbage"                    # unknown text must stay strict
        self.assertTrue(navigation.make_app(clock=FakeClock()).session.sensor.required)

    def test_navigation_does_not_move_without_a_reading(self):
        self.assertEqual(get(self.c, "/walk/F0-101")[0], 200)           # the route is planned...
        start = pos(self.s)
        run(self.s, 30)                                                  # ...but nobody moves
        self.assertEqual(pos(self.s), start)
        self.assertEqual(self.s._nav_state(), "sensor_stop")
        self.assertFalse(self.s.arrived)
        st = get(self.c, "/state")[1]
        self.assertEqual((st["sensor_status"], st["path_clear"]), ("no_sensor", None))
        self.assertIn("not responding", st["alert"])

    def test_invalid_readings_never_start_or_clear_anything(self):
        get(self.c, "/walk/F0-101"); start = pos(self.s)
        for bad in ("ERR", "abc", "-5", "1001", "12.5", "0x10", "", "99999999999"):
            code, _ = get(self.c, "/obstacle/" + bad) if bad else (404, None)
            self.assertIn(code, (400, 404), bad)
            run(self.s, 2)
        self.assertEqual(pos(self.s), start)
        st = get(self.c, "/state")[1]
        self.assertEqual((st["sensor_status"], st["path_clear"]), ("no_sensor", None))
        self.assertGreater(st["sensor"]["invalid_count"], 0)

    def test_starts_only_after_a_fresh_valid_reading(self):
        get(self.c, "/walk/F0-101"); start = pos(self.s)
        run(self.s, 3); self.assertEqual(pos(self.s), start)
        get(self.c, "/obstacle/300"); run(self.s, 3)
        self.assertNotEqual(pos(self.s), start)
        self.assertNotEqual(self.s._nav_state(), "sensor_stop")

    def test_stale_stops_and_only_fresh_valid_readings_resume(self):
        get(self.c, "/walk/F0-101"); get(self.c, "/obstacle/300"); begin = pos(self.s)
        for _ in range(30):                                              # walk 3 s with a live sensor
            self.clock.advance(0.1)
            if _ % 10 == 0: get(self.c, "/obstacle/300")
            self.s.tick(0.1)
        moving = pos(self.s)
        self.clock.advance(6.0); run(self.s, 0.2)                        # sensor silent for 6 s > 5 s timeout
        self.assertEqual(self.s._nav_state(), "sensor_stop")
        stopped = pos(self.s); run(self.s, 10)
        self.assertEqual(pos(self.s), stopped)
        self.assertIsNone(get(self.c, "/state")[1]["path_clear"])        # unknown is never "clear"
        # invalid text does NOT bring the person back
        for bad in ("ERR", "-1", "5000"):
            get(self.c, "/obstacle/" + bad)
        run(self.s, 3); self.assertEqual(self.s._nav_state(), "sensor_stop"); self.assertEqual(pos(self.s), stopped)
        # a fresh valid reading does
        get(self.c, "/obstacle/250"); run(self.s, 0.3)
        self.assertNotEqual(self.s._nav_state(), "sensor_stop")
        self.assertIn("working again", self.s.message)
        run(self.s, 3); self.assertNotEqual(pos(self.s), stopped)
        self.assertNotEqual(begin, moving)                               # it really walked before the stop

    def test_pause_resume_and_reset_do_not_bypass_the_sensor(self):
        get(self.c, "/walk/F0-101"); get(self.c, "/pause"); get(self.c, "/resume")
        start = pos(self.s); run(self.s, 5)
        self.assertEqual(pos(self.s), start)
        get(self.c, "/reset"); get(self.c, "/walk/F0-101"); run(self.s, 5)
        self.assertEqual(self.s._nav_state(), "sensor_stop")

    def test_close_obstacle_with_a_fresh_sensor_still_stops(self):
        get(self.c, "/walk/F0-101"); get(self.c, "/obstacle/30"); run(self.s, 2)
        st = get(self.c, "/state")[1]
        self.assertEqual(st["sensor_status"], "ok"); self.assertFalse(st["path_clear"])
        self.assertNotEqual(self.s._nav_state(), "walking")

    def test_opt_out_is_deliberate_and_keeps_the_old_demo_behaviour(self):
        app = navigation.make_app(sensor_required=False, clock=FakeClock())
        c, s = app.test_client(), app.session
        get(c, "/walk/F0-101"); start = pos(s); run(s, 3)
        self.assertNotEqual(pos(s), start)
        self.assertIsNone(get(c, "/state")[1]["path_clear"])             # still never claims "clear"


class DemoAndRequiredModes(unittest.TestCase):
    def test_demo_mode_without_any_sensor_keeps_walking_but_reports_unknown(self):
        """No sensor ever connected and not required: the simulation still works (phone-only demo),
        but the state never claims the path is clear."""
        app, c, s, clock = fresh(timeout=5.0, required=False)
        get(c, "/walk/F0-101")
        clock.advance(3600)                                               # an hour of real time with no sensor
        for _ in range(400):
            s.tick(0.1)
            if not s.nav_active:
                break
        self.assertTrue(s.arrived)
        st = get(c, "/state")[1]
        self.assertEqual((st["sensor_status"], st["path_clear"]), ("no_sensor", None))

    def test_required_mode_waits_for_the_first_reading(self):
        app, c, s, clock = fresh(required=True)
        get(c, "/walk/F0-101"); run(s, 0.3)
        self.assertEqual(s._nav_state(), "sensor_stop")
        self.assertEqual(s.message, "Obstacle sensor not connected. Stop and wait")
        start = pos(s); run(s, 10)
        self.assertEqual(pos(s), start)
        self.assertIn("not responding", get(c, "/state")[1]["alert"])
        get(c, "/obstacle/200"); run(s, 0.3)
        self.assertNotEqual(s._nav_state(), "sensor_stop")
        for _ in range(400):
            clock.advance(0.1); get(c, "/obstacle/200") if _ % 20 == 0 else None
            s.tick(0.1)
            if not s.nav_active:
                break
        self.assertTrue(s.arrived)

    def test_configuration_from_environment_and_arguments(self):
        old = {k: os.environ.get(k) for k in ("NAV_SENSOR_TIMEOUT", "NAV_SENSOR_REQUIRED")}
        try:
            os.environ["NAV_SENSOR_TIMEOUT"] = "2.5"; os.environ["NAV_SENSOR_REQUIRED"] = "1"
            app = navigation.make_app()
            self.assertEqual(app.session.sensor.timeout_s, 2.5); self.assertTrue(app.session.sensor.required)
            self.assertEqual(navigation.make_app(sensor_timeout=9, sensor_required=False).session.sensor.timeout_s, 9.0)
            os.environ["NAV_SENSOR_TIMEOUT"] = "0"
            with self.assertRaises(ValueError):
                navigation.make_app()
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


class OldAppCompatibility(unittest.TestCase):
    def test_legacy_obstacle_sequence_from_the_proteus_bridge(self):
        app, c, s, clock = fresh()
        for cm, alert in ((300, ""), (150, ""), (99, "Careful, obstacle ahead"), (49, "STOP! Obstacle very close"),
                          (0, "STOP! Obstacle very close"), (300, "")):
            code, d = get(c, "/obstacle/%d" % cm)
            self.assertEqual(code, 200)
            for k in ("ok", "obstacle_cm", "alert", "nav_state"):
                self.assertIn(k, d)
            self.assertEqual((d["obstacle_cm"], d["alert"]), (cm, alert))
        st = get(c, "/state")[1]
        for k in ("location", "obstacle_cm", "alert", "walking", "destination", "message", "msg_id"):
            self.assertIn(k, st)


# =====================================================================================
class AccessibleMode(unittest.TestCase):
    """via=accessible through the API and the walking simulation (engine-level tests are in test_nav_engine.py)."""

    def test_accessible_walk_never_uses_stairs_and_arrives(self):
        app, c, s, clock = fresh()
        get(c, "/obstacle/300"); get(c, "/move/F0-101")
        code, d = get(c, "/walk/F2-304?via=accessible")
        self.assertEqual(code, 200)
        self.assertEqual(d["mode"], "accessible")
        self.assertTrue(d["route"]["uses_elevator"]); self.assertFalse(d["route"]["uses_stairs"])
        self.assertFalse(any("Stairs" in t for t in d["route"]["steps"]))
        states = set()
        for i in range(6000):
            clock.advance(0.1)
            if i % 20 == 0:
                get(c, "/obstacle/300")
            s.tick(0.1); states.add(s.pos["state"])
            if not s.nav_active:
                break
        self.assertTrue(s.arrived)
        self.assertNotIn("on_stairs", states)
        self.assertIn("riding_elevator", states)
        self.assertEqual(get(c, "/state")[1]["location"], "Classroom 304")

    def test_accessible_route_preview_and_invalid_mode(self):
        app, c, s, clock = fresh()
        code, d = get(c, "/route/F2-304?via=accessible")
        self.assertEqual(code, 200); self.assertFalse(d["route"]["uses_stairs"])
        code, d = get(c, "/walk/F2-304?via=banana")
        self.assertEqual(code, 400); self.assertIn("accessible", d["error"])

    def test_accessible_fails_instead_of_using_stairs_when_lifts_are_unavailable(self):
        app, c, s, clock = fresh()
        for eid, e in s.b.edges.items():
            if e.type in ("elevator", "elevator_door"):
                s.e.block_edge(eid, "lift out of service")
        self.assertEqual(get(c, "/walk/F2-304?via=accessible")[0], 409)   # no stairs fallback
        self.assertEqual(get(c, "/route/F2-304?via=stairs")[0], 200)      # stairs mode still works
        self.assertEqual(get(c, "/route/F2-304?via=auto")[0], 200)


if __name__ == "__main__":
    unittest.main(verbosity=2)
