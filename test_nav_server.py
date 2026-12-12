"""
test_nav_server.py - tests for navigation.py (API) and nav_session.py (walking simulation).

Run:  py test_nav_server.py
Needs Flask (already used by your project). The simulation is driven with exact time steps,
so the tests are fast and repeatable.
"""
import math
import os
import sys
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import navigation   # noqa: E402

WALK = 1.2


def fresh(speed=1.0):
    # Deliberate opt-out of strict sensor mode: these tests exercise routing and movement, not sensor safety.
    # (Strict-by-default behaviour is tested in test_nav_sensor.py.)
    app = navigation.make_app(speed=speed, sensor_required=False)
    return app, app.test_client(), app.session


def jget(c, url, method="get"):
    r = getattr(c, method)(url)
    return r.status_code, r.get_json()


def snap(s):
    return {"x": s.pos["x"], "y": s.pos["y"], "z": s.pos["z"], "ff": s.pos["floor_float"],
            "floor": s.pos["floor"], "ps": s.pos["state"], "nav": s._nav_state(), "t": s.sim_time}


def run(s, seconds, dt=0.1, until=None, rec=None):
    """Tick the session. Returns True if `until` became true."""
    for _ in range(int(round(seconds / dt))):
        s.tick(dt)
        if rec is not None:
            rec.append(snap(s))
        if until is not None and until(s):
            return True
    return False if until is not None else None


def finish(s, limit=600.0, dt=0.1, rec=None):
    return run(s, limit, dt, until=lambda x: not x.nav_active, rec=rec)


def texts(s):
    return [m["text"] for m in s.messages]


def at(s, x_max=None, x_min=None):
    p = s.pos
    return p["state"] == "walking" and p["floor"] == 0 and abs(p["y"] - 10.0) < 1e-6 and \
        (x_max is None or p["x"] <= x_max) and (x_min is None or p["x"] >= x_min)


# =====================================================================================
class LegacyEndpoints(unittest.TestCase):
    """The endpoints that the existing phone app and bridge.py use."""

    def setUp(self):
        self.app, self.c, self.s = fresh()

    def test_places_is_a_list_of_strings(self):
        code, d = jget(self.c, "/places")
        self.assertEqual(code, 200)
        self.assertTrue(d["ok"])
        self.assertTrue(all(isinstance(p, str) for p in d["places"]))
        for name in ("Main Entrance", "Reception", "Classroom 101", "Library", "Computer Lab 301", "Restroom"):
            self.assertIn(name, d["places"])
        self.assertEqual(len(d["places"]), len(set(d["places"])))           # no duplicates
        self.assertTrue(all("id" in i and "floor_number" in i for i in d["items"]))

    def test_state_has_every_field_the_phone_app_reads(self):
        code, d = jget(self.c, "/state")
        self.assertEqual(code, 200)
        for k in ("location", "obstacle_cm", "alert", "walking", "destination", "message", "msg_id"):
            self.assertIn(k, d)
        self.assertIsInstance(d["location"], str)
        self.assertIsInstance(d["obstacle_cm"], int)
        self.assertIsInstance(d["msg_id"], int)
        self.assertIs(d["walking"], False)
        self.assertIsNone(d["destination"])
        self.assertEqual(d["location"], "Reception")                         # the start is the main entrance

    def test_obstacle_endpoint_for_proteus(self):
        # exactly what bridge.py does: GET /obstacle/<cm>
        for cm, alert in ((300, ""), (150, ""), (99, "Careful, obstacle ahead"), (80, "Careful, obstacle ahead"),
                          (50, "Careful, obstacle ahead"), (49, "STOP! Obstacle very close"),
                          (30, "STOP! Obstacle very close"), (0, "STOP! Obstacle very close"), (300, "")):
            code, d = jget(self.c, "/obstacle/%d" % cm)
            self.assertEqual(code, 200)
            self.assertTrue(d["ok"])
            self.assertEqual(d["obstacle_cm"], cm)
            _, st = jget(self.c, "/state")
            self.assertEqual(st["obstacle_cm"], cm)
            self.assertEqual(st["alert"], alert)
        self.assertEqual(self.c.post("/obstacle/120").status_code, 200)
        # Phase 3 (sensor validation): out-of-range and non-numeric readings are rejected with 400 (was: clamped / 404)
        self.assertEqual(self.c.get("/obstacle/99999999999").status_code, 400)
        self.assertEqual(self.c.get("/obstacle/abc").status_code, 400)
        self.assertEqual(self.c.get("/state").get_json()["obstacle_cm"], 120)   # the rejected values changed nothing

    def test_route_returns_steps_as_text_list(self):
        code, d = jget(self.c, "/route/Classroom%20101")
        self.assertEqual(code, 200)
        self.assertTrue(all(isinstance(t, str) for t in d["steps"]))
        self.assertEqual(d["steps"][-1], "You have arrived at Classroom 101")
        code, d = jget(self.c, "/route/Nowhere")
        self.assertEqual(code, 404)
        self.assertEqual(d["steps"], [])
        self.assertFalse(d["ok"])
        jget(self.c, "/move/Reception")
        code, d = jget(self.c, "/route/Reception")                           # already there
        self.assertEqual(d["steps"], ["You are already at Reception"])

    def test_walk_stop_and_move(self):
        code, d = jget(self.c, "/walk/Library")
        self.assertEqual(code, 200)
        self.assertTrue(d["walking"])
        self.assertEqual(d["destination"], "Library")
        _, st = jget(self.c, "/state")
        self.assertTrue(st["walking"])
        self.assertEqual(st["destination"], "Library")
        self.assertTrue(st["message"].startswith("Starting. "))
        id1 = st["msg_id"]
        code, d = jget(self.c, "/stop")
        self.assertEqual(d["walking"], False)
        _, st = jget(self.c, "/state")
        self.assertFalse(st["walking"])
        self.assertEqual(st["message"], "Walking stopped")
        self.assertGreater(st["msg_id"], id1)
        code, d = jget(self.c, "/move/Library")
        self.assertEqual(d["location"], "Library")
        _, st = jget(self.c, "/state")
        self.assertEqual(st["location"], "Library")
        self.assertEqual(st["floor"], 1)
        self.assertEqual(st["message"], "You are at Library")
        code, d = jget(self.c, "/walk/Library")                              # already there
        self.assertFalse(d["walking"])
        self.assertEqual(d["message"], "You are already at Library")
        code, d = jget(self.c, "/move/Nowhere")
        self.assertEqual(code, 404)

    def test_walk_with_names_the_old_app_can_send(self):
        for name in ("Library", "Restroom", "Elevator A", "West Stairs", "Computer Lab 302", "Emergency Exit East"):
            app, c, s = fresh()
            code, d = jget(c, "/walk/" + name.replace(" ", "%20"))
            self.assertEqual(code, 200, name)
            self.assertTrue(finish(s), name)
            self.assertTrue(s.arrived, name)
            self.assertTrue(s.message.startswith("You have arrived at"), name)

    def test_every_answer_is_json_with_ok(self):
        for url in ("/places", "/state", "/route/Library", "/walk/Library", "/stop", "/move/Reception",
                    "/obstacle/200", "/health", "/blocks", "/navigation", "/speed", "/building"):
            r = self.c.get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertTrue(r.is_json, url)
            self.assertTrue(r.get_json()["ok"], url)
            self.assertEqual(r.headers.get("Access-Control-Allow-Origin"), "*")


