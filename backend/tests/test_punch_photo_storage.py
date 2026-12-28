"""Flagged-only punch photos.

A clean face check records match, liveness and verified, and writes no JPEG.
A flagged check still writes the JPEG. The calendar-month purge still deletes
stored photos and leaves enrolment photos alone. The calendar returns the
verification fields for a photo-less punch.
"""
import asyncio
import os
from datetime import datetime, timezone

os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")
os.environ.setdefault("DB_NAME", "test_database")
os.environ.setdefault("WEBHOOK_CRON_SECRET", "test-secret")
os.environ.setdefault("VAPID_PUBLIC_KEY", "test-public")
os.environ.setdefault("VAPID_PRIVATE_KEY", "test-private")
os.environ.setdefault("VAPID_SUBJECT", "mailto:test@example.com")

import pytest
from fastapi import HTTPException

import face_engine
import punch_photos
import selfie_retention
import server
from conftest import TINY_JPEG_B64

CLEAN = {"match_score": 0.22, "confidence": 0.93, "liveness_passed": True}
FLAGGED = {"match_score": 0.5, "liveness_passed": True, "low_light": False}


def _num_files(root):
    return [p for p in root.rglob("*") if p.is_file()]


class TestAssess:
    def test_clean_is_metadata_only(self):
        decision = punch_photos.assess_face(CLEAN)
        assert decision["verified"] is True
        assert decision["store_photo"] is False
        assert decision["liveness"] == "passed"
        assert decision["review"] is False
        fields = punch_photos.verification_fields("check_in", decision)
        assert fields["check_in_face_verified"] is True
        assert fields["check_in_face_match_score"] == 0.22
        assert fields["check_in_face_confidence"] == pytest.approx(0.93)
        assert fields["check_in_liveness"] == "passed"
        assert fields["check_in_face_review"] is False

    def test_flagged_cases_keep_a_photo(self):
        cases = [
            ({"match_score": 0.50, "liveness_passed": True}, "borderline match"),
            ({"match_score": 0.20, "liveness_passed": False}, "liveness failed"),
            ({"match_score": 0.20, "liveness_passed": True, "low_light": True}, "low light"),
            ({"match_score": 0.20, "liveness": "passed", "needs_review": True}, "needs review"),
            ({"match_score": 0.20, "liveness_passed": True, "flagged": True, "reason": "close to another employee"}, "close to another employee"),
            ({"liveness_passed": True}, "no match score"),
            ({"match_score": 0.90, "liveness_passed": True}, "face mismatch"),
            ({"confidence": 0.70, "liveness_passed": True}, "borderline match"),
        ]
        for face, needle in cases:
            decision = punch_photos.assess_face(face)
            assert decision["store_photo"] is True, face
            assert decision["verified"] is False
            assert needle in (decision["reason"] or "")

    def test_no_face_check_still_stores_and_records_nothing(self):
        decision = punch_photos.assess_face(None)
        assert decision["store_photo"] is True
        assert decision["recorded"] is False
        assert punch_photos.verification_fields("check_in", decision) == {}

    def test_confidence_percent_and_liveness_object(self):
        decision = punch_photos.assess_face({
            "confidence": 93,
            "liveness": {"challenge": "blink", "passed": True},
        })
        assert decision["verified"] is True
        assert decision["confidence"] == pytest.approx(0.93)
        dim = punch_photos.assess_face({
            "match_score": 0.2,
            "liveness": {"passed": True, "low_light": True},
        })
        assert dim["store_photo"] is True
        assert "low light" in dim["reason"]


def _axis(index):
    vector = [0.0] * punch_photos.EMBEDDING_DIM
    vector[index] = 1.0
    return vector


class _Script:
    def __init__(self, view):
        self.view = view

    def inspect(self, data):
        return self.view


