"""Map filter: poor fixes and impossible jumps stay in the input, off the line."""
import math
from datetime import datetime, timedelta, timezone

from track_quality import (
    ACCURACY_HARD_DROP_M,
    ACCURACY_TRACK_MAX_M,
    clean_track,
    haversine_m,
    ingest_decision,
)

BASE = datetime(2026, 6, 1, 9, 0, tzinfo=timezone.utc)
ORIGIN = (12.9716, 77.5946)


def ts(seconds):
    return (BASE + timedelta(seconds=seconds)).isoformat()


def at(north, east, **extra):
    lat = ORIGIN[0] + north / 111_320
    lng = ORIGIN[1] + east / (111_320 * math.cos(math.radians(ORIGIN[0])))
    return {"lat": lat, "lng": lng, **extra}


def test_thresholds_match_the_ping_api():
    assert ACCURACY_HARD_DROP_M == 500
    assert ACCURACY_TRACK_MAX_M == 50


def test_filter_does_not_mutate_or_drop_the_raw_list():
    raw = [
        at(0, 0, accuracy=10, timestamp=ts(0), ping_id="a"),
        at(0, 800, accuracy=120, timestamp=ts(30), ping_id="b"),
        at(0, 40, accuracy=12, timestamp=ts(60), ping_id="c"),
    ]
    snapshot = [dict(p) for p in raw]
    cleaned = clean_track(raw)
    assert raw == snapshot
    assert [p["ping_id"] for p in raw] == ["a", "b", "c"]
    assert [p["ping_id"] for p in cleaned["points"]] == ["a", "c"]
    assert cleaned["hidden"] == 1


def test_impossible_jump_is_hidden_and_the_return_is_kept():
    raw = [
        at(0, 0, accuracy=10, timestamp=ts(0)),
        at(0, 2000, accuracy=10, timestamp=ts(10)),
        at(0, 15, accuracy=10, timestamp=ts(40)),
    ]
    kept = clean_track(raw)["points"]
    assert len(kept) == 2
    assert haversine_m(kept[0], raw[0]) < 1
    assert haversine_m(kept[1], raw[2]) < 1


def test_city_speed_is_kept():
    raw = [
        at(0, 0, accuracy=10, timestamp=ts(0)),
        at(0, 400, accuracy=10, timestamp=ts(20)),
    ]
    assert len(clean_track(raw)["points"]) == 2


def test_check_in_anchor_stays_even_when_coarse():
    raw = [
        at(0, 0, accuracy=90, timestamp=ts(0), source="check_in"),
        at(0, 30, accuracy=12, timestamp=ts(60), source="ping"),
        at(0, 40, accuracy=180, timestamp=ts(90), source="ping"),
    ]
    ids = [p.get("source") for p in clean_track(raw)["points"]]
    assert ids == ["check_in", "ping"]


def test_checkout_teleport_is_kept_but_not_a_solid_join():
    raw = [
        at(0, 0, accuracy=10, timestamp=ts(0), source="ping"),
        at(0, 2000, accuracy=10, timestamp=ts(5), source="check_out"),
    ]
    kept = clean_track(raw)["points"]
    assert len(kept) == 2
    assert kept[1]["gap_before"] is True
    assert kept[1]["source"] == "check_out"


def test_silence_is_a_gap_and_smoothing_does_not_cross_it():
    raw = [
        at(0, 0, accuracy=8, timestamp=ts(0)),
        at(20, 40, accuracy=8, timestamp=ts(30)),
        at(0, 80, accuracy=8, timestamp=ts(60)),
        at(0, 2500, accuracy=8, timestamp=ts(60 + 600)),
        at(20, 2540, accuracy=8, timestamp=ts(60 + 630)),
        at(0, 2580, accuracy=8, timestamp=ts(60 + 660)),
    ]
    cleaned = clean_track(raw)
    assert cleaned["points"][3]["gap_before"] is True
    assert cleaned["points"][3]["gap_seconds"] >= 600
    # The point just before the gap is the end of its own segment, so the
    # far side must not drag it.
    assert haversine_m(cleaned["smoothed"][2], cleaned["points"][2]) < 1
    assert haversine_m(cleaned["smoothed"][1], cleaned["points"][1]) > 5


def test_quick_out_and_back_is_a_spike():
    raw = [
        at(0, 0, accuracy=8, timestamp=ts(0)),
        at(100, 0, accuracy=8, timestamp=ts(20)),
        at(0, 5, accuracy=8, timestamp=ts(40)),
        at(100, 0, accuracy=8, timestamp=ts(60)),
        at(0, 8, accuracy=8, timestamp=ts(80)),
    ]
    kept = clean_track(raw)["points"]
    assert len(kept) == 3
    for point in kept:
        assert haversine_m(point, raw[0]) < 20


def test_a_real_corner_is_not_a_spike():
    raw = [
        at(0, 0, accuracy=8, timestamp=ts(0)),
        at(200, 0, accuracy=8, timestamp=ts(60)),
        at(200, 200, accuracy=8, timestamp=ts(120)),
    ]
    assert len(clean_track(raw)["points"]) == 3


def test_missing_accuracy_is_kept_for_old_rows():
    raw = [
        at(0, 0, timestamp=ts(0)),
        at(0, 30, timestamp=ts(60)),
    ]
    assert len(clean_track(raw)["points"]) == 2


def test_accuracy_boundary():
    raw = [
        at(0, 0, accuracy=50, timestamp=ts(0)),
        at(0, 20, accuracy=50.1, timestamp=ts(30)),
        at(0, 40, accuracy=49, timestamp=ts(60)),
    ]
    kept = clean_track(raw)["points"]
    assert [p["accuracy"] for p in kept] == [50, 49]


def test_ingest_flags_without_discarding_the_reading():
    good = at(0, 0, accuracy=12, timestamp=ts(0))
    coarse = at(0, 10, accuracy=80, timestamp=ts(30))
    jump = at(0, 2000, accuracy=10, timestamp=ts(40))
    assert ingest_decision(coarse, good) == "low_accuracy"
    assert coarse["lat"] and coarse["accuracy"] == 80
    assert ingest_decision(jump, good) == "impossible_jump"
    assert jump["lng"]
    assert ingest_decision(at(0, 40, accuracy=15, timestamp=ts(60)), good) is None
    assert ingest_decision(at(0, 0, accuracy=1500, timestamp=ts(0)), None) == "low_accuracy"