# =====================================================================================
class Scenarios(unittest.TestCase):
    def test_1_entrance_to_classroom_101(self):
        app, c, s = fresh()
        jget(c, "/walk/Classroom%20101")
        rec = []
        self.assertTrue(finish(s, rec=rec))
        self.assertIsNone(jget(c, "/state")[1]["destination"])
        self.assertEqual(s.pos["floor"], 0)
        self.assertAlmostEqual(s.pos["x"], 4.5, places=6)
        self.assertAlmostEqual(s.pos["y"], 4.25, places=6)
        _, st = jget(c, "/state")
        self.assertEqual(st["location"], "Classroom 101")
        self.assertEqual(st["nav_state"], "arrived")
        self.assertEqual(st["message"], "You have arrived at Classroom 101")
        self.assertAlmostEqual(s.sim_time, 29.0, delta=0.2)                  # 34.75 m at 1.2 m/s
        t = texts(s)
        self.assertEqual(t[0], "Starting. Walk straight 10 meters")
        self.assertTrue(t[1].startswith("Turn left and walk 20 meters. You pass"))
        self.assertEqual(t[2], "Turn left and walk 6 meters to Classroom 101")
        self.assertEqual(t[3], "You have arrived at Classroom 101")

    def test_2_library_floor2_to_computer_lab_floor3(self):
        app, c, s = fresh()
        jget(c, "/move/Library")
        code, d = jget(c, "/walk/Computer%20Lab%20302")
        self.assertEqual(code, 200)
        self.assertEqual(d["route"]["floors"], [2, 3])
        rec = []
        self.assertTrue(finish(s, rec=rec))
        self.assertEqual(s.pos["floor"], 2)
        _, st = jget(c, "/state")
        self.assertEqual(st["location"], "Computer Lab 302")
        self.assertEqual(st["floor_label"], "Floor 3")
        t = texts(s)
        self.assertIn("Waiting for the elevator", t)
        self.assertTrue(any(x.startswith("Take Elevator ") and x.endswith("up to Floor 3") for x in t), t)
        self.assertTrue(any(x.startswith("You are on Floor 3. Leave the elevator") for x in t), t)
        states = [r["ps"] for r in rec]
        self.assertIn("waiting_elevator", states)
        self.assertIn("riding_elevator", states)

    def test_3_office_to_reception(self):
        app, c, s = fresh()
        jget(c, "/move/Office%20105")
        jget(c, "/walk/Reception")
        self.assertTrue(finish(s))
        _, st = jget(c, "/state")
        self.assertEqual(st["location"], "Reception")
        self.assertAlmostEqual(s.sim_time, 22.3, delta=0.3)

    def test_4_elevator_between_floors(self):
        app, c, s = fresh()
        jget(c, "/move/Classroom%20101")
        code, d = jget(c, "/walk/Classroom%20304?via=elevator")
        self.assertEqual(d["mode"], "elevator")
        self.assertTrue(d["route"]["uses_elevator"])
        self.assertFalse(d["route"]["uses_stairs"])
        rec = []
        self.assertTrue(finish(s, rec=rec))
        states = [r["ps"] for r in rec]
        self.assertNotIn("on_stairs", states)
        wait = states.count("waiting_elevator") * 0.1
        ride = states.count("riding_elevator") * 0.1
        self.assertAlmostEqual(wait, 15.0, delta=0.3)                        # waits for the lift
        self.assertAlmostEqual(ride, 6.0, delta=0.3)                         # 2 floors x 3 s
        ff = [r["ff"] for r in rec]
        self.assertTrue(all(b >= a - 1e-9 for a, b in zip(ff, ff[1:])))      # floor number only rises
        self.assertEqual(s.pos["floor"], 2)
        _, st = jget(c, "/state")
        self.assertEqual(st["location"], "Classroom 304")

    def test_5_stairs_between_floors(self):
        app, c, s = fresh()
        jget(c, "/move/Classroom%20101")
        code, d = jget(c, "/walk/Classroom%20304?via=stairs")
        self.assertTrue(d["route"]["uses_stairs"])
        self.assertFalse(d["route"]["uses_elevator"])
        self.assertIn("Take the West Stairs up to Floor 3", d["route"]["steps"])
        rec = []
        self.assertTrue(finish(s, rec=rec))
        states = [r["ps"] for r in rec]
        self.assertNotIn("riding_elevator", states)
        self.assertNotIn("waiting_elevator", states)
        self.assertAlmostEqual(states.count("on_stairs") * 0.1, 27.5, delta=0.3)   # 2 x 11 m at 0.8 m/s
        _, st = jget(c, "/state")
        self.assertEqual(st["location"], "Classroom 304")
        # and back down
        jget(c, "/walk/Classroom%20101?via=stairs")
        rec = []
        self.assertTrue(finish(s, rec=rec))
        self.assertTrue(any("Take the West Stairs down to Floor 1" == t for t in texts(s)))
        self.assertEqual(s.pos["floor"], 0)

    def test_options_lists_stairs_and_elevator_separately(self):
        app, c, s = fresh()
        jget(c, "/move/Classroom%20101")
        _, d = jget(c, "/options/Classroom%20304")
        o = d["options"]
        self.assertTrue(o["stairs"]["uses_stairs"] and not o["stairs"]["uses_elevator"])
        self.assertTrue(o["elevator"]["uses_elevator"] and not o["elevator"]["uses_stairs"])
        self.assertAlmostEqual(o["auto"]["time_s"], min(o["stairs"]["time_s"], o["elevator"]["time_s"]), places=1)
        code, d = jget(c, "/options/Nowhere")
        self.assertEqual(code, 404)
        code, d = jget(c, "/walk/Library?via=banana")
        self.assertEqual(code, 400)

    def test_all_three_floors_every_place_can_be_reached(self):
        """From the entrance to every place, then between floors in both directions with both options."""
        app, c, s = fresh()
        places = [p["name"] for p in c.get("/places").get_json()["items"]]
        ids = [p["id"] for p in c.get("/places").get_json()["items"]]
        for pid in ids:
            if pid == "F0-ENT":
                continue                                                      # the start itself
            jget(c, "/reset")
            code, d = jget(c, "/walk/" + pid)
            self.assertEqual(code, 200, pid)
            self.assertTrue(finish(s, dt=0.5), pid)
            self.assertTrue(s.arrived, pid)
            self.assertEqual(s.pos["floor"], app.session.b.nodes["N:" + pid].floor if ("N:" + pid) in app.session.b.nodes
                             else app.session.b.nodes[app.session.e.places_by_id[pid].node].floor, pid)
        for mode in ("auto", "stairs", "elevator"):
            for a, b in (("F0-101", "F1-201"), ("F1-201", "F2-301"), ("F2-304", "F0-104"), ("F2-302", "F1-LIB"),
                         ("F1-LIB", "F0-REC")):
                jget(c, "/reset?to=" + a)
                code, d = jget(c, "/walk/%s?via=%s" % (b, mode))
                self.assertEqual(code, 200, (a, b, mode))
                self.assertTrue(finish(s, dt=0.5), (a, b, mode))
                self.assertTrue(s.arrived, (a, b, mode))
        self.assertEqual(len(places), len(ids))


