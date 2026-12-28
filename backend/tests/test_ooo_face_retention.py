"""Out-of-office snapshots, face-probe scoring, and the 45-day photo purge."""
import asyncio
import os
from datetime import datetime, timedelta, timezone

os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")
os.environ.setdefault("DB_NAME", "test_database")
os.environ.setdefault("WEBHOOK_CRON_SECRET", "test-secret")
os.environ.setdefault("VAPID_PUBLIC_KEY", "test-public")
os.environ.setdefault("VAPID_PRIVATE_KEY", "test-private")
os.environ.setdefault("VAPID_SUBJECT", "mailto:test@example.com")

import pytest

import face_engine
import flagged_retention
import photo_access
import server
from conftest import TINY_JPEG_B64


NOW = datetime(2026, 12, 15, 12, tzinfo=timezone.utc)
OLD = (NOW - timedelta(days=50)).isoformat()
FRESH = (NOW - timedelta(days=10)).isoformat()


def test_redact_hides_profile_and_punch_photos_from_everyone_but_admin():
    payload = {
        "name": "Ada",
        "avatar_path": "gtg-attendance/avatars/ada/a.jpg",
        "picture": "https://example.com/a.jpg",
        "face_photo_path": "gtg-attendance/enrollment/ada/f.jpg",
        "check_in_photo_path": "gtg-attendance/checkin/ada/in.jpg",
        "photo_path": "gtg-attendance/visit/ada/v.jpg",
        "chat": {"photo_path": "gtg-attendance/chat/room/c.jpg"},
        "document": {"path": "gtg-attendance/documents/ada/id.pdf"},
        "image_b64": "abc",
    }
    hidden = photo_access.redact_stored_photos(payload, {"role": "sub_admin"})
    employee = photo_access.redact_stored_photos(payload, {"role": "employee"})
    admin = photo_access.redact_stored_photos(payload, {"role": "admin"})
    for view in (hidden, employee):
        assert view["name"] == "Ada"
        assert "avatar_path" not in view and "picture" not in view
        assert "face_photo_path" not in view and "check_in_photo_path" not in view
        assert "photo_path" not in view and "image_b64" not in view
        assert view["chat"]["photo_path"].endswith("c.jpg")
        assert view["document"]["path"].endswith("id.pdf")
    assert admin["avatar_path"].endswith("a.jpg")
    assert admin["photo_path"].endswith("v.jpg")
    assert admin["check_in_photo_path"].endswith("in.jpg")


def test_lighting_enhancement_lifts_a_dark_frame():
    cv2 = pytest.importorskip("cv2")
    import numpy as np
    dark = np.full((64, 64, 3), 14, dtype=np.uint8)
    before = float(cv2.cvtColor(dark, cv2.COLOR_BGR2GRAY).mean())
    lifted = face_engine.enhance_bgr(dark, before)
    after = float(cv2.cvtColor(lifted, cv2.COLOR_BGR2GRAY).mean())
    assert after > before + 5
    bigger = face_engine.upscale_frame(dark)
    assert bigger.shape[0] == 128


def test_forty_five_day_purge_plan_keeps_fresh_flagged_and_all_enrolments():
    enrolment = "gtg-attendance/enrollment/ada/face.jpg"
    avatar = "gtg-attendance/avatars/ada/a.jpg"
    attendance = [
        {
            "record_id": "old-flag",
            "check_in": OLD,
            "check_in_photo_path": "gtg-attendance/checkin/ada/flag.jpg",
            "check_in_face_review": True,
            "check_in_face_review_reason": "face mismatch",
            "check_out": FRESH,
            "check_out_photo_path": "gtg-attendance/checkout/ada/fresh-flag.jpg",
            "check_out_face_review": True,
            "breaks": [{
                "start": OLD,
                "start_photo_path": "gtg-attendance/break_start/ada/old.jpg",
                "start_face_verified": False,
                "start_face_review_reason": "low confidence",
                "end": FRESH,
                "end_photo_path": enrolment,
            }],
        },
        {
            "record_id": "plain-old",
            "check_in": OLD,
            "check_in_photo_path": "gtg-attendance/checkin/ada/plain.jpg",
        },
    ]
    alerts = [
        {"alert_id": "gfa_old", "photo_path": "gtg-attendance/ooo/ada/gfa_old.jpg", "created_at": OLD},
        {"alert_id": "gfa_new", "photo_path": "gtg-attendance/ooo/ada/gfa_new.jpg", "photo_captured_at": FRESH, "created_at": OLD},
    ]
    anomalies = [{
        "alert_id": "anm_1",
        "created_at": OLD,
        "photo_path": "gtg-attendance/checkin/ada/flag.jpg",
        "details": {
            "photo_path": "gtg-attendance/checkin/ada/flag.jpg",
            "events": [
                {"at": OLD, "photo_path": "gtg-attendance/checkin/ada/flag.jpg"},
                {"at": FRESH, "photo_path": "gtg-attendance/checkout/ada/fresh-flag.jpg"},
            ],
        },
    }]
    plan = flagged_retention.collect_expiry(
        attendance, alerts, anomalies, {enrolment, avatar}, NOW,
    )
    assert "gtg-attendance/checkin/ada/flag.jpg" in plan["paths"]
    assert "gtg-attendance/break_start/ada/old.jpg" in plan["paths"]
    assert "gtg-attendance/ooo/ada/gfa_old.jpg" in plan["paths"]
    assert "gtg-attendance/checkout/ada/fresh-flag.jpg" not in plan["paths"]
    assert "gtg-attendance/ooo/ada/gfa_new.jpg" not in plan["paths"]
    assert "gtg-attendance/checkin/ada/plain.jpg" not in plan["paths"]
    assert enrolment not in plan["paths"] and avatar not in plan["paths"]
    assert plan["attendance"]["old-flag"]["check_in_photo_path"] is None
    assert plan["attendance"]["old-flag"]["check_in_photo_expired"] is True
    assert plan["attendance"]["old-flag"]["breaks"][0]["start_photo_path"] is None
    assert plan["attendance"]["old-flag"]["breaks"][0]["end_photo_path"] == enrolment
    assert "check_out_photo_path" not in plan["attendance"]["old-flag"]
    assert "plain-old" not in plan["attendance"]
    assert plan["alerts"]["gfa_old"]["photo_expired"] is True
    assert "gfa_new" not in plan["alerts"]
    assert plan["anomalies"]["anm_1"]["photo_expired"] is True
    events = plan["anomalies"]["anm_1"]["details"]["events"]
    assert events[0]["photo_path"] is None and events[0]["photo_expired"] is True
    assert events[1]["photo_path"].endswith("fresh-flag.jpg")


