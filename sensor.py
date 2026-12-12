"""
sensor.py - the obstacle sensor as seen by the server (no web code, no serial code).

The Proteus / hardware side sends distance readings to the server (GET /obstacle/<cm>).
This module only keeps track of those readings:

  * validation   - a reading must be a whole number of centimetres, 0 .. max_cm, written with digits only
  * timestamp    - the moment the last VALID reading arrived (monotonic clock, not affected by clock changes)
  * freshness    - a reading older than timeout_s is STALE
  * status       - "no_sensor" (nothing received yet), "ok" (fresh reading), "stale" (the readings stopped)

Rule used everywhere: an unknown sensor state is NEVER a clear path.
  path_clear() is True only for a fresh reading that is >= clear_cm. Otherwise it is False (obstacle) or None (unknown).
"""
import math
import re
import threading
import time

SENSOR_MAX_CM = 1000            # HC-SR04 type sensors work up to about 400 cm; larger values are a bad reading
DEFAULT_TIMEOUT_S = 5.0         # no valid reading for this long = stale
_DIGITS = re.compile(r"[0-9]{1,5}\Z")


class SensorError(ValueError):
    """A reading that is not accepted. .reason is a short text for the answer to the sender."""

    def __init__(self, reason):
        ValueError.__init__(self, reason)
        self.reason = reason


def parse_reading(raw, max_cm=SENSOR_MAX_CM):
    """Return the reading as int centimetres, or raise SensorError."""
    if isinstance(raw, bool):
        raise SensorError("reading must be a number")
    if isinstance(raw, int):
        value = raw
    elif isinstance(raw, str):
        if not _DIGITS.match(raw):                      # no spaces, signs, decimals, exponents, other digit scripts
            raise SensorError("reading must be a whole number of centimetres written with digits only")
        value = int(raw)
    else:
        raise SensorError("reading must be a whole number of centimetres")
    if value < 0:
        raise SensorError("reading cannot be negative")
    if value > max_cm:
        raise SensorError("reading is out of range (0 to %d cm)" % max_cm)
    return value


_OFF_WORDS = ("0", "false", "no", "off")


def parse_required(value):
    """Strict mode switch from the environment. Unset, empty or unknown text means STRICT (fail-safe);
    only an explicit 0 / false / no / off turns it off (controlled development and testing only)."""
    if value is None:
        return True
    return str(value).strip().lower() not in _OFF_WORDS


class SensorMonitor:
    def __init__(self, timeout_s=DEFAULT_TIMEOUT_S, required=True, clock=None, max_cm=SENSOR_MAX_CM):
        timeout_s = float(timeout_s)
        if not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ValueError("sensor timeout must be a positive number of seconds")
        self.timeout_s = timeout_s
        # True (the default, fail-safe): walking is not allowed until a sensor has reported a fresh valid reading.
        # False is an explicit opt-out for controlled development/testing only.
        self.required = bool(required)
        self.max_cm = int(max_cm)
        self.clock = clock or time.monotonic
        self._lock = threading.RLock()
        self.value = None                       # last valid reading (cm)
        self.t_valid = None                     # clock time of the last valid reading
        self.readings = 0
        self.invalid_count = 0
        self.last_invalid = None                # {"value": text, "reason": text, "t": clock time}

    # ------------------------------------------------------------------ input
    def submit(self, raw):
        """Accept a reading (returns the int) or reject it (raises SensorError). A rejected reading does NOT
        refresh the timestamp, so a sensor that only sends garbage becomes stale like a silent one."""
        with self._lock:
            try:
                value = parse_reading(raw, self.max_cm)
            except SensorError as exc:
                self.invalid_count += 1
                self.last_invalid = {"value": str(raw)[:40], "reason": exc.reason, "t": self.clock()}
                raise
            self.value = value
            self.t_valid = self.clock()
            self.readings += 1
            return value

    # ------------------------------------------------------------------ freshness
    def age(self):
        with self._lock:
            return None if self.t_valid is None else max(0.0, self.clock() - self.t_valid)

    def status(self):
        with self._lock:
            if self.t_valid is None:
                return "no_sensor"
            return "ok" if self.age() <= self.timeout_s else "stale"

    def unsafe(self):
        """True when the path cannot be trusted and the person must not walk on:
        the readings stopped (stale), or no sensor was ever heard and one is required."""
        st = self.status()
        return st == "stale" or (st == "no_sensor" and self.required)

    def path_clear(self, clear_cm):
        """True: fresh reading and nothing within clear_cm.  False: fresh reading with an obstacle.
        None: unknown (no sensor or stale). Unknown is never reported as clear."""
        with self._lock:
            if self.status() != "ok":
                return None
            return self.value >= clear_cm

    # ------------------------------------------------------------------ report
    def snapshot(self, clear_cm=100):
        with self._lock:
            st = self.status()
            age = self.age()
            li = None
            if self.last_invalid:
                li = {"value": self.last_invalid["value"], "reason": self.last_invalid["reason"],
                      "age_s": round(max(0.0, self.clock() - self.last_invalid["t"]), 2)}
            return {
                "status": st,                                   # no_sensor | ok | stale
                "connected": st == "ok",                        # fresh readings are arriving
                "ever_connected": self.t_valid is not None,
                "valid": st == "ok",                            # the reading below can be trusted
                "reading_cm": self.value,                       # last valid reading (None before the first)
                "age_s": None if age is None else round(age, 2),
                "timeout_s": self.timeout_s,
                "required": self.required,
                "path_clear": self.path_clear(clear_cm),        # True / False / None (unknown)
                "readings": self.readings,
                "invalid_count": self.invalid_count,
                "last_invalid": li,
                "max_cm": self.max_cm,
            }
