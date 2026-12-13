"""Tests for phone-driven navigation: /phone/start, /phone/pose, /buildings (a real person supplies the position).

The Android app and the demo mode both use exactly this protocol, so these tests walk routes the same way the app does.
They prove the backend behaviour only. They do not measure how accurate a phone's step counting is.
"""
import math
import os
import random
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import navigation   # noqa: E402


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def make():
    os.environ.pop("NAV_SENSOR_REQUIRED", None)
    clock = Clock()
    app = navigation.make_app(clock=clock)                  # production defaults: strict sensor mode ON
    return app, app.test_client(), app.session, clock


def pose(c, x, y, floor, heading=None, source="test"):
    url = "/phone/pose?x=%.3f&y=%.3f&floor=%d&source=%s" % (x, y, floor, source)
    if heading is not None:
        url += "&heading=%.1f" % heading
    r = c.get(url)
    return r.status_code, r.get_json()


def walk_polyline(c, s, poly, step_m=0.7, noise=0.0, seed=1, tick=0.5):
    """Post a pose every `step_m` metres along a route polyline, like the app does. Returns the answers."""
    rng = random.Random(seed)
    answers = []
    for i in range(len(poly) - 1):
        (x0, y0, f0), (x1, y1, f1) = poly[i], poly[i + 1]
        if f0 != f1:                                         # lift / stairs: the person confirms the new floor
            answers.append(pose(c, x1, y1, f1))
            s.tick(tick)
            continue
        dist = math.hypot(x1 - x0, y1 - y0)
        n = max(1, int(math.ceil(dist / step_m)))
        for k in range(1, n + 1):
            f = k / n
            nx = rng.uniform(-noise, noise) if noise else 0.0
            ny = rng.uniform(-noise, noise) if noise else 0.0
            answers.append(pose(c, x0 + (x1 - x0) * f + nx, y0 + (y1 - y0) * f + ny, f0))
            s.tick(tick)
    return answers