class _Col:
    def __init__(self, docs=None):
        self.docs = [dict(doc) for doc in (docs or [])]

    def find(self, query=None, projection=None):
        return self

    async def to_list(self, limit):
        return [dict(doc) for doc in self.docs[:limit]]

    async def find_one(self, query=None, projection=None):
        for doc in self.docs:
            if all(doc.get(key) == value for key, value in (query or {}).items()):
                return dict(doc)
        return None

    async def insert_one(self, doc):
        self.docs.append(dict(doc))

    async def update_one(self, query, update):
        for doc in self.docs:
            if all(doc.get(key) == value for key, value in query.items()):
                doc.update(update.get("$set") or {})
                return


class _DB:
    def __init__(self):
        self.attendance = _Col()
        self.geofence_alerts = _Col()
        self.anomaly_alerts = _Col()
        self.users = _Col()
        self.sites = _Col()


def test_purge_deletes_the_file_and_records_freed_bytes(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "LOCAL_STORAGE_DIR", tmp_path)
    path = server.upload_face_image("ada", TINY_JPEG_B64, "ooo")
    enrolment = server.upload_face_image("ada", TINY_JPEG_B64, "enrollment")
    db = _DB()
    db.attendance.docs.append({
        "record_id": "old-flag",
        "check_in": OLD,
        "check_in_photo_path": path,
        "check_in_face_review": True,
        "check_in_face_review_reason": "face mismatch",
    })
    db.users.docs.append({"user_id": "ada", "face_photo_path": enrolment, "avatar_path": None})
    monkeypatch.setattr(server, "db", db)
    summary = asyncio.run(server.run_flagged_photo_purge())
    assert summary["files"] == 1 and summary["bytes"] > 0
    assert not (tmp_path / path).exists()
    assert (tmp_path / enrolment).is_file()
    assert db.attendance.docs[0]["check_in_photo_path"] is None
    assert db.attendance.docs[0]["check_in_photo_expired"] is True


def test_out_of_office_alert_copies_the_punch_photo_and_the_branch(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "LOCAL_STORAGE_DIR", tmp_path)
    source = server.upload_face_image("ada", TINY_JPEG_B64, "checkin")
    db = _DB()
    monkeypatch.setattr(server, "db", db)
    monkeypatch.setattr(server, "spawn_push", lambda *args, **kwargs: None)

    async def branches():
        return [{
            "unit_id": "site_hq", "name": "HQ", "lat": 12.97, "lng": 77.59,
            "radius_m": 100, "address": "Mysuru Road",
        }]

    monkeypatch.setattr(server, "geofenced_branches", branches)
    record = {
        "record_id": "att_1", "date": "2026-12-15", "user_id": "ada",
        "check_in_photo_path": source,
    }
    asyncio.run(server.track_zone(
        {"user_id": "ada", "name": "Ada", "field_staff": False},
        record, 13.2, 77.59, 8,
    ))
    assert len(db.geofence_alerts.docs) == 1
    alert = db.geofence_alerts.docs[0]
    assert alert["nearest_branch"] == "HQ"
    assert alert["branch_lat"] == 12.97 and alert["branch_radius_m"] == 100
    assert alert["branch_address"] == "Mysuru Road"
    assert alert["photo_path"].startswith("gtg-attendance/ooo/ada/")
    assert alert["photo_missing"] is False
    assert (tmp_path / alert["photo_path"]).is_file()
    assert (tmp_path / source).is_file()

    none = server.snapshot_ooo_photo("ada", "gfa_empty", {"record_id": "att_2"})
    assert none["photo_path"] is None and none["photo_missing"] is True