# =====================================================================================
class Movement(unittest.TestCase):
    def test_movement_is_smooth_including_floor_changes(self):
        dt = 0.1
        trips = (("Main Entrance", "Classroom 101", "auto"), ("Library", "Computer Lab 302", "auto"),
                 ("Classroom 101", "Classroom 304", "elevator"), ("Classroom 101", "Classroom 304", "stairs"),
                 ("Computer Lab 301", "Main Entrance", "auto"))
        for start, goal, mode in trips:
            app, c, s = fresh()
            jget(c, "/reset?to=" + start.replace(" ", "%20"))
            jget(c, "/walk/%s?via=%s" % (goal.replace(" ", "%20"), mode))
            rec = [snap(s)]
            self.assertTrue(finish(s, dt=dt, rec=rec), (start, goal))
            worst = 0.0
            for a, b in zip(rec, rec[1:]):
                d = math.sqrt((b["x"] - a["x"]) ** 2 + (b["y"] - a["y"]) ** 2 + (b["z"] - a["z"]) ** 2)
                worst = max(worst, d)
            self.assertLessEqual(worst, WALK * dt + 1e-6, "%s -> %s jumped %.3f m" % (start, goal, worst))
            self.assertGreater(len(rec), 100)

    def test_pause_resume_reset(self):
        app, c, s = fresh()
        jget(c, "/walk/Classroom%20101")
        run(s, 6)
        before = (s.pos["x"], s.pos["y"])
        code, d = jget(c, "/pause")
        self.assertEqual(d["nav_state"], "paused")
        self.assertEqual(d["message"], "Navigation paused")
        run(s, 8)
        self.assertEqual((s.pos["x"], s.pos["y"]), before)                   # frozen while paused
        _, st = jget(c, "/state")
        self.assertFalse(st["walking"])
        self.assertTrue(st["paused"])
        self.assertEqual(st["nav_state"], "paused")
        self.assertEqual(jget(c, "/pause")[0], 200)                          # pausing twice is harmless
        code, d = jget(c, "/resume")
        self.assertEqual(d["message"], "Navigation resumed")
        run(s, 3)
        self.assertNotEqual((s.pos["x"], s.pos["y"]), before)                # moving again
        self.assertTrue(finish(s))
        self.assertTrue(s.arrived)
        # reset in the middle of a new trip, with a manual block present
        jget(c, "/walk/Classroom%20304")
        run(s, 5)
        jget(c, "/block?floor=0&from=30&to=40")
        self.assertTrue(c.get("/blocks").get_json()["blocks"])
        code, d = jget(c, "/reset")
        self.assertEqual(d["nav_state"], "idle")
        self.assertEqual(d["location"], "Reception")
        self.assertTrue(d["message"].startswith("Navigation reset. You are at"))
        _, st = jget(c, "/state")
        self.assertFalse(st["walking"])
        self.assertEqual(st["blocked"], [])
        self.assertEqual(st["floor"], 0)
        self.assertEqual(jget(c, "/reset?to=Library")[1]["location"], "Library")
        self.assertEqual(jget(c, "/pause")[0], 409)                          # nothing to pause now
        self.assertEqual(jget(c, "/resume")[0], 409)
        self.assertEqual(jget(c, "/recalculate")[0], 409)

    def test_speed_setting_changes_the_clock_factor_only(self):
        app, c, s = fresh()
        self.assertEqual(jget(c, "/speed/5")[1]["speed"], 5.0)
        self.assertEqual(s.speed, 5.0)
        self.assertEqual(jget(c, "/speed/abc")[0], 400)
        self.assertEqual(jget(c, "/speed/0")[0], 400)

    def test_recalculate_can_switch_between_stairs_and_elevator(self):
        app, c, s = fresh()
        jget(c, "/move/Classroom%20101")
        jget(c, "/walk/Classroom%20304?via=stairs")
        run(s, 3)
        code, d = jget(c, "/recalculate?via=elevator")
        self.assertEqual(d["mode"], "elevator")
        self.assertTrue(s.route.uses_elevator and not s.route.uses_stairs)
        self.assertTrue(finish(s))
        self.assertEqual(s.pos["floor"], 2)

    def test_progress_information(self):
        app, c, s = fresh()
        jget(c, "/walk/Classroom%20101")
        run(s, 14.5)
        _, st = jget(c, "/state")
        p = st["progress"]
        self.assertAlmostEqual(p["percent"], 50.0, delta=3.0)
        self.assertGreater(p["eta_s"], 10)
        self.assertEqual(p["steps_total"], 3)
        self.assertEqual(st["position"]["state"], "walking")
        finish(s)
        self.assertEqual(jget(c, "/state")[1]["progress"]["percent"], 100.0)


