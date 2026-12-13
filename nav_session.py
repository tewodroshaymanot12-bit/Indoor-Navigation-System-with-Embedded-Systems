"""
nav_session.py - live navigation state for the server (no web code, no building data).

A NavSession owns ONE simulated person who walks through the building.
  * tick(dt) moves the person smoothly along the route (called ~10 times a second by the server,
    or called directly by the tests with exact time steps).
  * The person can pause, resume, reset, be re-routed, and be stopped by an obstacle.
  * Obstacles (the Proteus distance sensor, sent to /obstacle/<cm>) stop the person; if the obstacle
    stays, the corridor piece in front of the person is BLOCKED in the graph and a new route is
    calculated. When the obstacle clears, the block is removed again.
  * Every spoken instruction is queued in `message` / `msg_id` (what the existing phone app reads)
    and in `messages` (a short history for newer clients).

Coordinates: meters, x = east, y = north. floor = 0,1,2 (shown as Floor 1,2,3).
"""
from __future__ import annotations

import math
import threading
from collections import deque

from nav_engine import MODES, NavError, VERTICAL, _seg_dist
from sensor import SensorError, SensorMonitor

OBSTACLE_STOP_CM = 50          # below this: "STOP! Obstacle very close"
OBSTACLE_CAREFUL_CM = 100      # below this: "Careful, obstacle ahead"; at or above: clear
BLOCK_AFTER_S = 3.0            # an obstacle this long blocks the corridor piece in front of the person
CAREFUL_SPEED_FACTOR = 0.5     # the person slows down in the "careful" zone
IMPROVE_BY_S = 3.0             # switch to a new route only if it is at least this much faster
SHORT_STEP_M = 3.0             # very short steps are spoken together with the next one
ARRIVE_RADIUS_M = 1.5          # a phone position this close to the end of the route counts as arrived
OFF_ROUTE_UPDATES = 3          # phone positions in a row off the route before a new route is calculated


class ApiError(Exception):
    """An error with an HTTP status code, turned into a JSON answer by the server."""

    def __init__(self, status, message, **extra):
        Exception.__init__(self, message)
        self.status = status
        self.message = message
        self.extra = extra


