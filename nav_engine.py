"""
nav_engine.py - indoor navigation engine.

Pure Python (standard library only). No web code, no building data inside.
All building knowledge comes from a JSON file (see building_sample.json), so you can replace the
sample building with your real building without changing this file.

Main pieces
  Building   - loads and validates the JSON (rooms, doors, nodes, edges).
  NavEngine  - graph search (Dijkstra and A*), stairs / elevator modes, blocked corridors,
               turn-by-turn directions, nearest emergency exit, off-route check and re-routing.
  Route      - the result: nodes, steps (spoken directions), timing and position_at_time().

Units: meters and seconds. x = east, y = north (y points UP), floor = 0,1,2...
"""
from __future__ import annotations

import heapq
import itertools
import json
import math
import re
from dataclasses import dataclass

HORIZONTAL = ("corridor", "room", "door", "elevator_door")
VERTICAL = ("stairs", "elevator")
EDGE_TYPES = HORIZONTAL + VERTICAL
NODE_TYPES = ("room", "door", "corridor", "stairs", "elevator", "exit", "entrance")

TURN_MIN_DEG = 25.0        # smaller change of direction = "straight"
TURN_AROUND_DEG = 155.0    # bigger change = "turn around"
MODES = ("auto", "stairs", "elevator", "accessible")
_MODE_EXCLUDE = {
    "auto": frozenset(),
    "stairs": frozenset(("elevator", "elevator_door")),
    "elevator": frozenset(("stairs",)),
    "accessible": frozenset(("stairs",)),
}

TYPE_WORDS = {
    "classroom": ["classroom", "class", "room"],
    "computer_lab": ["computer lab", "computer laboratory", "lab", "laboratory"],
    "office": ["office"],
    "library": ["library"],
    "reception": ["reception", "front desk"],
    "restroom": ["restroom", "toilet", "bathroom", "wc"],
    "stairwell": ["stairs", "stairwell", "staircase"],
    "elevator": ["elevator", "lift"],
    "entrance": ["main entrance", "entrance", "front door"],
    "exit": ["emergency exit", "exit"],
}


class NavError(Exception):
    pass


# ----------------------------------------------------------------------------- data classes
@dataclass
class Node:
    id: str
    floor: int
    x: float
    y: float
    type: str
    ref: str = None
    label: str = ""


@dataclass
class Edge:
    id: str
    a: str
    b: str
    type: str
    length: float


@dataclass
class Place:
    id: str
    name: str
    floor: int
    type: str
    node: str
    words: list


class Room:
    def __init__(self, d):
        self.id = d["id"]
        self.floor = d["floor"]
        self.type = d["type"]
        self.name = d.get("name", self.id)
        self.number = d.get("number")
        self.rect = tuple(d["rect"])
        self.door = d.get("door")
        self.windows = d.get("windows", [])

    @property
    def display_name(self):
        return "%s %s" % (self.name, self.number) if self.number else self.name

    @property
    def center(self):
        x, y, w, h = self.rect
        return (x + w / 2.0, y + h / 2.0)


def _seg_dist(px, py, x0, y0, x1, y1):
    """Distance from point to segment, and the position t (0..1) of the closest point."""
    dx, dy = x1 - x0, y1 - y0
    L2 = dx * dx + dy * dy
    if L2 <= 1e-12:
        return math.hypot(px - x0, py - y0), 0.0
    t = max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / L2))
    return math.hypot(px - (x0 + t * dx), py - (y0 + t * dy)), t