# =====================================================================================
class Obstacles(unittest.TestCase):
    def test_short_obstacle_stops_the_person_then_the_walk_continues(self):
        app, c, s = fresh()
        jget(c, "/walk/Classroom%20101")
        self.assertTrue(run(s, 60, until=lambda x: at(x, x_max=17.0)))
        jget(c, "/obstacle/30")
        run(s, 0.2)
        frozen = (s.pos["x"], s.pos["y"])
        self.assertEqual(s.message, "Stop. Obstacle very close. Waiting")
        self.assertEqual(s._nav_state(), "obstacle_stop")
        run(s, 2.0)                                                           # shorter than the block time
        self.assertEqual((s.pos["x"], s.pos["y"]), frozen)
        self.assertEqual(s.e.blocked, {})
        _, st = jget(c, "/state")
        self.assertTrue(st["walking"])                                        # the navigation is still active
        self.assertEqual(st["alert"], "STOP! Obstacle very close")
        jget(c, "/obstacle/300")
        run(s, 0.2)
        self.assertEqual(s.message, "The way is clear. Continue")
        self.assertTrue(finish(s))
        self.assertTrue(s.arrived)
        self.assertEqual(s.pos["floor"], 0)
        self.assertEqual(s.e.blocked, {})

    def test_careful_zone_slows_down_but_does_not_stop(self):
        app, c, s = fresh()
        jget(c, "/walk/Classroom%20101")
        run(s, 10)
        d0 = s.pos["distance_m"]
        run(s, 5)
        normal = s.pos["distance_m"] - d0
        jget(c, "/obstacle/80")
        d1 = s.pos["distance_m"]
        run(s, 5)
        slow = s.pos["distance_m"] - d1
        self.assertAlmostEqual(slow / normal, 0.5, delta=0.08)
        self.assertEqual(s.e.blocked, {})

    def test_long_obstacle_blocks_the_corridor_and_a_new_route_is_used(self):
        app, c, s = fresh()
        jget(c, "/walk/Classroom%20101")
        self.assertTrue(run(s, 60, until=lambda x: at(x, x_max=17.0, x_min=15.0)))
        rid = s.route_id
        jget(c, "/obstacle/30")
        run(s, 3.5)
        self.assertEqual(len(s.e.blocked), 1)
        edge, reason = list(s.e.blocked.items())[0]
        self.assertEqual(reason, "obstacle")
        self.assertEqual(s.e.b.edges[edge].type, "corridor")
        self.assertEqual(s.e.b.nodes[s.e.b.edges[edge].a].floor, 0)
        self.assertGreater(s.route_id, rid)                                   # the route was recalculated
        self.assertTrue(any(t.startswith("The way is blocked. New route calculated.") for t in texts(s)))
        _, st = jget(c, "/state")
        self.assertEqual(st["blocked"][0]["reason"], "obstacle")
        self.assertTrue(s.route.uses_elevator and s.route.uses_stairs)
        for seg in s.route.segments:
            self.assertNotEqual(seg["edge"], edge)                            # the new route avoids the block
        # the obstacle sensor still reads 30 cm: the person walks away on the new route and is not stuck
        rec = []
        self.assertTrue(finish(s, rec=rec))
        self.assertTrue(s.arrived)
        self.assertIn(1, set(r["floor"] for r in rec))                        # detour through Floor 2
        self.assertEqual(s.pos["floor"], 0)
        self.assertEqual(len(s.e.blocked), 1)                                 # still blocked until the obstacle clears
        # the obstacle goes away: the corridor is restored
        jget(c, "/obstacle/300")
        run(s, 0.2)
        self.assertEqual(s.e.blocked, {})
        self.assertEqual(jget(c, "/state")[1]["blocked"], [])

    def test_obstacle_cleared_soon_after_blocking_restores_the_short_route(self):
        app, c, s = fresh()
        jget(c, "/walk/Classroom%20101")
        self.assertTrue(run(s, 60, until=lambda x: at(x, x_max=17.0, x_min=15.0)))
        jget(c, "/obstacle/30")
        run(s, 3.5)
        self.assertTrue(s.route.uses_elevator)                                # detour chosen
        jget(c, "/obstacle/300")
        run(s, 0.2)
        self.assertEqual(s.e.blocked, {})
        self.assertFalse(s.route.uses_elevator)                               # back to the direct corridor
        self.assertTrue(any(t.startswith("The corridor is clear. Updated route.") for t in texts(s)))
        self.assertTrue(finish(s))
        self.assertTrue(s.arrived)

    def test_obstacle_with_no_other_route_waits_then_continues(self):
        app, c, s = fresh()
        jget(c, "/reset?to=Classroom%20101")
        jget(c, "/walk/Reception")
        run(s, 1.0)                                                           # inside the room, still walking
        self.assertEqual(s.pos["state"], "walking")
        jget(c, "/obstacle/30")
        run(s, 3.5)
        self.assertEqual(s._nav_state(), "blocked_waiting")                   # a room has only one door
        self.assertTrue(any(t.startswith("Path blocked and there is no other route") for t in texts(s)))
        frozen = (s.pos["x"], s.pos["y"])
        run(s, 10)
        self.assertEqual((s.pos["x"], s.pos["y"]), frozen)
        _, st = jget(c, "/state")
        self.assertTrue(st["walking"])
        jget(c, "/obstacle/300")
        run(s, 0.2)
        self.assertEqual(s.e.blocked, {})
        self.assertNotEqual(s._nav_state(), "blocked_waiting")
        self.assertTrue(finish(s))
        self.assertTrue(s.arrived)
        self.assertEqual(jget(c, "/state")[1]["location"], "Reception")

    def test_obstacle_is_ignored_in_lift_and_on_stairs_and_when_idle(self):
        app, c, s = fresh()
        jget(c, "/obstacle/20")
        run(s, 10)
        self.assertEqual(s.e.blocked, {})                                     # idle: nothing to block
        jget(c, "/obstacle/300")
        jget(c, "/move/Classroom%20101")
        jget(c, "/walk/Classroom%20304?via=stairs")
        self.assertTrue(run(s, 120, until=lambda x: x.pos["state"] == "on_stairs"))
        jget(c, "/obstacle/20")
        ff0 = s.pos["floor_float"]
        run(s, 5)
        self.assertGreater(s.pos["floor_float"], ff0)                         # still climbing
        self.assertEqual(s.e.blocked, {})

    def test_obstacle_on_one_floor_does_not_block_other_floors(self):
        app, c, s = fresh()
        jget(c, "/walk/Classroom%20101")
        run(s, 60, until=lambda x: at(x, x_max=17.0, x_min=15.0))
        jget(c, "/obstacle/30")
        run(s, 3.5)
        floors = {s.e.b.nodes[s.e.b.edges[e].a].floor for e in s.e.blocked}
        self.assertEqual(floors, {0})


