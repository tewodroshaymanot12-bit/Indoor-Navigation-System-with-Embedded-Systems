#!/usr/bin/env python3
"""
generate_sample_building.py  (development tool, NOT used at run time)

Writes building_sample.json: a 3-floor sample university building.
The navigation engine only reads the JSON file. When you have the real plan of your
building, you can write your own JSON in the same format (by hand or with a script like
this one) and the engine, the server and the viewers work without any code change.

Coordinates: meters. x = east (0..48), y = north (0..20). y points UP (north).
Floors: index 0,1,2  (shown to people as Floor 1, Floor 2, Floor 3).
"""
import json
import os

FLOOR_H = 3.6          # floor-to-floor height (m)
WIDTH, DEPTH = 48.0, 20.0
CORR_Y0, CORR_Y1 = 8.5, 11.5   # central corridor band, 3 m wide
CORR_Y = 10.0                  # corridor centre line
SOUTH_H = CORR_Y0              # south row depth 8.5 m
NORTH_Y = CORR_Y1              # north row starts here, depth 8.5 m
STAIR_PATH_M = 11.0            # walking length of one floor of stairs (two flights + landing)
EXIT_W_X, EXIT_E_X = 0.5, 47.5 # emergency exit nodes at both corridor ends

FLOORS = [
    {"index": 0, "number": 1, "name": "Ground floor"},
    {"index": 1, "number": 2, "name": "Floor 2"},
    {"index": 2, "number": 3, "name": "Floor 3"},
]

DOOR_W = {"classroom": 1.0, "computer_lab": 1.2, "office": 0.9, "library": 2.4,
          "reception": 3.0, "restroom": 0.9, "stairwell": 1.2, "elevator": 1.4}


def room(code, rtype, name, number, x, w, row, y=None, h=None, door=True):
    """row 'S' = south of the corridor (door in its north wall); row 'N' = north of the corridor."""
    if row == "S":
        y = 0.0 if y is None else y
        h = SOUTH_H if h is None else h
    else:
        y = NORTH_Y if y is None else y
        h = (DEPTH - NORTH_Y) if h is None else h
    return {"code": code, "type": rtype, "name": name, "number": number,
            "x": x, "y": y, "w": w, "h": h, "row": row, "door": door}


# Rooms that are the same on every floor (north side of the corridor)
def common_north():
    return [
        room("STW", "stairwell", "West Stairs", None, 0, 6, "N"),
        room("WC", "restroom", "Restroom", None, 17, 5, "N"),
        room("ELA", "elevator", "Elevator A", None, 22, 2.5, "N", h=2.5),
        room("ELB", "elevator", "Elevator B", None, 24.5, 2.5, "N", h=2.5),
        room("MECH", "service", "Mechanical room", None, 22, 5, "N", y=14.0, h=6.0, door=False),
        room("STE", "stairwell", "East Stairs", None, 42, 6, "N"),
    ]


