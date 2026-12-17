"""Decide which stored GPS pings belong on a field-staff track.

Raw points stay in Mongo. Callers use this module to skip drawing a poor
fix, to break the line where the phone stopped reporting, and to nudge the
polyline a few metres so GPS wander does not zigzag. Nothing here deletes
a stored document.
"""
import math
from datetime import datetime, timezone

# Readings worse than this are not stored. Matches the existing ping API.
ACCURACY_HARD_DROP_M = 500
# Stored, but left off the drawn track. About one city block of doubt.
ACCURACY_TRACK_MAX_M = 50
# Faster than this, after subtracting both accuracy radii, is not a real move.
# 45 m/s is 162 km/h.
MAX_SPEED_MPS = 45
# A longer silence is a gap (screen off, permission off, app backgrounded).
GAP_SECONDS = 300
# A quick out-and-back inside this span is GPS noise, not a visit around a block.
SPIKE_MAX_SPAN_M = 80
SPIKE_MIN_EXTRA_M = 60
SPIKE_MAX_SECONDS = 180
# Smoothing may not drag a point farther than this.
MAX_SMOOTH_M = 12

ANCHORS = ("check_in", "check_out")
EARTH_M = 6_371_000


def haversine_m(a, b) -> float:
    lat1 = math.radians(float(a["lat"]))
    lat2 = math.radians(float(b["lat"]))
    dlat = lat2 - lat1
    dlng = math.radians(float(b["lng"]) - float(a["lng"]))
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlng / 2) ** 2
    return 2 * EARTH_M * math.asin(min(1.0, math.sqrt(max(0.0, h))))


def accuracy_m(point) -> float | None:
    if not isinstance(point, dict):
        return None
    raw = point.get("accuracy")
    if raw is None:
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return value


def point_time(point):
    if not isinstance(point, dict):
        return None
    raw = point.get("timestamp")
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def seconds_between(a, b):
    ta, tb = point_time(a), point_time(b)
    if ta is None or tb is None:
        return None
    return (tb - ta).total_seconds()


def is_anchor(point) -> bool:
    return isinstance(point, dict) and point.get("source") in ANCHORS


def valid_coord(point) -> bool:
    if not isinstance(point, dict):
        return False
    try:
        lat = float(point["lat"])
        lng = float(point["lng"])
    except (KeyError, TypeError, ValueError):
        return False
    return math.isfinite(lat) and math.isfinite(lng) and abs(lat) <= 90 and abs(lng) <= 180


def is_coarse(point) -> bool:
    acc = accuracy_m(point)
    return acc is not None and acc > ACCURACY_TRACK_MAX_M


def impossible_jump(prev, point, dt_seconds=None, honor_anchor=True) -> bool:
    """True when the implied speed stays above MAX_SPEED_MPS after accuracy slack."""
    if not prev or not point:
        return False
    if honor_anchor and is_anchor(point):
        return False
    dt = dt_seconds if dt_seconds is not None else seconds_between(prev, point)
    if dt is None:
        return False
    if dt < 1:
        dt = 1
    excess = haversine_m(prev, point) - ((accuracy_m(prev) or 0) + (accuracy_m(point) or 0))
    return excess > 0 and (excess / dt) > MAX_SPEED_MPS


def ingest_decision(point, previous):
    """Why a new ping should stay off the track, or None to keep it.

    Accuracy above ACCURACY_HARD_DROP_M is also "low_accuracy". The ping
    endpoint refuses to store that case; milder coarse fixes are stored and
    flagged so the raw reading is not thrown away.
    """
    acc = accuracy_m(point)
    if acc is not None and acc > ACCURACY_TRACK_MAX_M:
        return "low_accuracy"
    if impossible_jump(previous, point):
        return "impossible_jump"
    return None


def _is_spike(a, b, c) -> bool:
    if is_anchor(b):
        return False
    dt = seconds_between(a, c)
    if dt is None or dt < 0 or dt > SPIKE_MAX_SECONDS:
        return False
    ac = haversine_m(a, c)
    if ac > SPIKE_MAX_SPAN_M:
        return False
    extra = haversine_m(a, b) + haversine_m(b, c) - ac
    return extra >= SPIKE_MIN_EXTRA_M


def _drop_spikes(points):
    current = points
    for _ in range(3):
        if len(current) < 3:
            return current
        nxt = [current[0]]
        for i in range(1, len(current) - 1):
            if _is_spike(nxt[-1], current[i], current[i + 1]):
                continue
            nxt.append(current[i])
        nxt.append(current[-1])
        if len(nxt) == len(current):
            return nxt
        current = nxt
    return current


def _cap_move(raw, target, limit):
    dist = haversine_m(raw, target)
    if dist <= limit or dist == 0:
        return {"lat": target["lat"], "lng": target["lng"]}
    scale = limit / dist
    return {
        "lat": raw["lat"] + (target["lat"] - raw["lat"]) * scale,
        "lng": raw["lng"] + (target["lng"] - raw["lng"]) * scale,
    }


def _smooth_segment(points):
    out = [{"lat": p["lat"], "lng": p["lng"]} for p in points]
    if len(points) < 3:
        return out
    for i in range(1, len(points) - 1):
        window = points[i - 1:i + 2]
        weights = []
        for p in window:
            acc = accuracy_m(p)
            if acc is None or acc <= 0:
                acc = 15.0
            weights.append(1.0 / max(acc, 5.0) ** 2)
        total = sum(weights) or 1.0
        lat = sum(p["lat"] * w for p, w in zip(window, weights)) / total
        lng = sum(p["lng"] * w for p, w in zip(window, weights)) / total
        out[i] = _cap_move(points[i], {"lat": lat, "lng": lng}, MAX_SMOOTH_M)
    return out


def _ordered(pings):
    rows = [p for p in pings if isinstance(p, dict)]
    if rows and all(point_time(p) is not None for p in rows):
        return sorted(rows, key=point_time)
    return list(rows)


def clean_track(pings):
    """Return the points to draw, a smoothed polyline, and how many were hidden.

    `points` keep the stored coordinates. `smoothed` is only for the line.
    A point with `gap_before` is the first fix after a silence or an
    impossible jump, so the line to it must not be drawn solid.
    The input list and its dicts are not modified.
    """
    ordered = _ordered(pings or [])
    precise = []
    for point in ordered:
        if not valid_coord(point):
            continue
        if is_anchor(point) or not is_coarse(point):
            precise.append(point)
    paced = []
    for point in precise:
        prev = paced[-1] if paced else None
        if prev is not None and impossible_jump(prev, point):
            continue
        paced.append(point)
    kept = _drop_spikes(paced)
    annotated = []
    for i, point in enumerate(kept):
        if i == 0:
            annotated.append({**point, "gap_before": False, "gap_seconds": 0})
            continue
        dt = seconds_between(kept[i - 1], point)
        jump = impossible_jump(kept[i - 1], point, honor_anchor=False)
        gap = jump or (dt is not None and dt >= GAP_SECONDS)
        annotated.append({**point, "gap_before": gap, "gap_seconds": dt or 0})
    smoothed = []
    start = 0
    for i, point in enumerate(annotated):
        if i > 0 and point["gap_before"]:
            smoothed.extend(_smooth_segment(annotated[start:i]))
            start = i
    smoothed.extend(_smooth_segment(annotated[start:]))
    return {"points": annotated, "smoothed": smoothed, "hidden": len(ordered) - len(annotated)}
