"""
navigation.py - indoor navigation server (Flask, port 5000).

Used by: the phone app (index.html in the WebView) and bridge.py (Proteus, calls /obstacle/<cm>).

Files
  building_sample.json  the building (replace it with your real building)
  nav_engine.py         routes, directions, blocking          (no web code)
  nav_session.py        the walking simulation and obstacles  (no web code)
  navigation.py         this file: only the web API

Existing endpoints (same names, same answers as before, with extra fields added):
  /places  /state  /move/<place>  /obstacle/<cm>  /route/<dest>  /walk/<dest>  /stop
New endpoints:
  /health /building /options/<dest> /navigation /pause /resume /reset /recalculate
  /block /unblock /blocks /position /speed /sensor /device /device/text
  /buildings /phone/start/<dest> /phone/pose      (phone-driven navigation, see android/README.md)
Optional query parameters:  via=auto|stairs|elevator|accessible   from=<place>

Safety: strict sensor mode is ON by default. Navigation does not move until a fresh valid /obstacle reading has
arrived, stops when readings go stale (NAV_SENSOR_TIMEOUT, default 5 s) and resumes only after fresh valid ones.
NAV_SENSOR_REQUIRED=0 turns this off for development/testing only.

Device: /device (JSON) and /device/text (4 plain lines) tell the cane's LCD and buzzer what to show. With
NAV_DEVICE_TOKEN set, /obstacle and /device* require the header X-Device-Token.

Every answer is JSON with "ok": true or false. Errors also carry "error" and an HTTP status
(400 bad request, 404 unknown thing, 409 not possible now, 500 server problem).
"""
import hmac
import math
import os
import sys
import threading
import time
import traceback

from flask import Flask, jsonify, request, redirect, send_from_directory

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from nav_engine import Building, NavEngine          # noqa: E402
from nav_session import ApiError, NavSession        # noqa: E402
from device_display import build_device_view, to_text   # noqa: E402
from sensor import DEFAULT_TIMEOUT_S, SensorMonitor, parse_required   # noqa: E402

DEFAULT_BUILDING = os.path.join(HERE, "building_sample.json")


