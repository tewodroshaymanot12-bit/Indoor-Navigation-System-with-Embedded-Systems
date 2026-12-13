"""
test_nav_engine.py - tests for nav_engine.py and building_sample.json

Run:   py test_nav_engine.py            (runs all tests)
       py test_nav_engine.py --show     (also prints the 6 scenarios with their spoken directions)
Uses only the Python standard library.
"""
import math
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from nav_engine import Building, NavEngine, NavError   # noqa: E402

DATA = os.path.join(HERE, "building_sample.json")


def make_engine():
    return NavEngine(Building.load(DATA))


class BuildingData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Building.load(DATA)
        cls.e = NavEngine(cls.b)

    def test_validation_has_no_problems(self):
        self.assertEqual(self.b.validate(), [])

    def test_three_floors_with_required_spaces(self):
        self.assertEqual(sorted(self.b.floors), [0, 1, 2])
        types_by_floor = {}
        for r in self.b.rooms.values():
            types_by_floor.setdefault(r.floor, set()).add(r.type)
        for f in (0, 1, 2):
            for t in ("classroom", "office", "restroom", "stairwell", "elevator"):
                self.assertIn(t, types_by_floor[f], "floor %d lacks %s" % (f, t))
        self.assertIn("computer_lab", types_by_floor[0])
        self.assertIn("computer_lab", types_by_floor[2])
        self.assertIn("library", types_by_floor[1])
        self.assertIn("reception", types_by_floor[0])
        ex = [o for o in self.b.openings.values() if o["type"] == "exit"]
        self.assertEqual(len(ex), 6)                       # two emergency exits on every floor
        self.assertEqual([o["floor"] for o in self.b.openings.values() if o["type"] == "entrance"], [0])
        self.assertEqual(len([r for r in self.b.rooms.values() if r.type == "elevator"]), 6)   # 2 per floor
        self.assertEqual(len([r for r in self.b.rooms.values() if r.type == "stairwell"]), 6)  # 2 per floor
        # every room has a window on at least one exterior wall, except service/elevators
        for r in self.b.rooms.values():
            if r.type not in ("service", "elevator"):
                self.assertTrue(r.windows, "room %s has no window" % r.id)

    def test_room_dimensions_are_realistic(self):
        for r in self.b.rooms.values():
            x, y, w, h = r.rect
            if r.type == "classroom":
                self.assertGreaterEqual(w * h, 55.0)
            if r.type == "office":
                self.assertGreaterEqual(w * h, 30.0)
            if r.door:
                self.assertGreaterEqual(r.door["width"], 0.9)

    def test_every_room_has_a_connected_node(self):
        for r in self.b.rooms.values():
            if r.type == "service":
                continue
            self.assertIn("N:" + r.id, self.b.nodes)
            self.assertIn("D:" + r.id, self.b.nodes)
            self.assertTrue(self.e.adj["N:" + r.id], "room %s has no connection" % r.id)

    def test_validation_detects_broken_data(self):
        import copy
        import json
        with open(DATA) as fh:
            data = json.load(fh)
        bad = copy.deepcopy(data)
        bad["edges"][0]["b"] = "NOPE"
        self.assertTrue(Building(bad).validate())
        bad2 = copy.deepcopy(data)
        bad2["rooms"][0]["rect"] = [0.0, 0.0, 30.0, 12.0]          # overlaps a corridor and other rooms
        self.assertTrue(any("overlaps" in p for p in Building(bad2).validate()))


class Resolution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.e = make_engine()

    def test_find_by_number_and_name(self):
        self.assertEqual(self.e.find_places("classroom 101")[0].id, "F0-101")
        self.assertEqual(self.e.find_places("101")[0].id, "F0-101")
        self.assertEqual(self.e.find_places("room 304")[0].id, "F2-304")
        self.assertEqual(self.e.find_places("main entrance")[0].id, "F0-ENT")
        self.assertEqual(self.e.find_places("library")[0].id, "F1-LIB")
        self.assertEqual(self.e.find_places("elevator a")[0].id, "F0-ELA")

    def test_generic_words_return_all_matches(self):
        labs = self.e.find_places("computer lab")
        self.assertEqual(sorted(p.id for p in labs), ["F0-107", "F2-301", "F2-302"])
        self.assertEqual(sorted(p.id for p in self.e.find_places("toilet")), ["F0-WC", "F1-WC", "F2-WC"])
        self.assertEqual([p.id for p in self.e.find_places("computer lab", floor=2)], ["F2-301", "F2-302"])

    def test_unknown_place(self):
        with self.assertRaises(NavError):
            self.e.find_route("F0-101", "swimming pool")


