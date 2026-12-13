from flask import Flask, jsonify
from collections import deque
import threading
import time

app = Flask(__name__)

# SAMPLE BUILDING (one floor). Each line: (place A, place B, meters, instruction from A to B)
# When you get the real plan of your building, only this list must be changed.
CORRIDORS = [
    ("Entrance", "Hallway", 10, "Walk straight 10 meters to the main hallway"),
    ("Hallway", "Library", 12, "Turn left and walk 12 meters to the library"),
    ("Hallway", "Registrar", 8, "Turn right and walk 8 meters to the registrar office"),
    ("Hallway", "Cafeteria", 14, "Turn right and walk 14 meters to the cafeteria"),
    ("Hallway", "Corridor", 15, "Walk straight 15 meters to the east corridor"),
    ("Corridor", "Lab", 8, "Turn left and walk 8 meters to the lab"),
    ("Corridor", "Classroom", 10, "Turn right and walk 10 meters to the classroom"),
    ("Corridor", "Toilet", 6, "Walk straight 6 meters to the toilet"),
]

# Build the map in both directions: place -> {neighbor: spoken instruction}
MAP = {}
for a, b, meters, text in CORRIDORS:
    MAP.setdefault(a, {})[b] = text
    MAP.setdefault(b, {})[a] = "Turn around and walk %d meters back to the %s" % (
        meters, a.lower())

STEP_SECONDS = 4  # time the simulated person needs to walk to the next place

location = "Entrance"
# distance to the nearest obstacle (from Proteus, via the bridge)
obstacle_cm = 300
walking = False        # is the simulated person walking now?
destination = None     # where the person wants to go
route = []             # list of places on the current route
message = ""           # last thing the app must speak
msg_id = 0             # grows by 1 for every new message, so the app speaks it once
walk_id = 0            # identifies the current walking thread


@app.after_request
def add_cors(resp):
    resp.headers["Access-Control-Allow-Origin"] = "*"
    return resp


def find_route(start, goal):
    queue = deque([[start]])
    seen = {start}
    while queue:
        path = queue.popleft()
        if path[-1] == goal:
            return path
        for nxt in MAP[path[-1]]:
            if nxt not in seen:
                seen.add(nxt)
                queue.append(path + [nxt])
    return None


def say(text):
    global message, msg_id
    message = text
    msg_id += 1


def tag_detected(place):
    """The cane (or the app demo) detected the tag of a place."""
    global location, walking, destination, route
    location = place

    if destination is None:
        say("You are at the " + place)
        return

    if place == destination:
        say("You have arrived at the " + place)
        walking = False
        destination = None
        route = []
        return

    prefix = ""
    if place not in route:
        prefix = "Wrong way. New route. "
    path = find_route(place, destination)
    route = path
    say(prefix + "You are at the " + place + ". " + MAP[path[0]][path[1]])


def walker(my_id):
    """Simulated person: walks the route alone, place by place."""
    global walking
    waited = 0.0
    paused = False
    while True:
        if walk_id != my_id or not walking:
            return
        if obstacle_cm < 50:
            if not paused:
                paused = True
                say("Stop. Obstacle very close. Waiting")
            time.sleep(0.5)
            continue
        if paused:
            paused = False
            say("The way is clear. Continue")
        time.sleep(0.5)
        waited += 0.5
        if waited >= STEP_SECONDS:
            waited = 0.0
            path = find_route(location, destination)
            if path and len(path) > 1:
                tag_detected(path[1])


@app.route("/places")
def places():
    return jsonify(places=list(MAP.keys()))


@app.route("/state")
def state():
    alert = ""
    if obstacle_cm < 50:
        alert = "STOP! Obstacle very close"
    elif obstacle_cm < 100:
        alert = "Careful, obstacle ahead"
    return jsonify(
        location=location,
        obstacle_cm=obstacle_cm,
        alert=alert,
        walking=walking,
        destination=destination,
        message=message,
        msg_id=msg_id,
    )


@app.route("/move/<place>")
def move(place):
    # Demo button: "the cane detected the tag of this place"
    if place in MAP:
        tag_detected(place)
    return jsonify(location=location)


@app.route("/obstacle/<int:cm>")
def obstacle(cm):
    global obstacle_cm
    obstacle_cm = cm
    return jsonify(obstacle_cm=obstacle_cm)


@app.route("/route/<dest>")
def route_steps(dest):
    if dest not in MAP:
        return jsonify(error="Unknown place", steps=[])
    if location == dest:
        return jsonify(steps=["You are already at " + dest])
    path = find_route(location, dest)
    steps = [MAP[path[i]][path[i + 1]] for i in range(len(path) - 1)]
    steps.append("You have arrived at " + dest)
    return jsonify(steps=steps)


@app.route("/walk/<dest>")
def walk(dest):
    global walking, destination, route, walk_id
    if dest not in MAP:
        return jsonify(error="Unknown place")
    if location == dest:
        say("You are already at the " + dest)
        return jsonify(walking=False)
    destination = dest
    route = find_route(location, dest)
    walking = True
    walk_id += 1
    say("Starting. " + MAP[route[0]][route[1]])
    threading.Thread(target=walker, args=(walk_id,), daemon=True).start()
    return jsonify(walking=True, destination=dest)


@app.route("/stop")
def stop():
    global walking, destination, route
    walking = False
    destination = None
    route = []
    say("Walking stopped")
    return jsonify(walking=False)


app.run(host="0.0.0.0", port=5000)