FLOOR_ROOMS = {
    0: [  # Ground floor: entrance, reception, classrooms 101-104, offices, computer lab 107
        room("101", "classroom", "Classroom", "101", 0, 9, "S"),
        room("102", "classroom", "Classroom", "102", 9, 9, "S"),
        room("REC", "reception", "Reception", None, 18, 12, "S"),
        room("103", "classroom", "Classroom", "103", 30, 9, "S"),
        room("104", "classroom", "Classroom", "104", 39, 9, "S"),
        room("105", "office", "Office", "105", 6, 5.5, "N"),
        room("106", "office", "Office", "106", 11.5, 5.5, "N"),
        room("107", "computer_lab", "Computer Lab", "107", 27, 10, "N"),
        room("108", "office", "Office", "108", 37, 5, "N"),
    ],
    1: [  # Floor 2: library, classrooms 201-204, offices 205-206
        room("201", "classroom", "Classroom", "201", 0, 9, "S"),
        room("LIB", "library", "Library", None, 9, 27, "S"),
        room("202", "classroom", "Classroom", "202", 36, 12, "S"),
        room("203", "classroom", "Classroom", "203", 6, 7, "N"),
        room("206", "office", "Office", "206", 13, 4, "N"),
        room("204", "classroom", "Classroom", "204", 27, 8, "N"),
        room("205", "office", "Office", "205", 35, 7, "N"),
    ],
    2: [  # Floor 3: computer labs 301-302, classrooms 303-304, offices 305-306, seminar 307
        room("303", "classroom", "Classroom", "303", 0, 12, "S"),
        room("304", "classroom", "Classroom", "304", 12, 12, "S"),
        room("306", "office", "Department Office", "306", 24, 12, "S"),
        room("307", "classroom", "Seminar Room", "307", 36, 12, "S"),
        room("301", "computer_lab", "Computer Lab", "301", 6, 11, "N"),
        room("302", "computer_lab", "Computer Lab", "302", 27, 10, "N"),
        room("305", "office", "Office", "305", 37, 5, "N"),
    ],
}


def fmt(x):
    return ("%g" % x)