def make_app(building_path=None, speed=1.0, sensor_timeout=None, sensor_required=None, clock=None, device_token=None):
    building = Building.load(building_path or os.environ.get("NAV_BUILDING", DEFAULT_BUILDING))
    problems = building.validate()
    if problems:
        raise SystemExit("The building data has problems:\n  " + "\n  ".join(problems[:20]))
    if sensor_timeout is None:
        sensor_timeout = float(os.environ.get("NAV_SENSOR_TIMEOUT", DEFAULT_TIMEOUT_S))
    if sensor_required is None:
        # Strict by default: nobody walks until a fresh valid sensor reading arrives. Opt out ONLY for
        # development/testing with NAV_SENSOR_REQUIRED=0 (or sensor_required=False in code).
        sensor_required = parse_required(os.environ.get("NAV_SENSOR_REQUIRED"))
    monitor = SensorMonitor(timeout_s=sensor_timeout, required=sensor_required, clock=clock)
    session = NavSession(NavEngine(building), speed=speed, sensor=monitor)
    app = Flask(__name__)
    app.session = session

    # Optional shared secret for the cane (ESP32): when NAV_DEVICE_TOKEN is set, /obstacle and /device* need the
    # header X-Device-Token. Unset (default) = open, exactly like before (the original Proteus bridge sends none).
    if device_token is None:
        device_token = os.environ.get("NAV_DEVICE_TOKEN") or None
    app.device_token_required = bool(device_token)

    @app.before_request
    def check_device_token():
        if device_token and (request.path.startswith("/obstacle/") or request.path.startswith("/device")):
            sent = request.headers.get("X-Device-Token", "")
            if not hmac.compare_digest(sent.encode("utf-8"), device_token.encode("utf-8")):
                return jsonify({"ok": False, "error": "device token required"}), 401
        return None

    # ---------------------------------------------------------------- common answers
    def ok(**kw):
        kw["ok"] = True
        return jsonify(kw)

    def fail(status, message, **extra):
        extra.update({"ok": False, "error": message})
        return jsonify(extra), status

    @app.after_request
    def add_cors(resp):
        resp.headers["Access-Control-Allow-Origin"] = "*"
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
        resp.headers["Cache-Control"] = "no-store"
        return resp

    # ---------------------------------------------------------------- 3D viewer (static files in the viewer folder)
    viewer_dir = os.path.join(HERE, "viewer")

    @app.route("/viewer")
    def viewer_redirect():
        return redirect("/viewer/", code=302)

    @app.route("/viewer/")
    def viewer_index():
        return send_from_directory(viewer_dir, "index.html")

    @app.route("/viewer/<path:name>")
    def viewer_file(name):
        return send_from_directory(viewer_dir, name)

    @app.errorhandler(ApiError)
    def on_api_error(exc):
        return fail(exc.status, exc.message, **exc.extra)

    @app.errorhandler(404)
    def on_404(_):
        return fail(404, "Not found")

    @app.errorhandler(405)
    def on_405(_):
        return fail(405, "Method not allowed")

    @app.errorhandler(Exception)
    def on_error(exc):
        traceback.print_exc()                       # the server keeps running
        return fail(500, "Internal server error")

    def via():
        return request.args.get("via", "auto").lower()

    def number(name, default=None):
        raw = request.args.get(name)
        if raw is None:
            if default is None:
                raise ApiError(400, "Missing parameter: " + name)
            return default
        try:
            return float(raw)
        except ValueError:
            raise ApiError(400, "Parameter %s must be a number" % name)

    BOTH = ["GET", "POST"]

    # ---------------------------------------------------------------- existing endpoints
    @app.route("/places")
    def places():
        return ok(places=session.places_legacy(), items=session.place_items())

    @app.route("/state")
    def state():
        return jsonify(session.state())

    @app.route("/move/<place>", methods=BOTH)
    def move(place):
        session.move_to_place(place)
        s = session.state()
        return ok(location=s["location"], floor=s["floor"], message=s["message"], msg_id=s["msg_id"])

    @app.route("/obstacle/<value>", methods=BOTH)
    def obstacle(value):
        session.set_obstacle(value)                  # 400 with a reason if the reading is not valid
        s = session.state()
        return ok(obstacle_cm=s["obstacle_cm"], alert=s["alert"], nav_state=s["nav_state"],
                  sensor_status=s["sensor_status"], path_clear=s["path_clear"])

    @app.route("/device")
    def device():
        """Read-only: what the cane's LCD and buzzer should show now."""
        view = build_device_view(session.state())
        return ok(**view)

    @app.route("/device/text")
    def device_text():
        """Same as /device as 4 plain-text lines for the ESP32: LCD line 1, LCD line 2, beep code, message id."""
        resp = app.response_class(to_text(build_device_view(session.state())), mimetype="text/plain")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.route("/sensor")
    def sensor_status():
        return ok(sensor=session.sensor_info())

    @app.route("/route/<dest>")
    def route(dest):
        r, steps = session.route_for(dest, via(), request.args.get("from"))
        info = session._summary(r) if r.steps[:-1] else None
        return ok(steps=steps, route=info)

    @app.route("/walk/<dest>", methods=BOTH)
    def walk(dest):
        return ok(**session.start(dest, via(), request.args.get("from")))

    # ---------------------------------------------------------------- phone-driven navigation
    # A real person walks holding the phone; the app sends its ESTIMATED position (dead reckoning, or the demo
    # simulator). Python stays the navigation brain: it follows the person along the route and speaks the steps.
    # The simulated walker (/walk) is separate and keeps its strict sensor rule.
    @app.route("/buildings")
    def buildings():
        floors = [{"floor": f, "number": building.floor_number(f), "label": building.floor_label(f)}
                  for f in sorted(building.floors)]
        return ok(buildings=[{"id": "main", "name": building.name, "floors": floors}], selected="main")

    @app.route("/phone/start/<dest>", methods=BOTH)
    def phone_start(dest):
        return ok(**session.start(dest, via(), request.args.get("from"), external=True))

    @app.route("/phone/pose", methods=BOTH)
    def phone_pose():
        x, y = number("x"), number("y")
        if not (math.isfinite(x) and math.isfinite(y)) or abs(x) > 1000 or abs(y) > 1000:
            raise ApiError(400, "x and y must be finite numbers within 1000 m")
        raw_heading = request.args.get("heading")
        heading = None
        if raw_heading is not None:
            heading = number("heading")
            if not math.isfinite(heading):
                raise ApiError(400, "heading must be a finite number")
        floor_value = number("floor", 0)
        if not math.isfinite(floor_value) or floor_value != int(floor_value):
            raise ApiError(400, "floor must be a whole number")
        session.follow(x, y, int(floor_value), heading, request.args.get("source", "phone"))
        st = session.state()
        keep = ("location", "location_id", "floor", "floor_label", "floor_number", "position", "nav_state", "message",
                "msg_id", "alert", "progress", "destination", "walking", "external", "sensor_status", "path_clear",
                "route_id")
        return ok(**{k: st[k] for k in keep})

    @app.route("/stop", methods=BOTH)
    def stop():
        session.stop()
        return ok(walking=False, message=session.message)

    # ---------------------------------------------------------------- new endpoints
    @app.route("/health")
    def health():
        return ok(status="running", building=building.name, floors=len(building.floors),
                  sensor_status=session.sensor.status())

    @app.route("/building")
    def building_data():
        return ok(building=building.data)

    @app.route("/options/<dest>")
    def options(dest):
        return ok(options=session.options(dest, request.args.get("from")))

    @app.route("/navigation")
    def navigation():
        return ok(**session.navigation())

    @app.route("/pause", methods=BOTH)
    def pause():
        session.pause()
        s = session.state()
        return ok(nav_state=s["nav_state"], message=s["message"])

    @app.route("/resume", methods=BOTH)
    def resume():
        session.resume()
        s = session.state()
        return ok(nav_state=s["nav_state"], message=s["message"])

    @app.route("/reset", methods=BOTH)
    def reset():
        session.reset(request.args.get("to"))
        s = session.state()
        return ok(nav_state=s["nav_state"], location=s["location"], message=s["message"])

    @app.route("/recalculate", methods=BOTH)
    def recalculate():
        mode = request.args.get("via")
        session.recalculate(mode.lower() if mode else None)
        s = session.state()
        return ok(nav_state=s["nav_state"], mode=s["mode"], message=s["message"])

    @app.route("/block", methods=BOTH)
    def block():
        edge = request.args.get("edge")
        if edge:
            ids = session.block(edge=edge)
        else:
            ids = session.block(floor=int(number("floor")), x_from=number("from"), x_to=number("to"))
        return ok(blocked=ids, blocks=session.blocked_list())

    @app.route("/unblock", methods=BOTH)
    def unblock():
        removed = session.unblock(edge=request.args.get("edge"), everything=request.args.get("all") == "1")
        return ok(unblocked=removed, blocks=session.blocked_list())

    @app.route("/blocks")
    def blocks():
        return ok(blocks=session.blocked_list())

    @app.route("/position", methods=BOTH)
    def position():
        if request.args.get("place"):
            session.move_to_place(request.args["place"])
        elif request.args.get("x") is not None:
            session.set_position(number("x"), number("y"), int(number("floor", 0)))
        return ok(**{k: v for k, v in session.state().items() if k in
                     ("location", "floor", "floor_label", "position", "nav_state")})

    @app.route("/speed", methods=BOTH)
    @app.route("/speed/<value>", methods=BOTH)
    def speed_route(value=None):
        if value is not None:
            try:
                v = float(value)
            except ValueError:
                raise ApiError(400, "speed must be a number")
            if not 0.1 <= v <= 50:
                raise ApiError(400, "speed must be between 0.1 and 50")
            session.speed = v
        return ok(speed=session.speed)

    return app


def run_clock(session, interval=0.1):
    """Background clock: moves the simulated person in real time (times session.speed)."""
    last = time.monotonic()
    while True:
        time.sleep(interval)
        now = time.monotonic()
        dt = min(now - last, 1.0)                    # a long pause (sleep mode) must not cause a jump
        last = now
        try:
            session.tick(dt * session.speed)
        except Exception:
            traceback.print_exc()


if __name__ == "__main__":
    app = make_app(speed=float(os.environ.get("NAV_SPEED", "1.0")))
    if not app.session.sensor.required:
        print("WARNING: strict sensor safety is OFF (NAV_SENSOR_REQUIRED=0). Development/testing only.", file=sys.stderr)
    threading.Thread(target=run_clock, args=(app.session,), daemon=True).start()
    app.run(host="0.0.0.0", port=int(os.environ.get("NAV_PORT", "5000")), threaded=True)
