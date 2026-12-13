"""device_display.py - turns the navigation state into what the cane shows and sounds (no web code).

The ESP32 has a 16x2 LCD and a buzzer. This module makes the text (two lines of at most 16 plain ASCII
characters) and a beep code. Python stays the navigation brain; the ESP32 only displays this. The ESP32
still decides local obstacle warnings itself, and those always win over anything built here.

Beep codes: none, left, right, arrive, warn, emergency.
"""
import re

LCD_WIDTH = 16
BEEPS = ("none", "left", "right", "arrive", "warn", "emergency")

_SHORTEN = [
    (r"\.\s*You pass.*$", ""),                           # landmarks are for the voice, not the small LCD
    (r"^Starting\.\s*", ""),
    (r"\bTurn around\b", "U-turn"),
    (r"\b[Tt]urn left\b", "Left"),
    (r"\b[Tt]urn right\b", "Right"),
    (r"\b[Ww]alk straight\b", "Straight"),
    (r"\band walk\b", ""),
    (r"\b[Ww]alk\b", ""),
    (r"\bmeters?\b", "m"),
    (r"(\d)\s+m\b", r"\1m"),
    (r"\bthen\b", ""),
    (r"\bto the\b", "to"),
    (r"\bUse the\b", "Take"),
    (r"\belevator\b", "lift"),
    (r"\bElevator\b", "Lift"),
    (r"\bstairs\b", "stairs"),
    (r"\s+,", ","),
    (r",\s*,", ","),
    (r"\s{2,}", " "),
]


def ascii16(text):
    """Plain printable ASCII only, no line breaks."""
    return "".join(c if 32 <= ord(c) < 127 else "?" for c in str(text).replace("\n", " ").replace("\r", " "))


def compact(text):
    """Shorten a spoken instruction so it fits on a 16x2 LCD (it never grows the text)."""
    t = ascii16(text).strip()
    for pattern, repl in _SHORTEN:
        t = re.sub(pattern, repl, t)
    return re.sub(r"\s{2,}", " ", t).strip(" ,.")


def wrap2(text, width=LCD_WIDTH):
    """Word-wrap into exactly two lines of at most `width` characters; whatever does not fit is dropped."""
    lines, cur = [], ""
    for word in text.split():
        word = word[:width]
        if not cur:
            cur = word
        elif len(cur) + 1 + len(word) <= width:
            cur += " " + word
        else:
            lines.append(cur)
            cur = word
        if len(lines) == 2:
            break
    if len(lines) < 2 and cur:
        lines.append(cur)
    lines = (lines + ["", ""])[:2]
    return lines[0][:width], lines[1][:width]


def _beep_for_instruction(message):
    m = (message or "").lower()
    if m.startswith("turn left") or " turn left" in m[:30]:
        return "left"
    if m.startswith("turn right") or " turn right" in m[:30]:
        return "right"
    return "none"


def build_device_view(st):
    """st is NavSession.state(). Returns {"lcd1","lcd2","beep","msg_id","nav_state"}.
    A safety state is never hidden behind an old instruction."""
    ns = st.get("nav_state", "idle")
    message = st.get("message") or ""
    dest = st.get("destination") or ""
    floor = st.get("floor_number") or 1

    if ns == "sensor_stop":
        l1, l2, beep = "SENSOR STOPPED", "Stop and wait", "emergency"
    elif ns == "obstacle_stop":
        l1, l2, beep = "STOP! Obstacle", "Wait", "emergency"
    elif ns == "blocked_waiting":
        l1, l2, beep = "PATH BLOCKED", "Wait for new route", "warn"
    elif ns == "paused":
        l1, l2, beep = "PAUSED", dest, "none"
    elif ns == "arrived":
        l1, l2, beep = "ARRIVED", dest, "arrive"
    elif ns == "idle":
        l1, l2, beep = "Choose a place", "on the phone", "none"
    elif ns == "waiting_elevator":
        l1, l2, beep = "Wait for lift", "Floor %d" % floor, "none"
    elif ns == "riding_elevator":
        l1, l2, beep = "In the lift", "Floor %d" % floor, "none"
    elif ns == "on_stairs":
        l1, l2 = wrap2(compact(message) or "On the stairs")
        beep = "none"
    else:                                                # walking
        l1, l2 = wrap2(compact(message) or "Walk ahead")
        beep = _beep_for_instruction(message)
    return {
        "lcd1": ascii16(l1)[:LCD_WIDTH], "lcd2": ascii16(l2)[:LCD_WIDTH], "beep": beep,
        "msg_id": int(st.get("msg_id") or 0), "nav_state": ns,
    }


def to_text(view):
    """The 4-line plain-text format the ESP32 parses: LCD line 1, LCD line 2, beep code, message id."""
    return "%s\n%s\n%s\n%d\n" % (view["lcd1"], view["lcd2"], view["beep"], view["msg_id"])