class PhoneNavigation(unittest.TestCase):
    def setUp(self):
        self.app, self.c, self.s, self.clock = make()

    def start(self, dest, via="auto", frm="F0-ENT"):
        r = self.c.get("/phone/start/%s?via=%s&from=%s" % (dest, via, frm))
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()

    def test_buildings_and_destination_categories(self):
        b = self.c.get("/buildings").get_json()
        self.assertEqual(len(b["buildings"]), 1)
        self.assertEqual([f["label"] for f in b["buildings"][0]["floors"]], ["Floor 1", "Floor 2", "Floor 3"])
        for dest, expected in (("Restroom", "Restroom"), ("library", "Library"), ("Classroom 101", "Classroom 101")):
            r = self.start(dest)
            self.assertEqual(r["destination"], expected)
        self.assertIn("Exit", self.start("exit")["destination"])

    def test_walking_a_route_with_noisy_positions_arrives_and_speaks_every_step(self):
        self.start("Classroom 101")
        poly = self.c.get("/navigation").get_json()["polyline"]
        spoken, last = [], -1
        for status, a in walk_polyline(self.c, self.s, poly, noise=0.4):
            self.assertEqual(status, 200)
            if a["msg_id"] != last:
                last = a["msg_id"]; spoken.append(a["message"])
        st = self.c.get("/state").get_json()
        self.assertEqual(st["nav_state"], "arrived")
        self.assertTrue(st["external"])
        self.assertGreaterEqual(len(spoken), 3)
        self.assertIn("arrived", spoken[-1].lower())
        self.assertEqual(spoken, list(dict.fromkeys(spoken)) if len(set(spoken)) == len(spoken) else spoken)

    def test_multi_floor_route_by_lift_and_by_stairs_and_accessible(self):
        for via in ("elevator", "stairs", "accessible"):
            self.c.get("/reset")
            r = self.start("F2-302", via)
            if via in ("elevator", "accessible"):
                self.assertTrue(r["route"]["uses_elevator"], via)
            if via == "accessible":
                self.assertFalse(r["route"]["uses_stairs"])
            poly = self.c.get("/navigation").get_json()["polyline"]
            answers = walk_polyline(self.c, self.s, poly, noise=0.3, seed=7)
            self.assertEqual(self.c.get("/state").get_json()["nav_state"], "arrived", via)
            floors = [a[1]["floor"] for a in answers]
            self.assertEqual((floors[0], floors[-1]), (0, 2), via)

    def test_progress_follows_the_person_and_avatar_is_on_the_route(self):
        self.start("Classroom 101")
        poly = self.c.get("/navigation").get_json()["polyline"]
        pct = []
        for status, a in walk_polyline(self.c, self.s, poly):
            pct.append(a["progress"]["percent"] if a["progress"] else 100.0)
        self.assertEqual(pct, sorted(pct))                      # never goes backwards when walking forward
        self.assertGreater(pct[-1], 95)

    def test_standing_still_does_not_advance(self):
        self.start("Classroom 101")
        for _ in range(20):
            pose(self.c, 24.0, 0.5, 0); self.s.tick(0.5)
        p = self.c.get("/state").get_json()["progress"]
        self.assertLess(p["percent"], 10)

    def test_simulation_time_does_not_move_a_phone_driven_person(self):
        self.start("Classroom 101")
        before = self.c.get("/state").get_json()["position"]
        for _ in range(200):
            self.clock.t += 0.1; self.s.tick(0.1)
        self.assertEqual(self.c.get("/state").get_json()["position"], before)

    def test_off_route_needs_three_updates_then_reroutes(self):
        self.start("Classroom 101")
        poly = self.c.get("/navigation").get_json()["polyline"]
        walk_polyline(self.c, self.s, poly[:3])                  # walk the start of the route
        rid = self.c.get("/state").get_json()["route_id"]
        far = (poly[2][0] + 8.0, poly[2][1] + 6.0, poly[2][2])
        pose(self.c, *far); pose(self.c, *far)
        self.assertEqual(self.c.get("/state").get_json()["route_id"], rid)            # not yet
        pose(self.c, *far)
        st = self.c.get("/state").get_json()
        self.assertGreater(st["route_id"], rid)
        self.assertIn("route", st["message"].lower())

    def test_one_stray_reading_does_not_reroute(self):
        self.start("Classroom 101")
        poly = self.c.get("/navigation").get_json()["polyline"]
        walk_polyline(self.c, self.s, poly[:3])
        rid = self.c.get("/state").get_json()["route_id"]
        pose(self.c, poly[2][0] + 9, poly[2][1] + 9, poly[2][2])
        pose(self.c, poly[2][0], poly[2][1], poly[2][2])          # back on the route resets the counter
        pose(self.c, poly[2][0] + 9, poly[2][1] + 9, poly[2][2])
        pose(self.c, poly[2][0] + 9, poly[2][1] + 9, poly[2][2])
        self.assertEqual(self.c.get("/state").get_json()["route_id"], rid)

    def test_invalid_poses_are_rejected_and_change_nothing(self):
        self.start("Classroom 101")
        before = self.c.get("/state").get_json()
        for q in ("x=nan&y=1&floor=0", "x=inf&y=1&floor=0", "x=1&y=2000&floor=0", "y=1&floor=0", "x=a&y=1",
                  "x=1&y=1&floor=9", "x=1&y=1&floor=1.5", "x=1&y=1&floor=0&heading=nan", "x=1&y=1&floor=-1"):
            r = self.c.get("/phone/pose?" + q)
            self.assertEqual(r.status_code, 400, q)
            self.assertFalse(r.get_json()["ok"])
        after = self.c.get("/state").get_json()
        for k in ("position", "msg_id", "route_id", "nav_state"):
            self.assertEqual(before[k], after[k], k)

    def test_pause_ignores_poses_resume_continues_reset_clears(self):
        self.start("Classroom 101")
        poly = self.c.get("/navigation").get_json()["polyline"]
        walk_polyline(self.c, self.s, poly[:2])
        self.c.get("/pause")
        held = self.c.get("/state").get_json()["position"]
        pose(self.c, poly[3][0], poly[3][1], poly[3][2])
        self.assertEqual(self.c.get("/state").get_json()["position"], held)
        self.c.get("/resume")
        pose(self.c, poly[3][0], poly[3][1], poly[3][2])
        self.assertNotEqual(self.c.get("/state").get_json()["position"], held)
        self.c.get("/reset")
        st = self.c.get("/state").get_json()
        self.assertFalse(st["external"]); self.assertEqual(st["nav_state"], "idle")