# =====================================================================================
class Blocking(unittest.TestCase):
    def test_manual_block_changes_the_route_and_unblock_restores_it(self):
        app, c, s = fresh()
        code, base = jget(c, "/route/Classroom%20101")
        code, d = jget(c, "/block?floor=0&from=14&to=20")
        self.assertEqual(code, 200)
        self.assertTrue(d["blocked"])
        code, alt = jget(c, "/route/Classroom%20101")
        self.assertEqual(code, 200)
        self.assertTrue(any(t.startswith("Take Elevator") for t in alt["steps"]))
        self.assertTrue(any(t.startswith("Take the West Stairs down") for t in alt["steps"]))
        self.assertGreater(alt["route"]["length_m"], base["route"]["length_m"])
        _, o = jget(c, "/options/Classroom%20101")
        self.assertGreater(o["options"]["auto"]["time_s"], 29.5)
        code, bl = jget(c, "/blocks")
        self.assertTrue(all(b["reason"] == "manual" for b in bl["blocks"]))
        code, d = jget(c, "/unblock")
        self.assertEqual(d["blocks"], [])
        code, again = jget(c, "/route/Classroom%20101")
        self.assertEqual(again["steps"], base["steps"])

    def test_block_while_walking_triggers_a_new_route(self):
        app, c, s = fresh()
        jget(c, "/walk/Classroom%20101")
        run(s, 5)                                                             # still in the reception
        jget(c, "/block?floor=0&from=14&to=20")
        self.assertTrue(any(t.startswith("The way is blocked. New route calculated.") for t in texts(s)))
        self.assertTrue(s.route.uses_elevator and s.route.uses_stairs)
        self.assertTrue(finish(s))
        self.assertTrue(s.arrived)
        self.assertEqual(s.pos["floor"], 0)
        self.assertAlmostEqual(s.pos["x"], 4.5, places=6)
        # manual blocks stay until they are removed
        self.assertTrue(c.get("/blocks").get_json()["blocks"])
        jget(c, "/unblock")
        self.assertEqual(c.get("/blocks").get_json()["blocks"], [])

    def test_no_route_when_every_floor_is_blocked(self):
        app, c, s = fresh()
        for f in (0, 1, 2):
            jget(c, "/block?floor=%d&from=14&to=20" % f)
        code, d = jget(c, "/walk/Classroom%20101")
        self.assertEqual(code, 409)
        self.assertFalse(d["ok"])
        self.assertFalse(c.get("/state").get_json()["walking"])
        code, d = jget(c, "/route/Classroom%20101")
        self.assertEqual(code, 409)
        self.assertEqual(d["steps"], [])
        jget(c, "/unblock")
        self.assertEqual(jget(c, "/walk/Classroom%20101")[0], 200)

    def test_block_parameter_errors(self):
        app, c, s = fresh()
        self.assertEqual(jget(c, "/block")[0], 400)
        self.assertEqual(jget(c, "/block?floor=abc&from=1&to=2")[0], 400)
        self.assertEqual(jget(c, "/block?floor=7&from=1&to=2")[0], 400)
        self.assertEqual(jget(c, "/block?floor=0&from=100&to=200")[0], 404)
        self.assertEqual(jget(c, "/block?edge=nope")[0], 404)

    def test_blocking_a_door_edge_by_id(self):
        app, c, s = fresh()
        code, d = jget(c, "/block?edge=D:F0-101~D:F0-101")
        self.assertEqual(code, 404)
        edge = "D:F0-101" if False else "N:F0-101~D:F0-101"
        self.assertEqual(jget(c, "/block?edge=" + edge)[0], 200)
        self.assertEqual(jget(c, "/walk/Classroom%20101")[0], 409)            # its only door is blocked
        jget(c, "/unblock?edge=" + edge)
        self.assertEqual(jget(c, "/walk/Classroom%20101")[0], 200)

    def test_off_route_triggers_recalculation(self):
        app, c, s = fresh()
        jget(c, "/walk/Classroom%20101")
        run(s, 4)
        code, d = jget(c, "/move/Classroom%20103")                            # a tag in the wrong room
        self.assertEqual(code, 200)
        self.assertTrue(s.message.startswith("Wrong way. New route."), s.message)
        self.assertTrue(s.nav_active)
        self.assertEqual(s.dest_name, "Classroom 101")
        self.assertTrue(finish(s))
        self.assertTrue(s.arrived)
        self.assertEqual(jget(c, "/state")[1]["location"], "Classroom 101")

    def test_position_on_the_route_just_continues(self):
        app, c, s = fresh()
        jget(c, "/walk/Classroom%20101")
        run(s, 3)
        code, d = jget(c, "/position?x=14.25&y=10&floor=0")                   # ahead, on the corridor line
        self.assertEqual(code, 200)
        self.assertFalse(s.message.startswith("Wrong way"))
        self.assertTrue(s.nav_active)
        self.assertGreater(s.route_t, 15.0)                                   # it jumped ahead on the same route
        self.assertTrue(finish(s))
        self.assertTrue(s.arrived)
        self.assertEqual(jget(c, "/position?x=1&y=1")[0] in (200, 400), True)
        self.assertEqual(jget(c, "/position?x=abc&y=1")[0], 400)

    def test_recalculation_while_in_the_lift_waits_until_the_lift_stops(self):
        app, c, s = fresh()
        jget(c, "/move/Classroom%20101")
        jget(c, "/walk/Classroom%20304?via=elevator")
        self.assertTrue(run(s, 120, until=lambda x: x.pos["state"] == "riding_elevator"))
        jget(c, "/block?floor=2&from=10&to=20")                               # blocks the way to 304 on Floor 3
        self.assertEqual(s.pos["state"], "riding_elevator")                   # nothing changes in the lift
        self.assertTrue(run(s, 30, until=lambda x: x.pos["state"] == "walking" and x.pos["floor"] == 2))
        self.assertTrue(run(s, 60, until=lambda x: not x.nav_active or x.blocked_waiting))
        self.assertTrue(s.arrived or s.blocked_waiting)