def _plural(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def _round_m(x):
    return max(1, int(math.floor(x + 0.5)))


# ----------------------------------------------------------------------------- Building
class Building:
    def __init__(self, data):
        self.data = data
        self.load_problems = []
        meta = data.get("meta", {})
        self.name = meta.get("name", "Building")
        self.floor_height = float(meta.get("floor_height_m", 3.6))
        fp = meta.get("footprint", {})
        self.width = float(fp.get("width", 0))
        self.depth = float(fp.get("depth", 0))
        self.default_start = meta.get("default_start")
        self.floors = {f["index"]: f for f in data["floors"]}
        self.rooms = {}
        for r in data.get("rooms", []):
            if r["id"] in self.rooms:
                self.load_problems.append("duplicate room id " + r["id"])
            self.rooms[r["id"]] = Room(r)
        self.corridors = data.get("corridors", [])
        self.openings = {o["id"]: o for o in data.get("openings", [])}
        self.nodes = {}
        for n in data.get("nodes", []):
            if n["id"] in self.nodes:
                self.load_problems.append("duplicate node id " + n["id"])
            self.nodes[n["id"]] = Node(n["id"], n["floor"], float(n["x"]), float(n["y"]), n["type"],
                                       n.get("ref"), n.get("label", ""))
        self.edges = {}
        for e in data.get("edges", []):
            if e["id"] in self.edges:
                self.load_problems.append("duplicate edge id " + e["id"])
            a, b = self.nodes.get(e["a"]), self.nodes.get(e["b"])
            if "length_m" in e:
                length = float(e["length_m"])
            elif a and b:
                length = math.hypot(a.x - b.x, a.y - b.y)
            else:
                length = 0.0
            self.edges[e["id"]] = Edge(e["id"], e["a"], e["b"], e["type"], length)

    @classmethod
    def load(cls, path):
        with open(path, "r") as fh:
            return cls(json.load(fh))

    def floor_number(self, index):
        return self.floors[index].get("number", index + 1)

    def floor_label(self, index):
        return "Floor %d" % self.floor_number(index)

    # ---- places (things a person can choose as start or destination)
    def places(self):
        out = []
        for r in self.rooms.values():
            node = "N:" + r.id
            if node not in self.nodes:
                continue                       # service rooms are not places
            words = list(TYPE_WORDS.get(r.type, []))
            out.append(Place(r.id, r.display_name, r.floor, r.type, node, words))
        for o in self.openings.values():
            node = o.get("node")
            if node in self.nodes:
                out.append(Place(o["id"], o.get("name", o["id"]), o["floor"], o["type"], node,
                                 list(TYPE_WORDS.get(o["type"], []))))
        return out

    # ---- validation
    def validate(self):
        """Return a list of problems. An empty list means the building data is consistent."""
        p = list(self.load_problems)
        for e in self.edges.values():
            a, b = self.nodes.get(e.a), self.nodes.get(e.b)
            if a is None or b is None:
                p.append("edge %s uses a missing node" % e.id)
                continue
            if e.a == e.b:
                p.append("edge %s loops to itself" % e.id)
            if e.type not in EDGE_TYPES:
                p.append("edge %s has unknown type %s" % (e.id, e.type))
                continue
            if e.type in HORIZONTAL:
                if a.floor != b.floor:
                    p.append("horizontal edge %s joins two floors" % e.id)
                if e.length + 1e-6 < math.hypot(a.x - b.x, a.y - b.y):
                    p.append("edge %s is shorter than the straight line" % e.id)
            else:
                if abs(a.floor - b.floor) != 1:
                    p.append("vertical edge %s must join neighbour floors" % e.id)
                if abs(a.x - b.x) > 1e-6 or abs(a.y - b.y) > 1e-6:
                    p.append("vertical edge %s is not vertically aligned" % e.id)
                if e.length <= 0:
                    p.append("vertical edge %s needs length_m" % e.id)
        for n in self.nodes.values():
            if n.type not in NODE_TYPES:
                p.append("node %s has unknown type %s" % (n.id, n.type))
            if n.floor not in self.floors:
                p.append("node %s is on a missing floor" % n.id)
        # rooms
        by_floor = {}
        for r in self.rooms.values():
            x, y, w, h = r.rect
            if x < -1e-6 or y < -1e-6 or x + w > self.width + 1e-6 or y + h > self.depth + 1e-6:
                p.append("room %s is outside the building footprint" % r.id)
            by_floor.setdefault(r.floor, []).append((r.id, r.rect))
            if r.door:
                dx, dy, wall, dw = r.door["x"], r.door["y"], r.door["wall"], r.door["width"]
                ok = {"N": abs(dy - (y + h)) < 1e-6 and x + dw / 2 - 1e-6 <= dx <= x + w - dw / 2 + 1e-6,
                      "S": abs(dy - y) < 1e-6 and x + dw / 2 - 1e-6 <= dx <= x + w - dw / 2 + 1e-6,
                      "E": abs(dx - (x + w)) < 1e-6 and y + dw / 2 - 1e-6 <= dy <= y + h - dw / 2 + 1e-6,
                      "W": abs(dx - x) < 1e-6 and y + dw / 2 - 1e-6 <= dy <= y + h - dw / 2 + 1e-6}.get(wall, False)
                if not ok:
                    p.append("door of room %s is not on its %s wall" % (r.id, wall))
                for nid in ("N:" + r.id, "D:" + r.id):
                    if nid not in self.nodes:
                        p.append("room %s has no node %s" % (r.id, nid))
                c = self.nodes.get("N:" + r.id)
                if c and not (x <= c.x <= x + w and y <= c.y <= y + h):
                    p.append("centre node of room %s is outside the room" % r.id)
        for c in self.corridors:
            by_floor.setdefault(c["floor"], []).append((c["id"], tuple(c["rect"])))
        for f, items in by_floor.items():
            for i in range(len(items)):
                for j in range(i + 1, len(items)):
                    (ia, ra), (ib, rb) = items[i], items[j]
                    ox = min(ra[0] + ra[2], rb[0] + rb[2]) - max(ra[0], rb[0])
                    oy = min(ra[1] + ra[3], rb[1] + rb[3]) - max(ra[1], rb[1])
                    if ox > 1e-6 and oy > 1e-6:
                        p.append("floor %d: %s overlaps %s" % (f, ia, ib))
        # every place must be connected to the rest of the building
        eng = NavEngine(self)
        pl = self.places()
        if pl:
            root = pl[0].node
            seen = eng._reachable(root)
            for q in pl:
                if q.node not in seen:
                    p.append("place %s (%s) is not connected to the building" % (q.id, q.name))
        return p


# ----------------------------------------------------------------------------- Route
class Route:
    """Result of a route search."""

    def __init__(self, engine, nodes, edge_ids, segments, steps, mode, algorithm, expanded):
        self.engine = engine
        self.nodes = nodes
        self.edge_ids = edge_ids
        self.segments = segments
        self.steps = steps
        self.mode = mode
        self.algorithm = algorithm
        self.expanded = expanded
        self.start = nodes[0]
        self.goal = nodes[-1]
        self.length_m = segments[-1]["d1"] if segments else 0.0
        self.time_s = segments[-1]["t1"] if segments else 0.0
        b = engine.b
        fl = [b.nodes[nodes[0]].floor]
        for n in nodes[1:]:
            f = b.nodes[n].floor
            if f != fl[-1]:
                fl.append(f)
        self.floors = fl
        types = set(s["type"] for s in segments)
        self.uses_stairs = "stairs" in types
        self.uses_elevator = "elevator" in types
        self.start_offset_m = 0.0

    def position_at_time(self, t):
        """Position of a person who started at time 0 and moves along the route."""
        segs = self.segments
        H = self.engine.b.floor_height
        if not segs:
            n = self.engine.b.nodes[self.start]
            return {"x": n.x, "y": n.y, "z": n.floor * H, "floor": n.floor, "floor_float": float(n.floor),
                    "heading": 0.0, "state": "arrived", "segment": -1, "step": 0, "distance_m": 0.0, "t": 0.0}
        t = max(0.0, min(float(t), self.time_s))
        idx = 0
        for i, s in enumerate(segs):
            if t <= s["t1"] + 1e-9:
                idx = i
                break
            idx = i
        s = segs[idx]
        local = t - s["t0"]
        waiting = local < s["wait_s"] - 1e-12
        frac = 0.0 if waiting else (1.0 if s["move_s"] <= 1e-12 else min(1.0, (local - s["wait_s"]) / s["move_s"]))
        x = s["x0"] + (s["x1"] - s["x0"]) * frac
        y = s["y0"] + (s["y1"] - s["y0"]) * frac
        ff = s["f0"] + (s["f1"] - s["f0"]) * frac
        if waiting:
            state = "waiting_elevator"
        elif s["type"] == "stairs":
            state = "on_stairs"
        elif s["type"] == "elevator":
            state = "riding_elevator"
        else:
            state = "walking"
        step = s.get("step", -1)
        if t >= self.time_s - 1e-9:
            state = "arrived"
            step = len(self.steps) - 1                      # the "You have arrived" step
        heading = s["heading"]
        if heading is None:
            heading = 0.0
            for k in range(idx - 1, -1, -1):
                if segs[k]["heading"] is not None:
                    heading = segs[k]["heading"]
                    break
        return {"x": x, "y": y, "z": ff * H, "floor": int(round(ff)), "floor_float": ff,
                "heading": heading, "state": state, "segment": idx, "step": step,
                "distance_m": s["d0"] + (s["d1"] - s["d0"]) * frac, "t": t}

    def distance_from_route(self, x, y, floor):
        """Smallest distance (m) from a point to the route on the given floor (inf if not on that floor)."""
        best = float("inf")
        for s in self.segments:
            if s["type"] in VERTICAL:
                if floor in (s["f0"], s["f1"]):
                    best = min(best, math.hypot(x - s["x0"], y - s["y0"]))
            elif s["f0"] == floor:
                d, _ = _seg_dist(x, y, s["x0"], s["y0"], s["x1"], s["y1"])
                best = min(best, d)
        return best

    def project(self, x, y, floor):
        """Closest point of the route to (x, y, floor): returns (distance_m, time_s_on_route)."""
        best = (float("inf"), 0.0)
        for s in self.segments:
            if s["type"] in VERTICAL:
                if floor in (s["f0"], s["f1"]):
                    d = math.hypot(x - s["x0"], y - s["y0"])
                    if d < best[0]:
                        best = (d, s["t0"] + s["wait_s"])
            elif s["f0"] == floor:
                d, t = _seg_dist(x, y, s["x0"], s["y0"], s["x1"], s["y1"])
                if d < best[0]:
                    best = (d, s["t0"] + s["wait_s"] + t * s["move_s"])
        return best

    def is_off_route(self, x, y, floor, limit=None):
        limit = self.engine.off_route_m if limit is None else limit
        return self.distance_from_route(x, y, floor) > limit

    def polyline(self):
        """List of [x, y, floor] points that draw the route."""
        pts = []
        for i, s in enumerate(self.segments):
            if i == 0:
                pts.append([s["x0"], s["y0"], s["f0"]])
            pts.append([s["x1"], s["y1"], s["f1"]])
        return pts

    def to_dict(self):
        return {"start": self.start, "goal": self.goal, "nodes": self.nodes, "length_m": round(self.length_m, 2),
                "time_s": round(self.time_s, 1), "floors": self.floors, "mode": self.mode,
                "uses_stairs": self.uses_stairs, "uses_elevator": self.uses_elevator,
                "algorithm": self.algorithm, "polyline": self.polyline(),
                "steps": [{k: v for k, v in s.items() if k not in ("seg_from", "seg_to")} for s in self.steps]}


# ----------------------------------------------------------------------------- NavEngine
class NavEngine:
    def __init__(self, building, walk_speed=1.2, stairs_speed=0.8, elevator_speed=1.2,
                 elevator_wait_s=15.0, off_route_m=2.5, max_passes=6):
        self.b = building
        self.walk_speed = walk_speed
        self.stairs_speed = stairs_speed
        self.elevator_speed = elevator_speed
        self.elevator_wait_s = elevator_wait_s
        self.off_route_m = off_route_m
        self.max_passes = max_passes
        self.blocked = {}                       # edge id -> reason
        self.adj = {nid: [] for nid in building.nodes}
        for e in building.edges.values():
            if e.a in self.adj and e.b in self.adj:
                self.adj[e.a].append((e, e.b))
                self.adj[e.b].append((e, e.a))
        self.door_links = {}                    # corridor node -> door nodes that open onto it
        for e in building.edges.values():
            if e.type == "door" and e.a in building.nodes and e.b in building.nodes:
                a, b = building.nodes[e.a], building.nodes[e.b]
                if a.type == "door" and b.type != "door":
                    self.door_links.setdefault(e.b, []).append(e.a)
                elif b.type == "door" and a.type != "door":
                    self.door_links.setdefault(e.a, []).append(e.b)
        self._places = building.places()
        self.places_by_id = {p.id: p for p in self._places}
        self.node_place = {p.node: p for p in self._places}
        self._vmin = building.floor_height / max(self.elevator_speed, self.stairs_speed, self.walk_speed)

    # ------------------------------------------------------------------ places
    def places(self):
        return list(self._places)

    def find_places(self, text, floor=None, near_floor=None):
        """Find places by id, number or words ('classroom 101', 'library', 'lab'). Best matches first."""
        q = re.sub(r"[^a-z0-9 ]", " ", str(text).lower())
        q = re.sub(r"\s+", " ", q).strip()
        if not q:
            return []
        scored = []
        for p in self._places:
            if floor is not None and p.floor != floor:
                continue
            name = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", p.name.lower())).strip()
            room = self.b.rooms.get(p.id)
            number = (room.number or "").lower() if room else ""
            exact = {name, p.id.lower()}
            if number:
                exact.add(number)
                exact.add("room " + number)
                for w in p.words:
                    exact.add(w + " " + number)
            words = set(p.words)
            if q in exact:
                s = 100
            elif q in words:
                s = 50
            elif all(tok in (name + " " + " ".join(p.words)) for tok in q.split()):
                s = 30
            else:
                s = 0
            if s:
                nf = 0 if near_floor is None else abs(p.floor - near_floor)
                scored.append((-s, nf, p.floor, p.id, p))
        scored.sort(key=lambda t: t[:4])
        return [t[4] for t in scored]

    def to_node(self, ref, floor=None, near_floor=None):
        """Accept a node id, a place id, or free text and return a node id."""
        if ref in self.b.nodes:
            return ref
        if ref in self.places_by_id:
            return self.places_by_id[ref].node
        found = self.find_places(ref, floor=floor, near_floor=near_floor)
        if not found:
            raise NavError("Unknown place: %r" % (ref,))
        return found[0].node

    # ------------------------------------------------------------------ blocking
    def block_edge(self, edge_id, reason="blocked"):
        if edge_id not in self.b.edges:
            raise NavError("Unknown edge " + edge_id)
        self.blocked[edge_id] = reason

    def unblock_edge(self, edge_id):
        self.blocked.pop(edge_id, None)

    def clear_blocks(self):
        self.blocked.clear()

    def block_corridor(self, floor, x_from, x_to, reason="corridor blocked"):
        """Block every corridor piece of a floor that overlaps the x range. Returns the blocked edge ids."""
        lo, hi = min(x_from, x_to), max(x_from, x_to)
        out = []
        for e in self.b.edges.values():
            if e.type != "corridor":
                continue
            a, b = self.b.nodes[e.a], self.b.nodes[e.b]
            if a.floor != floor:
                continue
            if min(max(a.x, b.x), hi) - max(min(a.x, b.x), lo) > 1e-9:
                self.blocked[e.id] = reason
                out.append(e.id)
        return out

    def edges_between(self, a, b):
        return [e.id for e, other in self.adj.get(a, []) if other == b]

    # ------------------------------------------------------------------ search
    def _cost(self, e, to_node):
        if e.type == "stairs":
            return e.length / self.stairs_speed
        if e.type == "elevator":
            return e.length / self.elevator_speed
        c = e.length / self.walk_speed
        if e.type == "elevator_door" and self.b.nodes[to_node].type == "elevator":
            c += self.elevator_wait_s          # waiting for the lift when boarding
        return c

    def _heuristic(self, goal):
        g = self.b.nodes[goal]

        def h(nid):
            n = self.b.nodes[nid]
            return math.hypot(n.x - g.x, n.y - g.y) / self.walk_speed + abs(n.floor - g.floor) * self._vmin
        return h

    def _reachable(self, start, mode="auto"):
        exclude = _MODE_EXCLUDE[mode]
        seen, stack = {start}, [start]
        while stack:
            u = stack.pop()
            for e, v in self.adj[u]:
                if e.type in exclude or e.id in self.blocked or v in seen:
                    continue
                seen.add(v)
                stack.append(v)
        return seen

    def _search(self, start, goals, mode, astar):
        exclude = _MODE_EXCLUDE[mode]
        goals = set(goals)
        h = self._heuristic(next(iter(goals))) if (astar and len(goals) == 1) else (lambda n: 0.0)
        counter = itertools.count()
        heap = [(h(start), 0.0, next(counter), start)]
        g = {start: 0.0}
        prev = {}
        closed = set()
        expanded = 0
        while heap:
            _, gc, _, u = heapq.heappop(heap)
            if u in closed:
                continue
            closed.add(u)
            expanded += 1
            if u in goals:
                nodes, edges = [u], []
                while u in prev:
                    pu, pe = prev[u]
                    nodes.append(pu)
                    edges.append(pe)
                    u = pu
                nodes.reverse()
                edges.reverse()
                return gc, nodes, edges, expanded
            for e, v in self.adj[u]:
                if e.type in exclude or e.id in self.blocked or v in closed:
                    continue
                ng = gc + self._cost(e, v)
                if ng < g.get(v, float("inf")) - 1e-12:
                    g[v] = ng
                    prev[v] = (u, e)
                    heapq.heappush(heap, (ng + h(v), ng, next(counter), v))
        return None

    def to_nodes(self, ref, floor=None, near_floor=None):
        """Like to_node, but free text that matches several equal places (for example 'computer lab')
        returns all of them, so the nearest one can be chosen by the search."""
        if ref in self.b.nodes:
            return [ref]
        if ref in self.places_by_id:
            return [self.places_by_id[ref].node]
        found = self.find_places(ref, floor=floor, near_floor=near_floor)
        if not found:
            raise NavError("Unknown place: %r" % (ref,))
        top = found[0]
        same = [p for p in found if self._match_score(ref, p) == self._match_score(ref, top)]
        return [p.node for p in same]

    def _match_score(self, text, place):
        q = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", str(text).lower())).strip()
        name = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", place.name.lower())).strip()
        if q == name or q == place.id.lower():
            return 100
        room = self.b.rooms.get(place.id)
        number = (room.number or "").lower() if room else ""
        if number and q in (number, "room " + number) or (number and q in [w + " " + number for w in place.words]):
            return 100
        return 50 if q in place.words else 30

    def find_route(self, start, goal, mode="auto", algorithm="astar", floor=None):
        """Shortest (fastest) route. start/goal: node id, place id or text. Returns Route or None.
        If the goal text matches several equal places, the nearest one is chosen."""
        if mode not in MODES:
            raise NavError("mode must be one of %s" % (MODES,))
        s = self.to_node(start)
        near = self.b.nodes[s].floor
        goals = self.to_nodes(goal, floor=floor, near_floor=near)
        if s in goals:
            return self._make_route([s], [], mode, algorithm, 0)
        if len(goals) == 1:
            res = self._search(s, goals, mode, algorithm == "astar")
        else:
            res = self._search(s, goals, mode, False)
            algorithm = "dijkstra"
        if res is None:
            return None
        _, nodes, edges, expanded = res
        return self._make_route(nodes, edges, mode, algorithm, expanded)

    def nearest(self, start, node_type="exit", mode="stairs"):
        """Route to the nearest node of a type (default: nearest emergency exit, stairs only)."""
        s = self.to_node(start)
        goals = [n.id for n in self.b.nodes.values() if n.type == node_type]
        if not goals:
            return None
        res = self._search(s, goals, mode, False)
        if res is None:
            return None
        _, nodes, edges, expanded = res
        return self._make_route(nodes, edges, mode, "dijkstra", expanded)

    # ------------------------------------------------------------------ positions, off-route, reroute
    def nearest_edge(self, x, y, floor):
        best = None
        for e in self.b.edges.values():
            if e.type not in HORIZONTAL:
                continue
            a, b = self.b.nodes[e.a], self.b.nodes[e.b]
            if a.floor != floor:
                continue
            d, t = _seg_dist(x, y, a.x, a.y, b.x, b.y)
            if best is None or d < best[0]:
                best = (d, e, t)
        return best

    def reroute(self, x, y, floor, goal, mode="auto", algorithm="astar"):
        """New route from a free position (for example after leaving the route)."""
        near = self.nearest_edge(x, y, floor)
        if near is None:
            return None
        d, e, t = near
        best = None
        for nid, along in ((e.a, t * e.length), (e.b, (1 - t) * e.length)):
            r = self.find_route(nid, goal, mode=mode, algorithm=algorithm)
            if r is None:
                continue
            extra = d + along
            total = extra / self.walk_speed + r.time_s
            if best is None or total < best[0]:
                best = (total, r, extra)
        if best is None:
            return None
        best[1].start_offset_m = best[2]
        return best[1]

    # ------------------------------------------------------------------ route construction
    def _make_route(self, nodes, edge_objs, mode, algorithm, expanded):
        b = self.b
        segs = []
        t = d = 0.0
        last_heading = None
        for i, e in enumerate(edge_objs):
            n0, n1 = b.nodes[nodes[i]], b.nodes[nodes[i + 1]]
            if e.type == "stairs":
                move, wait = e.length / self.stairs_speed, 0.0
            elif e.type == "elevator":
                move, wait = e.length / self.elevator_speed, 0.0
            else:
                move = e.length / self.walk_speed
                wait = self.elevator_wait_s if (e.type == "elevator_door" and n1.type == "elevator") else 0.0
            if e.type in VERTICAL:
                heading = None
            else:
                heading = math.degrees(math.atan2(n1.y - n0.y, n1.x - n0.x))
                last_heading = heading
            segs.append({"i": i, "edge": e.id, "type": e.type, "a": n0.id, "b": n1.id,
                         "x0": n0.x, "y0": n0.y, "f0": n0.floor, "x1": n1.x, "y1": n1.y, "f1": n1.floor,
                         "length": e.length, "move_s": move, "wait_s": wait,
                         "t0": t, "t1": t + wait + move, "d0": d, "d1": d + e.length, "heading": heading})
            t += wait + move
            d += e.length
        steps = self._build_steps(segs, nodes)
        for k, st in enumerate(steps):
            for j in range(st["seg_from"], st["seg_to"] + 1):
                if j < len(segs):
                    segs[j]["step"] = k
        return Route(self, nodes, [e.id for e in edge_objs], segs, steps, mode, algorithm, expanded)

    def place_name(self, node_id):
        return self._place_name(node_id)

    def _place_name(self, node_id):
        p = self.node_place.get(node_id)
        if p:
            return p.name
        n = self.b.nodes[node_id]
        return n.label or "your destination"

    def _build_steps(self, segs, nodes):
        b = self.b
        steps = []
        cur = None
        prev_heading = None
        ctx = "start"
        start_node = b.nodes[nodes[0]]
        for i, s in enumerate(segs):
            if s["type"] in VERTICAL:
                if cur:
                    steps.append(cur)
                    cur = None
                direction = "up" if s["f1"] > s["f0"] else "down"
                last = steps[-1] if steps else None
                if last and last["kind"] == "vertical" and last["via"] == s["type"] and last["dir"] == direction:
                    last["seg_to"] = i
                    last["to_floor"] = s["f1"]
                else:
                    steps.append({"kind": "vertical", "via": s["type"], "dir": direction, "seg_from": i, "seg_to": i,
                                  "from_floor": s["f0"], "to_floor": s["f1"], "node": s["a"]})
                prev_heading = None
                ctx = "after_stairs" if s["type"] == "stairs" else "after_elevator"
                continue
            h = s["heading"]
            turn = None if prev_heading is None else ((h - prev_heading + 180.0) % 360.0 - 180.0)
            if cur is not None and turn is not None and abs(turn) >= TURN_MIN_DEG:
                steps.append(cur)
                cur = None
            if cur is None:
                tn = turn if (turn is not None and abs(turn) >= TURN_MIN_DEG) else None
                cur = {"kind": "walk", "seg_from": i, "seg_to": i, "turn": tn, "ctx": ctx}
                ctx = "turn"
            cur["seg_to"] = i
            prev_heading = h
        if cur:
            steps.append(cur)

        goal_name = self._place_name(nodes[-1])
        start_name = self._place_name(nodes[0])
        out = []
        for k, st in enumerate(steps):
            a, c = segs[st["seg_from"]], segs[st["seg_to"]]
            st["d0"], st["d1"], st["t0"], st["t1"] = a["d0"], c["d1"], a["t0"], c["t1"]
            st["floor"] = a["f0"]
            st["from_node"], st["to_node"] = a["a"], c["b"]
            nxt = steps[k + 1] if k + 1 < len(steps) else None
            if st["kind"] == "vertical":
                node = b.nodes[st["node"]]
                label = self._place_name(st["node"]) if st["via"] == "elevator" or st["node"] in self.node_place else "the stairs"
                to_f = b.floor_label(st["to_floor"])
                if st["via"] == "stairs":
                    label = "the " + label if not label.lower().startswith("the ") else label
                    st["text"] = "Take %s %s to %s" % (label, st["dir"], to_f)
                else:
                    st["text"] = "Take %s %s to %s" % (label, st["dir"], to_f)
                st["distance_m"] = round(st["d1"] - st["d0"], 1)
                st["passes"] = []
            else:
                length = st["d1"] - st["d0"]
                dist = _plural(_round_m(length), "meter")
                turn = st.get("turn")
                if turn is not None:
                    word = "Turn around" if abs(turn) >= TURN_AROUND_DEG else ("Turn left" if turn > 0 else "Turn right")
                    head = "%s and walk %s" % (word, dist)
                elif st["ctx"] == "after_elevator":
                    head = "Leave the elevator and walk %s" % dist
                elif st["ctx"] == "after_stairs":
                    head = "Leave the stairs and walk %s" % dist
                elif st["ctx"] == "start" and start_node.type == "room":
                    head = "Leave %s and walk %s" % (start_name, dist)
                else:
                    head = "Walk straight %s" % dist
                end_node = b.nodes[st["to_node"]]
                tail = ""
                if nxt is None:
                    tail = " to " + goal_name
                elif nxt["kind"] == "vertical":
                    nm = self._place_name(st["to_node"])
                    tail = (" to " + nm) if nxt["via"] == "elevator" else (" to the " + nm if not nm.lower().startswith("the ") else " to " + nm)
                st["passes"] = self._passes(st, segs, nodes)
                text = head + tail
                if st["passes"]:
                    parts = ["%s on your %s" % (q["name"], q["side"]) for q in st["passes"]]
                    text += ". You pass " + ", ".join(parts[:-1]) + (" and " if len(parts) > 1 else "") + parts[-1]
                st["text"] = text
                st["distance_m"] = round(length, 1)
            st["index"] = k
            out.append(st)
        # arrival step
        last_seg = len(segs) - 1
        end_d = segs[-1]["d1"] if segs else 0.0
        end_t = segs[-1]["t1"] if segs else 0.0
        out.append({"kind": "arrive", "seg_from": last_seg + 1, "seg_to": last_seg, "index": len(out),   # owns no segment
                    "text": "You have arrived at " + goal_name, "distance_m": 0.0,
                    "d0": end_d, "d1": end_d, "t0": end_t, "t1": end_t,
                    "floor": segs[-1]["f1"] if segs else start_node.floor, "passes": [],
                    "from_node": nodes[-1], "to_node": nodes[-1]})
        return out

    def _passes(self, st, segs, nodes):
        """Rooms whose doors open onto the corridor that this step walks along (with left/right side)."""
        b = self.b
        found = []
        path_nodes = set(nodes)
        for j in range(st["seg_from"], st["seg_to"]):
            s = segs[j]
            if s["type"] != "corridor":
                continue
            node_id = s["b"]
            h = math.radians(s["heading"])
            cn = b.nodes[node_id]
            for door_id in self.door_links.get(node_id, []):
                if door_id in path_nodes:
                    continue
                dn = b.nodes[door_id]
                cross = math.cos(h) * (dn.y - cn.y) - math.sin(h) * (dn.x - cn.x)
                if abs(cross) < 1e-6:
                    continue
                room = b.rooms.get(dn.ref)
                if room is None:
                    continue
                found.append({"name": room.display_name, "side": "left" if cross > 0 else "right",
                              "at_m": round(s["d1"] - st["d0"], 1)})
        found.sort(key=lambda q: q["at_m"])
        return found[: self.max_passes]