def windows_for(rect, rtype, avoid):
    """Windows on the exterior walls only (absolute coordinates along the wall)."""
    if rtype in ("elevator", "service"):
        return []
    x, y, w, h = rect
    out = []

    def span(wall, s0, s1):
        length = s1 - s0
        if length < 2.0:
            return
        cnt = max(1, int(length // 3.5))
        sp = length / cnt
        for i in range(cnt):
            c = s0 + sp * (i + 0.5)
            a, b = round(c - 0.8, 2), round(c + 0.8, 2)
            if any(wl == wall and not (b <= aa or a >= bb) for (wl, aa, bb) in avoid):
                continue
            out.append({"wall": wall, "a": a, "b": b})

    if abs(y) < 1e-9:
        span("S", x, x + w)
    if abs(y + h - DEPTH) < 1e-9:
        span("N", x, x + w)
    if abs(x) < 1e-9:
        span("W", y, y + h)
    if abs(x + w - WIDTH) < 1e-9:
        span("E", y, y + h)
    return out


def build():
    rooms, corridors, openings, nodes, edges = [], [], [], [], []

    def add_node(nid, f, x, y, ntype, ref=None, label=""):
        n = {"id": nid, "floor": f, "x": round(x, 3), "y": round(y, 3), "type": ntype}
        if ref:
            n["ref"] = ref
        if label:
            n["label"] = label
        nodes.append(n)

    def add_edge(a, b, etype, length_m=None):
        e = {"id": a + "~" + b, "a": a, "b": b, "type": etype}
        if length_m is not None:
            e["length_m"] = length_m
        edges.append(e)

    for f in range(3):
        fl_rooms = FLOOR_ROOMS[f] + common_north()
        corridors.append({"id": "F%d-COR" % f, "floor": f, "rect": [0.0, CORR_Y0, WIDTH, CORR_Y1 - CORR_Y0]})

        # openings: main entrance (ground floor only) and two emergency exits on every floor
        avoid = []
        if f == 0:
            openings.append({"id": "F0-ENT", "floor": 0, "type": "entrance", "name": "Main Entrance",
                             "wall": "S", "x": 24.0, "y": 0.0, "width": 3.0, "node": "ENT:F0"})
            avoid.append(("S", 22.5, 25.5))
        openings.append({"id": "F%d-EXW" % f, "floor": f, "type": "exit", "name": "Emergency Exit West",
                         "wall": "W", "x": 0.0, "y": CORR_Y, "width": 1.5, "node": "X:F%d:W" % f})
        openings.append({"id": "F%d-EXE" % f, "floor": f, "type": "exit", "name": "Emergency Exit East",
                         "wall": "E", "x": WIDTH, "y": CORR_Y, "width": 1.5, "node": "X:F%d:E" % f})

        corridor_xs = {EXIT_W_X, EXIT_E_X}
        door_info = []   # (room id, door x, door y, corridor x)

        for r in fl_rooms:
            rid = "F%d-%s" % (f, r["number"] or r["code"])
            rect = [r["x"], r["y"], r["w"], r["h"]]
            rd = {"id": rid, "floor": f, "type": r["type"], "name": r["name"], "number": r["number"],
                  "rect": rect, "windows": windows_for(rect, r["type"], avoid)}
            cx, cy = r["x"] + r["w"] / 2.0, r["y"] + r["h"] / 2.0
            if r["door"]:
                dy = CORR_Y0 if r["row"] == "S" else CORR_Y1
                rd["door"] = {"x": cx, "y": dy, "wall": "N" if r["row"] == "S" else "S",
                              "width": DOOR_W.get(r["type"], 1.0)}
            rooms.append(rd)
            if not r["door"]:
                continue                      # service room: no navigation node
            ntype = {"elevator": "elevator", "stairwell": "stairs"}.get(r["type"], "room")
            center = "N:" + rid
            door = "D:" + rid
            add_node(center, f, cx, cy, ntype, ref=rid)
            add_node(door, f, cx, dy, "door", ref=rid)
            corridor_xs.add(cx)
            door_info.append((rid, cx, dy, r["type"]))

        # corridor chain nodes along the centre line
        xs = sorted(corridor_xs)
        for x in xs:
            if x == EXIT_W_X:
                add_node("X:F%d:W" % f, f, x, CORR_Y, "exit", ref="F%d-EXW" % f, label="Emergency Exit West")
            elif x == EXIT_E_X:
                add_node("X:F%d:E" % f, f, x, CORR_Y, "exit", ref="F%d-EXE" % f, label="Emergency Exit East")
            else:
                add_node("K:F%d:%s" % (f, fmt(x)), f, x, CORR_Y, "corridor")

        def kid(x):
            if x == EXIT_W_X:
                return "X:F%d:W" % f
            if x == EXIT_E_X:
                return "X:F%d:E" % f
            return "K:F%d:%s" % (f, fmt(x))

        for a, b in zip(xs[:-1], xs[1:]):
            add_edge(kid(a), kid(b), "corridor")

        for rid, cx, dy, rtype in door_info:
            center, door = "N:" + rid, "D:" + rid
            if rtype == "elevator":
                add_edge(door, center, "elevator_door")
            else:
                add_edge(center, door, "room")
            add_edge(kid(cx), door, "door")

        if f == 0:
            add_node("ENT:F0", 0, 24.0, 0.5, "entrance", ref="F0-ENT", label="Main Entrance")
            add_edge("ENT:F0", "N:F0-REC", "door")

    # vertical links
    for f in range(2):
        for code in ("STW", "STE"):
            add_edge("N:F%d-%s" % (f, code), "N:F%d-%s" % (f + 1, code), "stairs", STAIR_PATH_M)
        for code in ("ELA", "ELB"):
            add_edge("N:F%d-%s" % (f, code), "N:F%d-%s" % (f + 1, code), "elevator", FLOOR_H)

    return {
        "meta": {
            "name": "Sample University Building",
            "units": "meters",
            "floor_height_m": FLOOR_H,
            "footprint": {"width": WIDTH, "depth": DEPTH},
            "y_axis": "north (y increases towards the north / top of the plan)",
            "default_start": "ENT:F0",
            "note": "SAMPLE DATA. Replace this file with the data of your real building.",
        },
        "floors": FLOORS,
        "rooms": rooms,
        "corridors": corridors,
        "openings": openings,
        "nodes": nodes,
        "edges": edges,
    }


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    out = os.path.join(here, "..", "building_sample.json")
    data = build()
    with open(out, "w") as fh:
        json.dump(data, fh, indent=1)
    print("wrote", os.path.normpath(out), "rooms=%d nodes=%d edges=%d" % (len(data["rooms"]), len(data["nodes"]), len(data["edges"])))