# =====================================================================================
class Safety(unittest.TestCase):
    def test_bad_requests_never_crash_the_server(self):
        app, c, s = fresh()
        urls = ["/walk/", "/walk/%00", "/walk/" + "x" * 5000, "/route/", "/route/%20", "/move/", "/obstacle/",
                "/obstacle/-5", "/obstacle/1.5", "/block?floor=0", "/block?floor=0&from=a&to=b", "/unblock?edge=zzz",
                "/position?x=1", "/position?place=Nowhere", "/speed/nan", "/speed/inf", "/speed/-1",
                "/walk/Library?via=", "/walk/Library?from=Nowhere", "/options/", "/reset?to=Nowhere",
                "/recalculate?via=bad", "/nothing", "/state?x=1", "/building"]
        for u in urls:
            for method in ("get", "post"):
                r = getattr(c, method)(u)
                self.assertLess(r.status_code, 500, "%s %s -> %d" % (method, u, r.status_code))
                self.assertTrue(r.is_json, u)
                self.assertIn("ok", r.get_json(), u)
        self.assertTrue(c.get("/state").get_json()["ok"])

    def test_internal_error_gives_json_500_and_the_server_keeps_working(self):
        app, c, s = fresh()
        original = s.state
        s.state = lambda: (_ for _ in ()).throw(RuntimeError("boom"))
        import io
        import contextlib
        with contextlib.redirect_stderr(io.StringIO()):
            r = c.get("/state")
        self.assertEqual(r.status_code, 500)
        self.assertEqual(r.get_json(), {"ok": False, "error": "Internal server error"})
        s.state = original
        self.assertEqual(c.get("/state").status_code, 200)

    def test_many_threads_talking_to_the_server_at_once(self):
        app, c, s = fresh()
        jget(c, "/walk/Classroom%20304?via=elevator")
        errors = []
        stop = threading.Event()

        def poller():
            cl = app.test_client()
            while not stop.is_set():
                try:
                    r = cl.get("/state")
                    assert r.status_code == 200 and r.get_json()["ok"]
                except Exception as exc:                                          # pragma: no cover
                    errors.append(repr(exc))

        def bridge():
            cl = app.test_client()
            for i in range(300):
                try:
                    assert cl.get("/obstacle/%d" % (300 if i % 7 else 120)).status_code == 200
                except Exception as exc:                                          # pragma: no cover
                    errors.append(repr(exc))

        threads = [threading.Thread(target=poller) for _ in range(3)] + [threading.Thread(target=bridge)]
        for t in threads:
            t.start()
        for _ in range(1500):
            s.tick(0.1)
        stop.set()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertTrue(s.arrived)

    def test_building_endpoint_serves_the_same_data_as_the_engine(self):
        app, c, s = fresh()
        d = c.get("/building").get_json()["building"]
        self.assertEqual(len(d["rooms"]), len(s.b.rooms))
        self.assertEqual(len(d["floors"]), 3)
        self.assertEqual(len(d["nodes"]), len(s.b.nodes))

    def test_a_different_building_file_works_without_code_changes(self):
        import json
        import tempfile
        with open(os.path.join(HERE, "building_sample.json")) as fh:
            data = json.load(fh)
        data["meta"]["name"] = "Renamed Building"
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump(data, fh)
        try:
            app = navigation.make_app(fh.name, sensor_required=False)   # deliberate opt-out (data test)
            self.assertEqual(app.test_client().get("/health").get_json()["building"], "Renamed Building")
        finally:
            os.unlink(fh.name)