class Algorithms(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.e = make_engine()
        cls.nodes = [p.node for p in cls.e.places()]

    def test_dijkstra_equals_astar_for_all_pairs(self):
        total_d = total_a = 0
        for mode in ("auto", "stairs", "elevator"):
            for s in self.nodes:
                for g in self.nodes:
                    if s == g:
                        continue
                    rd = self.e.find_route(s, g, mode=mode, algorithm="dijkstra")
                    ra = self.e.find_route(s, g, mode=mode, algorithm="astar")
                    if rd is None or ra is None:
                        self.assertIsNone(rd)
                        self.assertIsNone(ra)
                        continue
                    self.assertAlmostEqual(rd.time_s, ra.time_s, places=9, msg="%s -> %s (%s)" % (s, g, mode))
                    total_d += rd.expanded
                    total_a += ra.expanded
        self.assertLess(total_a, total_d, "A* should expand fewer nodes than Dijkstra")
        print("\n   A* expanded %d nodes, Dijkstra %d (%.0f%% fewer)" % (total_a, total_d, 100.0 * (1 - total_a / total_d)))

    def test_routes_are_symmetric_in_cost(self):
        for s, g in (("F0-101", "F2-304"), ("F1-LIB", "F0-REC"), ("F2-302", "F0-ENT")):
            a = self.e.find_route(s, g)
            b = self.e.find_route(g, s)
            self.assertAlmostEqual(a.time_s, b.time_s, places=6)

    def test_every_place_reachable_from_entrance(self):
        for n in self.nodes:
            self.assertIsNotNone(self.e.find_route("F0-ENT", n), n)

    def test_route_to_the_same_place_is_empty_but_valid(self):
        r = self.e.find_route("F0-101", "F0-101")
        self.assertEqual(r.length_m, 0.0)
        self.assertEqual([s["kind"] for s in r.steps], ["arrive"])
        self.assertEqual(r.position_at_time(5)["state"], "arrived")

    def test_last_segment_belongs_to_a_walking_step_not_to_the_arrival(self):
        r = self.e.find_route("main entrance", "classroom 101")
        self.assertEqual(r.steps[r.segments[-1]["step"]]["kind"], "walk")
        mid = r.position_at_time(r.time_s - 0.5)
        self.assertEqual(r.steps[mid["step"]]["kind"], "walk")
        self.assertEqual(r.steps[r.position_at_time(r.time_s)["step"]]["kind"], "arrive")


class Scenarios(unittest.TestCase):
    def setUp(self):
        self.e = make_engine()

    # 1 ---------------------------------------------------------------------------------
    def test_1_entrance_to_classroom_101(self):
        r = self.e.find_route("main entrance", "classroom 101")
        self.assertEqual(r.floors, [0])
        self.assertAlmostEqual(r.length_m, 34.75, places=2)   # 3.75+4.25+1.5 + 19.5 + 1.5+4.25
        t = [s["text"] for s in r.steps]
        self.assertTrue(t[0].startswith("Walk straight 10 meters"), t[0])
        self.assertTrue(t[1].startswith("Turn left and walk 20 meters"), t[1])
        self.assertEqual(t[2], "Turn left and walk 6 meters to Classroom 101")
        self.assertEqual(t[-1], "You have arrived at Classroom 101")
        passes = [(p["name"], p["side"]) for p in r.steps[1]["passes"]]
        self.assertIn(("Classroom 102", "left"), passes)
        self.assertIn(("Office 106", "right"), passes)
        self.assertEqual(r.nodes[0], "ENT:F0")
        self.assertEqual(r.nodes[-1], "N:F0-101")

    # 2 ---------------------------------------------------------------------------------
    def test_2_library_floor2_to_computer_lab_floor3(self):
        r = self.e.find_route("library", "computer lab", floor=2)
        self.assertIsNotNone(r)
        self.assertEqual(r.nodes[0], "N:F1-LIB")
        self.assertEqual(r.nodes[-1], "N:F2-302")             # the nearest lab on Floor 3
        self.assertEqual(r.floors[0], 1)
        self.assertEqual(r.floors[-1], 2)
        self.assertTrue(r.uses_elevator and not r.uses_stairs)  # two floors: the lift is faster
        texts = [s["text"] for s in r.steps]
        self.assertTrue(any(t.startswith("Take Elevator A up to Floor 3") for t in texts), texts)
        self.assertTrue(any(s["kind"] == "vertical" for s in r.steps))
        self.assertEqual(texts[-1], "You have arrived at Computer Lab 302")

    # 3 ---------------------------------------------------------------------------------
    def test_3_office_to_reception(self):
        r = self.e.find_route("office 105", "reception")
        self.assertEqual(r.floors, [0])
        self.assertAlmostEqual(r.length_m, 26.75, places=2)
        t = [s["text"] for s in r.steps]
        self.assertEqual(t[0], "Leave Office 105 and walk 6 meters")
        self.assertTrue(t[1].startswith("Turn left and walk 15 meters"), t[1])
        self.assertEqual(t[2], "Turn right and walk 6 meters to Reception")

    # 4 ---------------------------------------------------------------------------------
    def test_4_between_floors_using_the_elevator(self):
        r = self.e.find_route("classroom 101", "classroom 304", mode="elevator")
        self.assertTrue(r.uses_elevator)
        self.assertFalse(r.uses_stairs)
        self.assertEqual([r.floors[0], r.floors[-1]], [0, 2])
        self.assertTrue(any(s["wait_s"] == 15.0 for s in r.segments))          # waits for the lift
        v = [s for s in r.steps if s["kind"] == "vertical"]
        self.assertEqual(len(v), 1)                                              # two floors = one step
        self.assertTrue(v[0]["text"].startswith("Take Elevator"))
        self.assertIn("up to Floor 3", v[0]["text"])
        # one floor only
        r1 = self.e.find_route("classroom 101", "classroom 201", mode="elevator")
        self.assertTrue(r1.uses_elevator and not r1.uses_stairs)

    # 5 ---------------------------------------------------------------------------------
    def test_5_between_floors_using_stairs(self):
        r = self.e.find_route("classroom 101", "classroom 201", mode="stairs")
        self.assertTrue(r.uses_stairs)
        self.assertFalse(r.uses_elevator)
        self.assertEqual([r.floors[0], r.floors[-1]], [0, 1])
        v = [s for s in r.steps if s["kind"] == "vertical"]
        self.assertEqual(v[0]["text"], "Take the West Stairs up to Floor 2")
        self.assertTrue(any(s["text"].startswith("Leave the stairs") for s in r.steps))
        # going down
        d = self.e.find_route("classroom 201", "classroom 101", mode="stairs")
        self.assertEqual([s for s in d.steps if s["kind"] == "vertical"][0]["text"], "Take the West Stairs down to Floor 1")
        # automatic mode also prefers the stairs for a single floor next to them
        a = self.e.find_route("classroom 101", "classroom 201", mode="auto")
        self.assertTrue(a.uses_stairs and not a.uses_elevator)

    # 6 ---------------------------------------------------------------------------------
    def test_6_blocked_corridor_gives_alternative_route(self):
        e = self.e
        base = e.find_route("main entrance", "classroom 101")
        blocked = e.block_corridor(0, 14.0, 20.0, "obstacle in corridor")
        self.assertTrue(blocked)
        alt = e.find_route("main entrance", "classroom 101")
        self.assertIsNotNone(alt, "there must be an alternative through the other floors")
        self.assertGreater(alt.time_s, base.time_s)
        self.assertGreater(alt.length_m, base.length_m)
        self.assertTrue(alt.uses_elevator and alt.uses_stairs)
        self.assertEqual([alt.floors[0], alt.floors[-1]], [0, 0])
        self.assertIn(1, alt.floors)                          # detour through Floor 2
        for eid in alt.edge_ids:
            self.assertNotIn(eid, e.blocked)
        for algo in ("dijkstra", "astar"):
            self.assertAlmostEqual(e.find_route("main entrance", "classroom 101", algorithm=algo).time_s,
                                   alt.time_s, places=9)
        # stairs only: the other stair core is used
        alt_st = e.find_route("main entrance", "classroom 101", mode="stairs")
        self.assertIsNotNone(alt_st)
        self.assertTrue(alt_st.uses_stairs and not alt_st.uses_elevator)
        # block Floor 2 as well: the detour goes through Floor 3
        e.block_corridor(1, 14.0, 20.0)
        alt2 = e.find_route("main entrance", "classroom 101")
        self.assertIsNotNone(alt2)
        self.assertIn(2, alt2.floors)
        self.assertGreater(alt2.time_s, alt.time_s)
        # block every floor: no route
        e.block_corridor(2, 14.0, 20.0)
        self.assertIsNone(e.find_route("main entrance", "classroom 101"))
        # unblock: the original route is back
        e.clear_blocks()
        again = e.find_route("main entrance", "classroom 101")
        self.assertAlmostEqual(again.time_s, base.time_s, places=9)
        self.assertEqual(again.nodes, base.nodes)

    def test_6b_reroute_from_a_position_when_corridor_is_blocked(self):
        e = self.e
        e.block_corridor(0, 14.0, 20.0)
        r = e.reroute(24.0, 10.0, 0, "classroom 101")          # standing in the corridor at x=24
        self.assertIsNotNone(r)
        self.assertEqual(r.nodes[-1], "N:F0-101")
        self.assertTrue(r.uses_elevator and r.uses_stairs)
        self.assertLess(r.start_offset_m, 1.0)


class Movement(unittest.TestCase):
    def setUp(self):
        self.e = make_engine()

    def _walk(self, route, dt=0.1):
        t, prev, states = 0.0, None, []
        H = self.e.b.floor_height
        while t <= route.time_s + 1e-9:
            p = route.position_at_time(t)
            states.append(p["state"])
            if prev is not None:
                d = math.sqrt((p["x"] - prev["x"]) ** 2 + (p["y"] - prev["y"]) ** 2 + (p["z"] - prev["z"]) ** 2)
                self.assertLessEqual(d, 1.2 * dt + 1e-6, "jump of %.3f m at t=%.1f" % (d, t))
            prev = p
            t += dt
        states.append(route.position_at_time(route.time_s)["state"])     # the exact end of the route
        return states

    def test_movement_is_smooth_and_ends_at_goal(self):
        for s, g in (("main entrance", "classroom 101"), ("library", "computer lab"), ("classroom 101", "classroom 201")):
            r = self.e.find_route(s, g, floor=2 if g == "computer lab" else None)
            self._walk(r)
            first, last = r.position_at_time(0), r.position_at_time(r.time_s)
            n0, n1 = self.e.b.nodes[r.start], self.e.b.nodes[r.goal]
            self.assertAlmostEqual(first["x"], n0.x)
            self.assertAlmostEqual(last["x"], n1.x)
            self.assertAlmostEqual(last["y"], n1.y)
            self.assertEqual(last["floor"], n1.floor)
            self.assertEqual(last["state"], "arrived")

    def test_states_for_lift_and_stairs(self):
        lift = self.e.find_route("classroom 101", "classroom 304", mode="elevator")
        st = set(self._walk(lift))
        self.assertTrue({"walking", "waiting_elevator", "riding_elevator", "arrived"} <= st, st)
        stairs = self.e.find_route("classroom 101", "classroom 201", mode="stairs")
        self.assertIn("on_stairs", set(self._walk(stairs)))
        # the floor changes continuously during the climb
        ff = [stairs.position_at_time(t / 10.0)["floor_float"] for t in range(int(stairs.time_s * 10))]
        self.assertTrue(all(b >= a - 1e-9 for a, b in zip(ff, ff[1:])))
        self.assertAlmostEqual(max(ff), 1.0, places=1)

    def test_steps_cover_the_whole_route_in_order(self):
        r = self.e.find_route("library", "computer lab", floor=2)
        d = 0.0
        for s in r.steps[:-1]:
            self.assertAlmostEqual(s["d0"], d, places=6)
            self.assertGreaterEqual(s["d1"], s["d0"])
            d = s["d1"]
        self.assertAlmostEqual(d, r.length_m, places=6)
        self.assertEqual([s["index"] for s in r.steps], list(range(len(r.steps))))
        p = r.position_at_time(r.time_s / 2)
        self.assertGreaterEqual(p["step"], 0)

    def test_off_route_detection_and_reroute(self):
        e = self.e
        r = e.find_route("main entrance", "classroom 101")
        for t in range(0, int(r.time_s), 2):
            p = r.position_at_time(float(t))
            self.assertLess(r.distance_from_route(p["x"], p["y"], p["floor"]), 1e-6)
            self.assertFalse(r.is_off_route(p["x"], p["y"], p["floor"]))
        # the person walks into Classroom 103 (wrong way)
        self.assertTrue(r.is_off_route(34.5, 4.25, 0))
        self.assertGreater(r.distance_from_route(34.5, 4.25, 0), 5.0)
        # a point on a floor the route never visits is also off route
        self.assertTrue(r.is_off_route(10.0, 10.0, 2))
        new = e.reroute(34.5, 4.25, 0, "classroom 101")
        self.assertIsNotNone(new)
        self.assertEqual(new.nodes[-1], "N:F0-101")
        self.assertIn(new.start, ("N:F0-103", "D:F0-103"))        # it starts from where the person is
        self.assertFalse(new.is_off_route(34.5, 10.0, 0))
        self.assertLess(new.length_m, 60.0)

    def test_nearest_emergency_exit_uses_stairs_not_lift(self):
        r = self.e.nearest("office 205")                      # Floor 2, east side
        self.assertTrue(r.goal.startswith("X:F1:"))
        self.assertFalse(r.uses_elevator)
        self.assertEqual(r.steps[-1]["text"], "You have arrived at Emergency Exit East")
        w = self.e.nearest("classroom 201")
        self.assertEqual(w.goal, "X:F1:W")
        lab = self.e.nearest("computer lab 301")                  # Floor 3, west side
        self.assertEqual(lab.goal, "X:F2:W")
        self.assertEqual(lab.floors, [2])                         # stays on its own floor


class Modularity(unittest.TestCase):
    def test_engine_works_with_a_completely_different_building(self):
        data = {
            "meta": {"name": "Tiny", "floor_height_m": 3.0, "footprint": {"width": 20, "depth": 10}},
            "floors": [{"index": 0, "number": 1, "name": "Ground"}],
            "rooms": [
                {"id": "A", "floor": 0, "type": "classroom", "name": "Room", "number": "1", "rect": [0, 0, 10, 4],
                 "door": {"x": 5, "y": 4, "wall": "N", "width": 1.0}},
                {"id": "B", "floor": 0, "type": "office", "name": "Office", "number": "2", "rect": [10, 0, 10, 4],
                 "door": {"x": 15, "y": 4, "wall": "N", "width": 1.0}},
            ],
            "corridors": [{"id": "C", "floor": 0, "rect": [0, 4, 20, 2]}],
            "nodes": [
                {"id": "N:A", "floor": 0, "x": 5, "y": 2, "type": "room", "ref": "A"},
                {"id": "D:A", "floor": 0, "x": 5, "y": 4, "type": "door", "ref": "A"},
                {"id": "K1", "floor": 0, "x": 5, "y": 5, "type": "corridor"},
                {"id": "K2", "floor": 0, "x": 15, "y": 5, "type": "corridor"},
                {"id": "D:B", "floor": 0, "x": 15, "y": 4, "type": "door", "ref": "B"},
                {"id": "N:B", "floor": 0, "x": 15, "y": 2, "type": "room", "ref": "B"},
            ],
            "edges": [
                {"id": "e1", "a": "N:A", "b": "D:A", "type": "room"},
                {"id": "e2", "a": "D:A", "b": "K1", "type": "door"},
                {"id": "e3", "a": "K1", "b": "K2", "type": "corridor"},
                {"id": "e4", "a": "K2", "b": "D:B", "type": "door"},
                {"id": "e5", "a": "D:B", "b": "N:B", "type": "room"},
            ],
        }
        b = Building(data)
        self.assertEqual(b.validate(), [])
        e = NavEngine(b)
        r = e.find_route("room 1", "office 2")
        self.assertAlmostEqual(r.length_m, 16.0)
        self.assertEqual(r.steps[-1]["text"], "You have arrived at Office 2")
        e.block_edge("e3")
        self.assertIsNone(e.find_route("room 1", "office 2"))


class AccessibleMode(unittest.TestCase):
    """mode="accessible": never uses stairs, uses the lift for changing floors."""

    @classmethod
    def setUpClass(cls):
        cls.e = make_engine()

    def edge_types(self, route):
        return {self.e.b.edges[eid].type for eid in route.edge_ids}

    def test_between_floors_uses_lift_and_no_stairs(self):
        for a, b in (("classroom 101", "classroom 304"), ("library", "main entrance"),
                     ("computer lab 302", "reception"), ("classroom 201", "classroom 101")):
            r = self.e.find_route(a, b, mode="accessible")
            self.assertIsNotNone(r, (a, b))
            self.assertNotIn("stairs", self.edge_types(r), (a, b))
            self.assertIn("elevator", self.edge_types(r), (a, b))
            self.assertTrue(r.uses_elevator and not r.uses_stairs, (a, b))
            self.assertEqual(r.mode, "accessible")
            self.assertFalse(any("Stairs" in s["text"] for s in r.steps), (a, b))
            self.assertTrue(any(s["text"].startswith("Take Elevator") for s in r.steps), (a, b))

    def test_same_cost_as_elevator_mode_and_never_faster_than_auto(self):
        for a, b in (("classroom 101", "classroom 304"), ("main entrance", "library")):
            acc = self.e.find_route(a, b, mode="accessible")
            lift = self.e.find_route(a, b, mode="elevator")
            auto = self.e.find_route(a, b, mode="auto")
            self.assertAlmostEqual(acc.time_s, lift.time_s, places=6)
            self.assertGreaterEqual(acc.time_s + 1e-9, auto.time_s)

    def test_on_one_floor_it_is_the_same_as_auto(self):
        acc = self.e.find_route("main entrance", "classroom 101", mode="accessible")
        auto = self.e.find_route("main entrance", "classroom 101", mode="auto")
        self.assertEqual(acc.nodes, auto.nodes)
        self.assertAlmostEqual(acc.time_s, auto.time_s, places=6)

    def test_dijkstra_and_astar_agree_in_accessible_mode(self):
        for a, b in (("classroom 101", "classroom 304"), ("library", "restroom")):
            d = self.e.find_route(a, b, mode="accessible", algorithm="dijkstra")
            s = self.e.find_route(a, b, mode="accessible", algorithm="astar")
            self.assertAlmostEqual(d.time_s, s.time_s, places=6)

    def test_no_stairs_fallback_when_every_lift_is_out_of_service(self):
        e = make_engine()
        for eid, ed in e.b.edges.items():
            if ed.type in ("elevator", "elevator_door"):
                e.block_edge(eid, "out of service")
        self.assertIsNone(e.find_route("classroom 101", "classroom 304", mode="accessible"))
        self.assertIsNotNone(e.find_route("classroom 101", "classroom 304", mode="stairs"))
        self.assertIsNotNone(e.find_route("classroom 101", "classroom 304", mode="auto"))
        self.assertIsNotNone(e.find_route("classroom 101", "classroom 102", mode="accessible"))   # same floor still fine

    def test_stairs_mode_never_uses_lift(self):
        r = self.e.find_route("classroom 101", "classroom 304", mode="stairs")
        self.assertNotIn("elevator", self.edge_types(r))
        self.assertIn("stairs", self.edge_types(r))


def show():
    """Print the six scenarios with their spoken directions."""
    e = make_engine()

    def out(title, r):
        print("\n=== %s" % title)
        if r is None:
            print("   NO ROUTE")
            return
        print("   length %.1f m, time %.0f s, floors %s, stairs=%s lift=%s" % (
            r.length_m, r.time_s, [f + 1 for f in r.floors], r.uses_stairs, r.uses_elevator))
        for s in r.steps:
            print("   %d. %s" % (s["index"] + 1, s["text"]))

    out("1. Main Entrance -> Classroom 101", e.find_route("main entrance", "classroom 101"))
    out("2. Library (Floor 2) -> Computer Lab (Floor 3)", e.find_route("library", "computer lab", floor=2))
    out("3. Office 105 -> Reception", e.find_route("office 105", "reception"))
    out("4. Classroom 101 -> Classroom 304, elevator", e.find_route("classroom 101", "classroom 304", mode="elevator"))
    out("5. Classroom 101 -> Classroom 201, stairs", e.find_route("classroom 101", "classroom 201", mode="stairs"))
    base = e.find_route("main entrance", "classroom 101")
    e.block_corridor(0, 14.0, 20.0)
    out("6. Same trip as 1, corridor blocked on Floor 1 between x=14 and x=20 (base %.0f s)" % base.time_s,
        e.find_route("main entrance", "classroom 101"))


if __name__ == "__main__":
    if "--show" in sys.argv:
        sys.argv.remove("--show")
        show()
    unittest.main(verbosity=2)