class TestDisk:
    def test_clean_match_writes_no_file_and_keeps_enrolment(self, tmp_path, monkeypatch):
        monkeypatch.setattr(server, "LOCAL_STORAGE_DIR", tmp_path)
        monkeypatch.setenv("FACE_RECOGNITION_ENABLED", "true")
        enrolled = _axis(0)
        face_engine.set_verifier(_Script({
            "face_count": 1, "low_light": False, "embedding": enrolled, "det_score": 0.99,
        }))
        try:
            enrolment = "gtg-attendance/enrollment/emp/face.jpg"
            server.put_object(enrolment, b"enrolment-bytes", "image/jpeg")
            user = {"user_id": "emp", "face_enrolled": True, "face_descriptor": enrolled}
            path, meta = asyncio.run(server.prepare_punch_photo(user, TINY_JPEG_B64, "checkin"))
            assert path is None
            assert meta["check_in_face_verified"] is True
            assert meta["check_in_face_review_status"] == "verified"
            assert meta["check_in_face_match_score"] == 100.0
            stored = _num_files(tmp_path)
            assert [p.relative_to(tmp_path).as_posix() for p in stored] == [enrolment]
            assert stored[0].read_bytes() == b"enrolment-bytes"
        finally:
            face_engine.clear_verifier()

    def test_flagged_punch_writes_the_jpeg(self, tmp_path, monkeypatch):
        monkeypatch.setattr(server, "LOCAL_STORAGE_DIR", tmp_path)
        monkeypatch.setenv("FACE_RECOGNITION_ENABLED", "true")
        face_engine.set_verifier(_Script({
            "face_count": 1, "low_light": False, "embedding": _axis(3), "det_score": 0.9,
        }))
        try:
            user = {"user_id": "emp", "face_enrolled": True, "face_descriptor": _axis(0)}
            path, meta = asyncio.run(server.prepare_punch_photo(user, TINY_JPEG_B64, "checkout"))
            assert path.startswith("gtg-attendance/checkout/emp/")
            assert path.endswith(".jpg")
            assert meta["check_out_face_verified"] is False
            assert meta["check_out_face_review_status"] == "pending"
            assert "face mismatch" in meta["check_out_face_review_reason"]
            written = tmp_path.joinpath(*path.split("/"))
            assert written.is_file() and written.stat().st_size > 100
            with pytest.raises(HTTPException) as exc:
                asyncio.run(server.prepare_punch_photo(user, "", "break_end"))
            assert exc.value.status_code == 400
        finally:
            face_engine.clear_verifier()

    def test_unenrolled_still_writes_a_file(self, tmp_path, monkeypatch):
        monkeypatch.setattr(server, "LOCAL_STORAGE_DIR", tmp_path)
        path, meta = asyncio.run(server.prepare_punch_photo(
            {"user_id": "emp", "face_enrolled": False}, TINY_JPEG_B64, "checkin",
        ))
        assert path.endswith(".jpg")
        assert meta == {}
        assert (tmp_path / path).is_file()


def _match(doc, query):
    if not query:
        return True
    for key, expected in query.items():
        if key == "$or":
            if not any(_match(doc, clause) for clause in expected):
                return False
            continue
        value = doc.get(key)
        if isinstance(expected, dict):
            if "$elemMatch" in expected:
                items = value if isinstance(value, list) else []
                if not any(_match(item, expected["$elemMatch"]) for item in items if isinstance(item, dict)):
                    return False
                continue
            if "$ne" in expected and value == expected["$ne"]:
                return False
            if "$lt" in expected and not (isinstance(value, str) and value < expected["$lt"]):
                return False
            if any(str(k).startswith("$") for k in expected):
                continue
        elif value != expected:
            return False
    return True


class _Cursor:
    def __init__(self, docs):
        self.docs = docs

    def sort(self, *args, **kwargs):
        return self

    def skip(self, n):
        self.docs = self.docs[n:]
        return self

    def limit(self, n):
        self.docs = self.docs[:n]
        return self

    async def to_list(self, limit):
        return [dict(d) for d in self.docs[:limit]]


class _Collection:
    def __init__(self, docs=None):
        self.docs = list(docs or [])

    async def find_one(self, query=None, projection=None):
        for doc in self.docs:
            if _match(doc, query or {}):
                return dict(doc)
        return None

    def find(self, query=None, projection=None):
        return _Cursor([d for d in self.docs if _match(d, query or {})])

    async def update_one(self, query, update):
        for doc in self.docs:
            if _match(doc, query):
                doc.update(update.get("$set") or {})
                return


class _DB:
    def __init__(self):
        self._cols = {}

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return self._cols.setdefault(name, _Collection())