class NavSession:
    def __init__(self, engine, speed=1.0, sensor=None):
        self.e = engine
        self.b = engine.b
        self.lock = threading.RLock()
        self.speed = float(speed)              # simulation speed factor used by the server clock
        self.obstacle_cm = 300                 # last valid reading (300 = nothing seen yet)
        self.sensor = sensor or SensorMonitor()
        self.sensor_stop = False               # stopped because the sensor is stale / missing
        self.sim_time = 0.0
        self.msg_id = 0
        self.message = ""
        self.messages = deque(maxlen=30)
        self.route_id = 0
        self._full_reset()

    # ------------------------------------------------------------------ small helpers
    def _say(self, text, kind="guidance"):
        self.msg_id += 1
        self.message = text
        self.messages.append({"id": self.msg_id, "text": text, "kind": kind, "t": round(self.sim_time, 2)})

    def _default_start(self):
        ref = self.b.default_start
        if ref in self.b.nodes:
            return ref
        return self.e.places()[0].node

    def _full_reset(self, node_id=None):
        node = self.b.nodes[node_id or self._default_start()]
        self.pos = {"x": node.x, "y": node.y, "floor": node.floor, "floor_float": float(node.floor),
                    "z": node.floor * self.b.floor_height, "heading": 90.0, "state": "idle",
                    "step": -1, "segment": -1, "distance_m": 0.0}
        self.nav_active = False
        self.paused = False
        self.arrived = False
        self.route = None
        self.route_t = 0.0
        self.lead = None
        self.announced = -1
        self.dest_node = None
        self.dest_name = None
        self.mode = "auto"
        self.blocked_waiting = False
        self.obstacle_stop = False
        self.sensor_stop = False
        self.obstacle_time = 0.0
        self.ack = False                  # obstacle already handled (the person turned away from it)
        self.auto_blocked = set()
        self.pending_recalc = None
        self._last_state = "idle"
        self.external = False             # True: a real person (phone) supplies the position, nothing is simulated
        self.off_count = 0
        self.pose_info = None             # last raw position estimate sent by the phone

    def _check_mode(self, mode):
        if mode not in MODES:
            raise ApiError(400, "via must be one of: auto, stairs, elevator, accessible")

    def _where(self, x, y, floor):
        """Name of the room or corridor that contains the point."""
        eps = 1e-6
        for r in self.b.rooms.values():
            if r.floor != floor:
                continue
            rx, ry, rw, rh = r.rect
            if rx - eps <= x <= rx + rw + eps and ry - eps <= y <= ry + rh + eps:
                return r.display_name, r.id
        for c in self.b.corridors:
            if c["floor"] != floor:
                continue
            rx, ry, rw, rh = c["rect"]
            if rx - eps <= x <= rx + rw + eps and ry - eps <= y <= ry + rh + eps:
                return "Corridor, " + self.b.floor_label(floor), c["id"]
        return "Outside the building", None

    def _remaining_s(self):
        if self.route is None:
            return float("inf")
        rem = self.route.time_s - self.route_t
        if self.lead:
            rem += (self.lead["len"] - self.lead["pos"]) / self.e.walk_speed
        return rem

    def _summary(self, route, with_polyline=False):
        b = self.b
        d = {"start": route.start, "goal": route.goal, "goal_name": self.e.place_name(route.goal),
             "mode": route.mode, "length_m": round(route.length_m, 1), "time_s": round(route.time_s, 1),
             "floors": [b.floor_number(f) for f in route.floors],
             "uses_stairs": route.uses_stairs, "uses_elevator": route.uses_elevator,
             "steps": [s["text"] for s in route.steps],
             "step_details": route.to_dict()["steps"]}
        if with_polyline:
            d["polyline"] = route.polyline()
        return d

    # ------------------------------------------------------------------ position and movement
    def _refresh_pos(self):
        H = self.b.floor_height
        if self.lead:
            L = self.lead
            frac = 0.0 if L["len"] <= 0 else min(1.0, L["pos"] / L["len"])
            x = L["x0"] + (L["x1"] - L["x0"]) * frac
            y = L["y0"] + (L["y1"] - L["y0"]) * frac
            self.pos = {"x": x, "y": y, "floor": L["floor"], "floor_float": float(L["floor"]),
                        "z": L["floor"] * H, "heading": L["heading"], "state": "walking",
                        "step": 0, "segment": -1, "distance_m": 0.0}
        elif self.route is not None:
            self.pos = self.route.position_at_time(self.route_t)

    def _advance(self, dt):
        ws = self.e.walk_speed
        remaining = dt
        if self.lead:
            L = self.lead
            need = (L["len"] - L["pos"]) / ws
            use = min(remaining, need)
            L["pos"] += use * ws
            remaining -= use
            if L["pos"] >= L["len"] - 1e-9:
                self.lead = None
        if self.lead is None and remaining > 0:
            self.route_t = min(self.route.time_s, self.route_t + remaining)
        self._refresh_pos()

    def _after_move(self):
        p = self.pos
        if p["state"] == "waiting_elevator" and self._last_state != "waiting_elevator":
            self._say("Waiting for the elevator", "info")
        self._last_state = p["state"]
        if p["state"] == "arrived" and self.lead is None:
            self._arrive()
            return
        if p["step"] > self.announced:
            self._announce(p["step"])

    def _announce(self, k, prefix=""):
        """Speak step k. Very short walking steps are spoken together with the next step."""
        steps = self.route.steps
        if k >= len(steps):
            return
        if steps[k]["kind"] == "arrive":
            self.announced = k
            return
        parts = [steps[k]["text"]]
        j = k
        while (steps[j]["kind"] == "walk" and steps[j]["distance_m"] < SHORT_STEP_M and j + 1 < len(steps)
               and steps[j + 1]["kind"] == "walk"):
            j += 1
            t = steps[j]["text"]
            parts.append(t[0].lower() + t[1:])
        text = ", then ".join(parts)
        if steps[k].get("ctx") in ("after_elevator", "after_stairs"):
            prefix += "You are on %s. " % self.b.floor_label(steps[k]["floor"])
        self.announced = j
        self._say(prefix + text, "guidance")

    def _arrive(self):
        self._say(self.route.steps[-1]["text"], "arrive")
        self.nav_active = False
        self.arrived = True
        self.paused = False
        self.blocked_waiting = False
        self.lead = None
        self.pending_recalc = None

    def _adopt(self, cand, prefix=""):
        """Start following a (new) route from the person's current position."""
        self.route = cand
        self.route_t = 0.0
        self.route_id += 1
        self.announced = -1
        self.dest_node = cand.goal
        self.dest_name = self.e.place_name(cand.goal)
        self.nav_active = True
        self.arrived = False
        self.blocked_waiting = False
        n0 = self.b.nodes[cand.start]
        d = math.hypot(n0.x - self.pos["x"], n0.y - self.pos["y"])
        if d > 0.05 and n0.floor == self.pos["floor"]:
            self.lead = {"x0": self.pos["x"], "y0": self.pos["y"], "x1": n0.x, "y1": n0.y,
                         "floor": n0.floor, "len": d, "pos": 0.0,
                         "heading": math.degrees(math.atan2(n0.y - self.pos["y"], n0.x - self.pos["x"]))}
        else:
            self.lead = None
        self._refresh_pos()
        self._last_state = self.pos["state"]
        self._announce(0, prefix)

    def _end_navigation(self):
        self.nav_active = False
        self.paused = False
        self.arrived = False
        self.route = None
        self.lead = None
        self.blocked_waiting = False
        self.obstacle_stop = False
        self.sensor_stop = False
        self.obstacle_time = 0.0
        self.pending_recalc = None
        self.dest_node = None
        self.dest_name = None
        self.pos["state"] = "idle"

    # ------------------------------------------------------------------ recalculation
    def _recalculate(self, reason, force=False):
        """New route from the person's current position. Returns True if the route was replaced."""
        if not self.nav_active:
            return False
        if self.pos["state"] in ("riding_elevator", "on_stairs"):
            self.pending_recalc = (reason, force)          # not possible between floors; do it after
            return False
        cand = self.e.reroute(self.pos["x"], self.pos["y"], self.pos["floor"], self.dest_node, mode=self.mode)
        if cand is None:
            if force:
                self.blocked_waiting = True
                self._say("No route is available now. Waiting for the way to clear", "warning")
            return False
        new_remaining = cand.start_offset_m / self.e.walk_speed + cand.time_s
        if force or new_remaining < self._remaining_s() - IMPROVE_BY_S:
            prefix = {"wrong": "Wrong way. New route. ", "blocked": "The way is blocked. New route calculated. ",
                      "cleared": "The corridor is clear. Updated route. ", "manual": "Route updated. "}.get(reason, "New route. ")
            self._adopt(cand, prefix)
            return True
        return False

    def _route_blocked(self):
        if self.route is None:
            return False
        start = max(self.pos.get("segment", 0), 0)
        return any(s["edge"] in self.e.blocked for s in self.route.segments[start:])

    # ------------------------------------------------------------------ obstacles (Proteus sensor)
    def set_obstacle(self, raw):
        """A distance reading from the sensor (cm). Invalid readings are rejected with ApiError 400 and change
        nothing: not the stored value, not the timestamp."""
        with self.lock:
            try:
                self.obstacle_cm = self.sensor.submit(raw)
            except SensorError as exc:
                raise ApiError(400, "Invalid sensor reading: " + exc.reason,
                               sensor_status=self.sensor.status(), invalid_count=self.sensor.invalid_count)

    def sensor_info(self):
        with self.lock:
            return self.sensor.snapshot(OBSTACLE_CAREFUL_CM)

    def _on_foot(self):
        return (self.nav_active and not self.paused and not self.blocked_waiting
                and (self.lead is not None or self.pos["state"] == "walking"))

    def _update_sensor(self):
        """Safety rule: the person only walks while the path is KNOWN. If the sensor stopped reporting (stale), or
        none was ever heard and one is required, the person stops. Returns True while stopped for that reason."""
        if not self.nav_active:
            self.sensor_stop = False
            return False
        if not self.sensor.unsafe():
            if self.sensor_stop:
                self.sensor_stop = False
                self._say("Obstacle sensor is working again. Continue", "info")
            return False
        if self.sensor_stop:
            return True
        if self._on_foot():
            self.sensor_stop = True
            if self.sensor.status() == "stale":
                self._say("Obstacle sensor not responding. Stop and wait", "warning")
            else:
                self._say("Obstacle sensor not connected. Stop and wait", "warning")
        return self.sensor_stop

    def _walking_now(self):
        return (self.nav_active and not self.paused and not self.blocked_waiting
                and self.lead is None and self.pos["state"] == "walking")

    def _update_obstacle(self, dt):
        cm = self.obstacle_cm
        if cm >= OBSTACLE_CAREFUL_CM:                       # clear
            if self.obstacle_stop or self.auto_blocked or self.ack or self.obstacle_time:
                self._on_clear()
            return
        if cm >= OBSTACLE_STOP_CM:                          # careful zone: walk slowly, but do not stop
            if self.obstacle_stop:
                self.obstacle_stop = False
                self.obstacle_time = 0.0
                self._say("The way is clear. Continue", "info")
            return
        if self.ack:                                        # this obstacle was already handled
            return
        if not self.obstacle_stop:
            if not self._walking_now():
                return
            self.obstacle_stop = True
            self.obstacle_time = 0.0
            self._say("Stop. Obstacle very close. Waiting", "warning")
        self.obstacle_time += dt
        if self.obstacle_time >= BLOCK_AFTER_S:
            self._block_current_edge()

    def _block_current_edge(self):
        """The obstacle stays: block the corridor piece in front of the person and find another route."""
        seg = self.route.segments[self.pos["segment"]]
        self.e.block_edge(seg["edge"], "obstacle")
        self.auto_blocked.add(seg["edge"])
        self.ack = True
        self.obstacle_stop = False
        self.obstacle_time = 0.0
        new = self.e.find_route(seg["a"], self.dest_node, mode=self.mode)     # from where the person came from
        if new is None:
            self.blocked_waiting = True
            self._say("Path blocked and there is no other route. Waiting for the way to clear", "warning")
            return
        self._adopt(new, "The way is blocked. New route calculated. ")

    def _on_clear(self):
        was_stop = self.obstacle_stop
        self.obstacle_stop = False
        self.obstacle_time = 0.0
        self.ack = False
        if self.auto_blocked:
            for eid in list(self.auto_blocked):
                if self.e.blocked.get(eid) == "obstacle":
                    self.e.unblock_edge(eid)
            self.auto_blocked.clear()
            if self.nav_active:
                forced = self.blocked_waiting
                self.blocked_waiting = False
                if not self._recalculate("cleared", force=forced) and not self.blocked_waiting:
                    self._say("The way is clear. Continue", "info")
        elif was_stop and self.nav_active:
            self._say("The way is clear. Continue", "info")

    # ------------------------------------------------------------------ the clock
    def tick(self, dt):
        """Advance the simulation by dt seconds of simulated time."""
        with self.lock:
            if dt <= 0:
                return
            self.sim_time += dt
            if self.external:
                # A real person walks. Nothing is moved here and nobody is "stopped" for a missing sensor: the
                # state just says the path is unknown (see state()). A real obstacle sensor, if connected, still
                # produces the usual stop / re-route handling.
                self.sensor_stop = False
                if self.nav_active and not self.paused:
                    self._update_obstacle(dt)
                return
            if self._update_sensor():                  # path unknown: no walking, and the old reading is not used
                return
            self._update_obstacle(dt)
            if not self.nav_active or self.paused or self.blocked_waiting or self.obstacle_stop:
                return
            if self.pending_recalc and self.pos["state"] in ("walking", "waiting_elevator"):
                reason, force = self.pending_recalc
                self.pending_recalc = None
                self._recalculate(reason, force)
            eff = dt
            if (not self.ack and self.obstacle_cm < OBSTACLE_CAREFUL_CM
                    and (self.lead is not None or self.pos["state"] == "walking")):
                eff = dt * CAREFUL_SPEED_FACTOR
            self._advance(eff)
            self._after_move()

    # ------------------------------------------------------------------ commands
    def start(self, dest, mode="auto", start=None, external=False):
        with self.lock:
            self._check_mode(mode)
            if start:
                self._teleport_to(start, say=False)
            self._end_navigation()
            self.external = bool(external)       # the simulated walker (default) stays strict about the sensor
            self.off_count = 0
            self.pose_info = None
            if self.pos["state"] in ("riding_elevator", "on_stairs"):
                self.pos["state"] = "idle"
            try:
                goals = self.e.to_nodes(dest, near_floor=self.pos["floor"])
            except NavError:
                raise ApiError(404, "Unknown place", steps=[])
            for g in goals:
                n = self.b.nodes[g]
                if n.floor == self.pos["floor"] and math.hypot(n.x - self.pos["x"], n.y - self.pos["y"]) < 1.0:
                    name = self.e.place_name(g)
                    self._say("You are already at " + name, "info")
                    return {"walking": False, "destination": name, "destination_id": g, "mode": mode,
                            "steps": ["You are already at " + name], "message": self.message}
            cand = self.e.reroute(self.pos["x"], self.pos["y"], self.pos["floor"], dest, mode=mode)
            if cand is None:
                raise ApiError(409, "No route available (blocked corridors, or no %s)" % mode, steps=[])
            self.mode = mode
            self._adopt(cand, "Starting. ")
            return {"walking": True, "destination": self.dest_name, "destination_id": self.dest_node,
                    "mode": mode, "route": self._summary(cand), "message": self.message}

    def pause(self):
        with self.lock:
            if not self.nav_active:
                raise ApiError(409, "No active navigation")
            if not self.paused:
                self.paused = True
                self._say("Navigation paused", "info")

    def resume(self):
        with self.lock:
            if not self.nav_active:
                raise ApiError(409, "No active navigation")
            if self.paused:
                self.paused = False
                self._say("Navigation resumed", "info")

    def stop(self):
        """Cancel the navigation (the person stays where they are)."""
        with self.lock:
            self._end_navigation()
            self._say("Walking stopped", "info")

    def reset(self, to=None):
        """Cancel everything, put the person back at the start, and remove all corridor blocks."""
        with self.lock:
            node = None
            if to:
                try:
                    node = self.e.to_node(to)
                except NavError:
                    raise ApiError(404, "Unknown place")
            self.e.clear_blocks()
            self._full_reset(node)
            name, _ = self._where(self.pos["x"], self.pos["y"], self.pos["floor"])
            self._say("Navigation reset. You are at " + name, "info")

    def recalculate(self, mode=None):
        with self.lock:
            if not self.nav_active:
                raise ApiError(409, "No active navigation")
            if mode:
                self._check_mode(mode)
                self.mode = mode
            self._recalculate("manual", force=True)

    def _project_external(self, x, y, floor):
        """Closest point of the route to a real position: (distance_m, time_s on the route). Unlike
        Route.project, a lift or stairs segment seen from its ARRIVAL floor maps to the END of the ride."""
        best = (float("inf"), 0.0)
        for seg in self.route.segments:
            if seg["type"] in VERTICAL:
                if floor in (seg["f0"], seg["f1"]):
                    d = math.hypot(x - seg["x0"], y - seg["y0"])
                    if d < best[0]:
                        arrival = floor == seg["f1"] and seg["f0"] != seg["f1"]
                        t = seg["t0"] + seg["wait_s"] + (seg["move_s"] if arrival else 0.0)
                        best = (d, t)
            elif seg["f0"] == floor:
                d, t = _seg_dist(x, y, seg["x0"], seg["y0"], seg["x1"], seg["y1"])
                if d < best[0]:
                    best = (d, seg["t0"] + seg["wait_s"] + t * seg["move_s"])
        return best

    def follow(self, x, y, floor, heading=None, source="phone"):
        """A real person's estimated position (phone). Progress along the route and the spoken steps follow the
        person; the route is only recalculated after OFF_ROUTE_UPDATES consecutive off-route positions."""
        with self.lock:
            if floor not in self.b.floors:
                raise ApiError(400, "Unknown floor")
            if self.nav_active and not self.external:
                raise ApiError(409, "A simulated walk is running. Start phone navigation with /phone/start/<dest>")
            self.pose_info = {"x": round(float(x), 2), "y": round(float(y), 2), "floor": floor,
                              "heading": None if heading is None else round(float(heading), 1),
                              "source": str(source)[:20], "sim_time": round(self.sim_time, 2)}
            if not self.nav_active:
                self.set_position(x, y, floor, say=False)
                if heading is not None:
                    self.pos["heading"] = float(heading)
                return
            if self.paused or self.blocked_waiting:
                return
            d, t = self._project_external(x, y, floor)
            if d <= self.e.off_route_m:
                self.off_count = 0
                self.lead = None
                if (self.route.time_s - t) * self.e.walk_speed <= ARRIVE_RADIUS_M:
                    t = self.route.time_s                      # within the arrival radius of the destination
                self.route_t = t
                self._refresh_pos()
                if heading is not None:
                    self.pos["heading"] = float(heading)
                self._after_move()
                return
            self.off_count += 1
            if self.off_count >= OFF_ROUTE_UPDATES:
                self.off_count = 0
                self.set_position(x, y, floor, say=False)         # off the route: new route from here

    def _teleport_to(self, ref, say=True):
        try:
            node_id = self.e.to_node(ref, near_floor=self.pos["floor"])
        except NavError:
            raise ApiError(404, "Unknown place")
        n = self.b.nodes[node_id]
        self.set_position(n.x, n.y, n.floor, label=self.e.place_name(node_id) if node_id in self.e.node_place else None, say=say)

    def move_to_place(self, ref):
        """A tag was detected: the person is now at this place (used by the demo buttons and by tags)."""
        with self.lock:
            self._teleport_to(ref)

    def set_position(self, x, y, floor, label=None, say=True):
        with self.lock:
            if floor not in self.b.floors:
                raise ApiError(400, "Unknown floor")
            self.pos = {"x": float(x), "y": float(y), "floor": floor, "floor_float": float(floor),
                        "z": floor * self.b.floor_height, "heading": self.pos.get("heading", 90.0),
                        "state": "idle" if not self.nav_active else "walking", "step": -1, "segment": -1,
                        "distance_m": 0.0}
            self.lead = None
            name = label or self._where(x, y, floor)[0]
            if not self.nav_active:
                if say:
                    self._say("You are at " + name, "info")
                return
            d, t = self.route.project(x, y, floor) if self.route is not None else (float("inf"), 0.0)
            if self.route is not None and d <= self.e.off_route_m and not self.blocked_waiting:
                self.route_t = t                                   # on the route: just continue from here
                self._refresh_pos()
                self.announced = max(self.announced, self.pos["step"])
                if say:
                    self._say("You are at " + name, "info")
            else:
                self.obstacle_stop = False
                self._recalculate("wrong", force=True)             # off the route: new route

    def block(self, floor=None, x_from=None, x_to=None, edge=None, reason="manual"):
        with self.lock:
            if edge:
                if edge not in self.b.edges:
                    raise ApiError(404, "Unknown edge")
                self.e.block_edge(edge, reason)
                ids = [edge]
            else:
                if floor not in self.b.floors:
                    raise ApiError(400, "floor must be 0, 1 or 2 (index of the floor)")
                ids = self.e.block_corridor(floor, x_from, x_to, reason)
                if not ids:
                    raise ApiError(404, "No corridor in that range")
            if self.nav_active and self._route_blocked():
                self._recalculate("blocked", force=True)
            return ids

    def unblock(self, edge=None, everything=False):
        with self.lock:
            removed = []
            for eid, reason in list(self.e.blocked.items()):
                if edge and eid != edge:
                    continue
                if not (edge or everything) and reason != "manual":
                    continue
                self.e.unblock_edge(eid)
                self.auto_blocked.discard(eid)
                removed.append(eid)
            if removed and self.nav_active:
                forced = self.blocked_waiting
                self.blocked_waiting = False
                self._recalculate("cleared", force=forced)
            return removed

    # ------------------------------------------------------------------ information
    def route_for(self, dest, mode="auto", start=None):
        """Route from the person (or from `start`) without starting a navigation."""
        with self.lock:
            self._check_mode(mode)
            try:
                if start:
                    r = self.e.find_route(start, dest, mode=mode)
                else:
                    r = self.e.reroute(self.pos["x"], self.pos["y"], self.pos["floor"], dest, mode=mode)
            except NavError:
                raise ApiError(404, "Unknown place", steps=[])
            if r is None:
                raise ApiError(409, "No route available (blocked corridors, or no %s)" % mode, steps=[])
            if not start and not r.steps[:-1]:
                name = self.e.place_name(r.goal)
                return r, ["You are already at " + name]
            return r, [s["text"] for s in r.steps]

    def options(self, dest, start=None):
        with self.lock:
            out = {}
            for mode in ("auto", "stairs", "elevator"):
                try:
                    r, _ = self.route_for(dest, mode, start)
                    out[mode] = {"length_m": round(r.length_m, 1), "time_s": round(r.time_s, 1),
                                 "floors": [self.b.floor_number(f) for f in r.floors],
                                 "uses_stairs": r.uses_stairs, "uses_elevator": r.uses_elevator,
                                 "steps": len(r.steps) - 1}
                except ApiError as exc:
                    if exc.status == 404 and "Unknown place" in exc.message:
                        raise
                    out[mode] = None
            return out

    def places_legacy(self):
        names = [p.name for p in self.e.places()]
        return list(dict.fromkeys(names))                    # unique names, same order

    def place_items(self):
        return [{"id": p.id, "name": p.name, "floor": p.floor, "floor_number": self.b.floor_number(p.floor),
                 "type": p.type, "node": p.node} for p in self.e.places()]

    def blocked_list(self):
        out = []
        for eid, reason in self.e.blocked.items():
            e = self.b.edges[eid]
            a, b = self.b.nodes[e.a], self.b.nodes[e.b]
            out.append({"edge": eid, "type": e.type, "floor": a.floor, "x0": a.x, "y0": a.y, "x1": b.x, "y1": b.y,
                        "reason": reason})
        return out

    def _nav_state(self):
        if not self.nav_active:
            return "arrived" if self.arrived else "idle"
        if self.paused:
            return "paused"
        if self.blocked_waiting:
            return "blocked_waiting"
        if self.sensor_stop:
            return "sensor_stop"
        if self.obstacle_stop:
            return "obstacle_stop"
        return self.pos["state"] if self.pos["state"] != "arrived" else "walking"

    def navigation(self):
        with self.lock:
            if self.route is None:
                return {"active": False, "arrived": self.arrived}
            d = self._summary(self.route, with_polyline=True)
            d.update({"active": self.nav_active, "arrived": self.arrived, "route_id": self.route_id})
            return d

    def state(self):
        with self.lock:
            p = self.pos
            name, room_id = self._where(p["x"], p["y"], p["floor"])
            cm = self.obstacle_cm
            sensor = self.sensor.snapshot(OBSTACLE_CAREFUL_CM)
            alert = "STOP! Obstacle very close" if cm < OBSTACLE_STOP_CM else (
                "Careful, obstacle ahead" if cm < OBSTACLE_CAREFUL_CM else "")
            if sensor["status"] == "stale" or (sensor["status"] == "no_sensor" and sensor["required"]):
                alert = "Obstacle sensor not responding: path unknown"      # an old reading must not look like "clear"
            progress = None
            if self.route is not None:
                lead_len = self.lead["len"] if self.lead else 0.0
                lead_done = self.lead["pos"] if self.lead else 0.0
                total = self.route.length_m + lead_len
                done = lead_done + (0.0 if self.lead else p.get("distance_m", 0.0))
                if self.arrived:
                    done = total
                k = max(0, min(p["step"], len(self.route.steps) - 1))
                nxt = self.route.steps[k + 1]["text"] if k + 1 < len(self.route.steps) else None
                progress = {"percent": round(100.0 * done / total, 1) if total > 0 else 100.0,
                            "done_m": round(done, 1), "total_m": round(total, 1),
                            "eta_s": round(max(0.0, self._remaining_s()), 1) if self.nav_active else 0.0,
                            "step_index": k, "steps_total": len(self.route.steps) - 1,
                            "current_step": self.route.steps[k]["text"], "next_step": nxt}
            return {
                "ok": True,
                # --- fields read by the existing phone app (unchanged meaning) ---
                "location": name, "obstacle_cm": cm, "alert": alert,
                "walking": self.nav_active and not self.paused,
                "destination": self.dest_name if self.nav_active else None,
                "message": self.message, "msg_id": self.msg_id,
                # --- new fields ---
                "location_id": room_id,
                "destination_id": self.dest_node if self.nav_active else None,
                "nav_state": self._nav_state(), "paused": self.paused, "mode": self.mode,
                "floor": p["floor"], "floor_number": self.b.floor_number(p["floor"]),
                "floor_label": self.b.floor_label(p["floor"]),
                "position": {"x": round(p["x"], 3), "y": round(p["y"], 3), "z": round(p["z"], 3),
                             "floor": p["floor"], "floor_float": round(p["floor_float"], 3),
                             "heading": round(p["heading"], 1), "state": p["state"]},
                "route_id": self.route_id, "progress": progress,
                "blocked": self.blocked_list(), "messages": list(self.messages)[-10:],
                "speed": self.speed, "sim_time": round(self.sim_time, 2),
                # --- sensor freshness (never "clear" unless a fresh reading says so) ---
                "sensor": sensor, "sensor_status": sensor["status"], "path_clear": sensor["path_clear"],
                # --- phone positioning (external=True: a real person supplies the position) ---
                "external": self.external, "pose": self.pose_info,
            }