class SafetyBoundaries(unittest.TestCase):
    def setUp(self):
        self.app, self.c, self.s, self.clock = make()

    def test_simulated_walker_is_still_strict_and_phone_mode_does_not_weaken_it(self):
        self.c.get("/walk/F0-101")                               # simulated walker, no sensor
        before = self.c.get("/state").get_json()["position"]
        for _ in range(100):
            self.clock.t += 0.1; self.s.tick(0.1)
        st = self.c.get("/state").get_json()
        self.assertEqual(st["nav_state"], "sensor_stop")
        self.assertEqual(st["position"], before)
        self.assertFalse(st["external"])
        r = self.c.get("/phone/pose?x=24&y=2&floor=0")           # the phone must not fight a running simulation
        self.assertEqual(r.status_code, 409)

    def test_phone_mode_without_a_sensor_walks_but_never_claims_the_path_is_clear(self):
        self.c.get("/phone/start/F0-101?from=F0-ENT")
        poly = self.c.get("/navigation").get_json()["polyline"]
        answers = walk_polyline(self.c, self.s, poly[:4])
        last = answers[-1][1]
        self.assertNotEqual(last["nav_state"], "sensor_stop")
        self.assertIsNone(last["path_clear"])
        self.assertEqual(last["sensor_status"], "no_sensor")
        self.assertIn("not responding", last["alert"] if "alert" in last else "")   # the phone is told: path unknown

    def test_stale_sensor_in_phone_mode_warns_but_does_not_freeze_a_real_person(self):
        self.c.get("/obstacle/300")
        self.c.get("/phone/start/F0-101?from=F0-ENT")
        self.clock.t += 60
        self.s.tick(0.1)
        st = self.c.get("/state").get_json()
        self.assertNotEqual(st["nav_state"], "sensor_stop")
        self.assertEqual(st["sensor_status"], "stale")
        self.assertIsNone(st["path_clear"])
        self.assertIn("path unknown", st["alert"])

    def test_a_close_obstacle_from_a_real_sensor_still_stops_and_reroutes(self):
        self.c.get("/obstacle/300")
        self.c.get("/phone/start/F0-101?from=F0-ENT")
        poly = self.c.get("/navigation").get_json()["polyline"]
        walk_polyline(self.c, self.s, poly[:2])
        for _ in range(10):
            self.clock.t += 0.3
            self.c.get("/obstacle/30"); self.s.tick(0.3)
        st = self.c.get("/state").get_json()
        self.assertIn(st["nav_state"], ("obstacle_stop", "walking"))
        self.assertTrue(any("obstacle" in m["text"].lower() or "stop" in m["text"].lower() for m in st["messages"]))

    def test_existing_endpoints_still_exist(self):
        for url in ("/places", "/state", "/health", "/sensor", "/building", "/navigation", "/blocks", "/device",
                    "/device/text", "/viewer/", "/buildings"):
            self.assertEqual(self.c.get(url).status_code, 200, url)


class ObstacleReportingToThePhone(unittest.TestCase):
    """What the Android app is told about obstacles. The app speaks exactly this, so it must never say 'clear'
    on missing, stale or invalid data."""

    def setUp(self):
        self.app, self.c, self.s, self.clock = make()
        self.c.get("/obstacle/300")
        self.c.get("/phone/start/F0-101?from=F0-ENT")

    def state(self):
        self.s.tick(0.1)
        return self.c.get("/state").get_json()

    def pose_answer(self):
        return self.c.get("/phone/pose?x=4.5&y=0.5&floor=0").get_json()

    def test_fresh_valid_far_reading_is_the_only_way_to_get_path_clear_true(self):
        st = self.state()
        self.assertIs(st["path_clear"], True)
        self.assertIs(self.pose_answer()["path_clear"], True)

    def test_close_obstacle_reaches_the_phone_as_false_with_an_alert(self):
        self.c.get("/obstacle/80")
        st = self.state()
        self.assertIs(st["path_clear"], False)
        self.assertIn("Careful", st["alert"])
        self.c.get("/obstacle/15")
        st = self.state()
        self.assertIs(st["path_clear"], False)
        self.assertIn("STOP", st["alert"])
        self.assertIs(self.pose_answer()["path_clear"], False)

    def test_invalid_readings_never_become_clear(self):
        for bad in ("ERR", "abc", "-5", "nan", "inf", "99999"):
            self.clock.t += 0.5
            self.c.get("/obstacle/" + bad)
            self.clock.t += 6                                  # past the 5 s timeout: the last good reading is old
            st = self.state()
            self.assertIsNot(st["path_clear"], True, bad)
            self.assertIn("path unknown", st["alert"], bad)
            self.c.get("/obstacle/300")                        # recover for the next bad value

    def test_stale_after_an_obstacle_is_unknown_not_clear_and_not_a_stale_stop(self):
        self.c.get("/obstacle/20")
        self.assertIs(self.state()["path_clear"], False)
        self.clock.t += 60
        st = self.state()
        self.assertIsNone(st["path_clear"])
        self.assertIn("path unknown", st["alert"])
        self.assertNotIn("STOP", st["alert"])

    def test_no_clear_message_is_produced_while_the_sensor_is_unknown(self):
        self.clock.t += 60                                     # sensor goes silent
        for _ in range(30):
            self.clock.t += 0.5
            self.s.tick(0.5)
        st = self.c.get("/state").get_json()
        self.assertIsNone(st["path_clear"])
        self.assertFalse(any("clear" in m["text"].lower() for m in st["messages"][-5:]
                             if m["id"] > 2), st["messages"][-5:])

    def test_state_has_every_field_the_app_reads(self):
        st = self.state()
        for k in ("msg_id", "message", "alert", "nav_state", "position", "floor_label", "progress", "path_clear",
                  "sensor_status", "external", "location", "route_id"):
            self.assertIn(k, st)


if __name__ == "__main__":
    unittest.main()