class TestPurgeAndCalendar:
    def test_purge_clears_stored_flagged_photos_and_leaves_verified_and_enrolment(self, monkeypatch):
        old = datetime(2026, 8, 1, 4, 0, tzinfo=timezone.utc).isoformat()
        enrolment = "gtg-attendance/enrollment/emp/face.jpg"
        db = _DB()
        db.attendance.docs = [
            {
                "record_id": "flagged-old",
                "user_id": "emp",
                "check_in": old,
                "check_out": old,
                "check_in_photo_path": "gtg-attendance/checkin/emp/flag.jpg",
                "check_out_photo_path": None,
                "check_in_face_verified": False,
                "check_in_face_review": True,
                "check_in_face_review_reason": "borderline match",
                "breaks": [],
            },
            {
                "record_id": "clean",
                "user_id": "emp",
                "check_in": old,
                "check_out": old,
                "check_in_photo_path": None,
                "check_out_photo_path": None,
                "check_in_face_verified": True,
                "check_in_face_match_score": 0.22,
                "check_in_liveness": "passed",
                "breaks": [{
                    "break_id": "b",
                    "start": old,
                    "end": old,
                    "start_photo_path": None,
                    "start_face_verified": True,
                    "end_photo_path": "gtg-attendance/break_end/emp/old.jpg",
                }],
            },
        ]
        db.users.docs = [{"user_id": "emp", "face_photo_path": enrolment, "avatar_path": "gtg-attendance/avatars/emp/a.jpg"}]
        scrubbed = []
        monkeypatch.setattr(server, "db", db)
        monkeypatch.setattr(server, "scrub_object", lambda path: scrubbed.append(path))
        monkeypatch.setattr(selfie_retention, "_utcnow", lambda: datetime(2026, 12, 15, 12, tzinfo=timezone.utc))
        monkeypatch.setenv("SELFIE_RETENTION_MONTHS", "1")

        cleared = asyncio.run(server.run_selfie_purge())
        by_id = {d["record_id"]: d for d in db.attendance.docs}
        # Face-flagged punch photos wait for the 45-day job. The calendar
        # purge still removes the other stored selfie and never the enrolment.
        assert cleared == 1
        assert set(scrubbed) == {"gtg-attendance/break_end/emp/old.jpg"}
        assert enrolment not in scrubbed
        flagged = by_id["flagged-old"]
        assert flagged["check_in_photo_path"] == "gtg-attendance/checkin/emp/flag.jpg"
        assert flagged["check_in_face_review_reason"] == "borderline match"
        assert "photos_purged_at" not in flagged
        clean = by_id["clean"]
        assert clean["check_in_photo_path"] is None
        assert clean["check_in_face_verified"] is True
        assert clean["check_in_liveness"] == "passed"
        assert clean["breaks"][0]["start_photo_path"] is None
        assert clean["breaks"][0]["start_face_verified"] is True
        assert clean["breaks"][0]["end_photo_path"] is None
        assert clean["breaks"][0].get("end_photo_purged") is True
        assert db.users.docs[0]["face_photo_path"] == enrolment

    def test_calendar_returns_verified_punches_without_a_photo(self, monkeypatch):
        for key in (
            "check_in_face_verified", "check_out_face_verified",
            "check_in_liveness", "check_out_liveness",
            "check_in_face_confidence", "check_in_photo_path", "photos_purged_at",
        ):
            assert key in server.SESSION_KEYS
        db = _DB()
        db.attendance.docs = [{
            "record_id": "att_clean",
            "user_id": "emp_photo",
            "date": "2026-11-10",
            "check_in": "2026-11-10T03:30:00+00:00",
            "check_out": "2026-11-10T12:30:00+00:00",
            "status": "off_duty",
            "net_work_minutes": 480,
            "duration_minutes": 540,
            "total_break_minutes": 20,
            "late_by_minutes": 0,
            "auto_closed": False,
            "check_in_photo_path": None,
            "check_out_photo_path": "gtg-attendance/checkout/emp/flag.jpg",
            "check_in_face_verified": True,
            "check_in_face_confidence": 0.93,
            "check_in_face_match_score": 0.22,
            "check_in_liveness": "passed",
            "check_in_face_review": False,
            "check_out_face_verified": False,
            "check_out_face_review": True,
            "check_out_liveness": "failed",
            "breaks": [{
                "break_id": "b1",
                "start": "2026-11-10T06:00:00+00:00",
                "end": "2026-11-10T06:20:00+00:00",
                "start_photo_path": None,
                "start_face_verified": True,
                "start_liveness": "passed",
                "start_face_confidence": 0.91,
                "end_photo_path": None,
                "end_face_verified": True,
                "end_liveness": "passed",
            }],
        }]
        user = {
            "user_id": "emp_photo",
            "shift_start": "09:00",
            "shift_end": "18:00",
            "timezone": "Asia/Kolkata",
            "weekly_off": [6],
            "created_at": "2026-01-01T00:00:00+00:00",
            "site": None,
            "role": "employee",
        }

        async def noop():
            return 0

        async def summary(person, month):
            return {"month": month}

        monkeypatch.setattr(server, "db", db)
        monkeypatch.setattr(server, "auto_close_stale_sessions", noop)
        monkeypatch.setattr(server, "month_summary_for", summary)
        cal = asyncio.run(server.build_calendar(user, "2026-11"))
        day = next(item for item in cal["days"] if item["date"] == "2026-11-10")
        assert len(cal["days"]) == 30
        session = day["sessions"][0]
        assert session["check_in_photo_path"] is None
        assert session["check_in_face_verified"] is True
        assert session["check_in_liveness"] == "passed"
        assert session["check_in_face_confidence"] == 0.93
        assert session["check_out_photo_path"].endswith("flag.jpg")
        assert session["check_out_face_review"] is True
        assert session["breaks"][0]["start_face_verified"] is True
        assert session["breaks"][0]["start_photo_path"] is None
        assert session["breaks"][0]["end_face_verified"] is True
        assert day["status"] in ("present", "late", "half_day")