# =====================================================================================
class ViewerFiles(unittest.TestCase):
    """Phase 3: the 3D viewer is served by navigation.py and does not disturb the API."""

    def test_viewer_pages_and_files_are_served(self):
        app, c, s = fresh()
        r = c.get("/viewer")
        self.assertIn(r.status_code, (301, 302, 308))
        self.assertTrue(r.headers["Location"].endswith("/viewer/"))
        r = c.get("/viewer/")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"<canvas", r.data)
        for name in ("gl.js", "model.js", "app.js", "style.css"):
            self.assertEqual(c.get("/viewer/" + name).status_code, 200, name)
        self.assertEqual(c.get("/viewer/missing.js").status_code, 404)
        self.assertEqual(c.get("/viewer/../navigation.py").status_code, 404)       # no escaping the folder

    def test_viewer_uses_no_external_resources(self):
        import re
        for name in ("index.html", "gl.js", "model.js", "app.js", "style.css"):
            with open(os.path.join(HERE, "viewer", name), encoding="utf-8") as fh:
                text = fh.read()
            self.assertEqual(re.findall(r"(?:src|href)=[\"']https?://", text), [], name)
            self.assertEqual(re.findall(r"@import|url\(\s*[\"']?https?://", text), [], name)

    def test_building_data_has_what_the_viewer_needs(self):
        app, c, s = fresh()
        b = c.get("/building").get_json()["building"]
        for key in ("rooms", "corridors", "openings", "floors", "nodes", "edges", "meta"):
            self.assertIn(key, b)
        self.assertTrue(all("rect" in r and "floor" in r and "type" in r for r in b["rooms"]))
        nav = c.get("/walk/F2-304?via=stairs").get_json()
        self.assertTrue(c.get("/navigation").get_json()["polyline"])
        for r in b["rooms"]:                                   # every place the viewer lists exists in the 3D data
            pass
        ids = {r["id"] for r in b["rooms"]} | {o["id"] for o in b["openings"]}
        for p in c.get("/places").get_json()["items"]:
            self.assertIn(p["id"], ids)


if __name__ == "__main__":
    unittest.main(verbosity=2)
