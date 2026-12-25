"""Check-in requires a 512-d InsightFace embedding when recognition is on.

A missing descriptor and a legacy 128-d vector are both refused for sub_admin
and employee. An admin may check in without enrolling. A clean 512-d match
still skips the JPEG. Checkout and ending a break stay open for a shift that
is already running. Recognition off, or a model that failed to load, keeps
the selfie-only check-in.
"""
import asyncio
import copy
import os
from datetime import datetime, timedelta, timezone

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
import server
from conftest import TINY_JPEG_B64
from work_timing import DayTiming


def axis(index=0):
    vector = [0.0] * punch_photos.EMBEDDING_DIM
    vector[index] = 1.0
    return vector


class Script:
    def __init__(self, embedding):
        self.embedding = embedding
        self.calls = 0

    def inspect(self, data):
        self.calls += 1
        assert data
        return {"face_count": 1, "low_light": False, "embedding": self.embedding, "det_score": 0.99}


@pytest.fixture
def eyes(monkeypatch):
    monkeypatch.setenv("FACE_RECOGNITION_ENABLED", "true")
    script = Script(axis(0))
    face_engine.set_verifier(script)
    yield script
    face_engine.clear_verifier()


def _person(**extra):
    doc = {
        "user_id": "emp",
        "name": "Ada",
        "email": "ada@example.com",
        "role": "employee",
        "timezone": "Asia/Kolkata",
        "face_enrolled": False,
        "face_descriptor": None,
    }
    doc.update(extra)
    return doc


def _files(root):
    return [p for p in root.rglob("*") if p.is_file()]


class TestCheckinRequiresEnrollment:
    def _wire(self, monkeypatch, tmp_path):
        monkeypatch.setattr(server, "LOCAL_STORAGE_DIR", tmp_path)

        async def geo(*args, **kwargs):
            return "HQ"

        async def timing(user, day):
            return DayTiming(source="default", working=True)

        async def quiet(*args, **kwargs):
            return None

        monkeypatch.setattr(server, "enforce_geofence", geo)
        monkeypatch.setattr(server, "timing_for_user", timing)
        monkeypatch.setattr(server, "resolve_alerts", quiet)
        db = _DB()
        monkeypatch.setattr(server, "db", db)
        return db

    def _check_in(self, user):
        return asyncio.run(server.check_in(server.CheckRequest(
            lat=12.97, lng=77.59, accuracy=8, image_b64=TINY_JPEG_B64,
        ), user))

    @pytest.mark.parametrize("role", ["employee", "sub_admin"])
    @pytest.mark.parametrize("descriptor,enrolled", [
        (None, False),
        (None, True),
        ([0.25] * 128, True),
        ([0.25] * 128, False),
        ([], True),
        ([0.0] * 512, True),
        ([float("nan")] * 512, True),
        (["nope"] * 512, True),
    ])
    def test_checkin_rejected_without_a_512_embedding(self, tmp_path, monkeypatch, eyes, role, descriptor, enrolled):
        db = self._wire(monkeypatch, tmp_path)
        user = _person(role=role, face_descriptor=descriptor, face_enrolled=enrolled)
        with pytest.raises(HTTPException) as exc:
            self._check_in(user)
        assert exc.value.status_code == 400
        assert exc.value.detail == server.CHECKIN_ENROLLMENT_REQUIRED
        assert "enroll your face" in exc.value.detail.lower()
        assert eyes.calls == 0
        assert db.attendance.docs == []
        assert _files(tmp_path) == []

    @pytest.mark.parametrize("descriptor,enrolled", [
        (None, False),
        (None, True),
        ([0.25] * 128, True),
        ([0.25] * 128, False),
    ])
    def test_admin_can_check_in_without_a_512_embedding(self, tmp_path, monkeypatch, eyes, descriptor, enrolled):
        db = self._wire(monkeypatch, tmp_path)
        user = _person(
            role="admin", user_id="boss", face_descriptor=descriptor, face_enrolled=enrolled,
        )
        result = self._check_in(user)
        assert result["ok"] is True
        assert eyes.calls == 0
        rec = db.attendance.docs[0]
        assert rec["user_id"] == "boss"
        assert rec["check_in_photo_path"].endswith(".jpg")
        assert "check_in_face_verified" not in rec
        assert (tmp_path / rec["check_in_photo_path"]).is_file()

    def test_enrolled_admin_still_gets_a_face_check(self, tmp_path, monkeypatch, eyes):
        db = self._wire(monkeypatch, tmp_path)
        user = _person(role="admin", user_id="boss", face_enrolled=True, face_descriptor=axis(0))
        result = self._check_in(user)
        assert result["ok"] is True
        assert eyes.calls == 1
        rec = db.attendance.docs[0]
        assert rec["check_in_photo_path"] is None
        assert rec["check_in_face_verified"] is True
        assert rec["check_in_face_match_score"] == 100.0
        assert _files(tmp_path) == []

    def test_checkin_with_512_embedding_skips_the_jpeg_on_a_clean_match(self, tmp_path, monkeypatch, eyes):
        db = self._wire(monkeypatch, tmp_path)
        user = _person(face_enrolled=True, face_descriptor=axis(0))
        result = self._check_in(user)
        assert result["ok"] is True
        assert eyes.calls == 1
        rec = db.attendance.docs[0]
        assert rec["check_in_photo_path"] is None
        assert rec["check_in_face_verified"] is True
        assert rec["check_in_face_match_score"] == 100.0
        assert rec["check_in_face_review_status"] == "verified"
        assert _files(tmp_path) == []

    def test_checkout_still_closes_an_open_shift_when_unenrolled(self, tmp_path, monkeypatch, eyes):
        db = self._wire(monkeypatch, tmp_path)
        opened = (datetime.now(timezone.utc) - timedelta(minutes=40)).isoformat()
        db.attendance.docs = [{
            "record_id": "att_open",
            "user_id": "emp",
            "date": opened[:10],
            "check_in": opened,
            "check_out": None,
            "on_break": False,
            "breaks": [],
            "total_break_minutes": 0,
        }]
        user = _person(face_enrolled=True, face_descriptor=[0.2] * 128)
        result = asyncio.run(server.check_out(server.CheckRequest(
            lat=12.97, lng=77.59, accuracy=8, image_b64=TINY_JPEG_B64,
        ), user))
        assert result["ok"] is True
        assert eyes.calls == 0
        rec = db.attendance.docs[0]
        assert rec["check_out"] is not None
        assert rec["check_out_photo_path"].endswith(".jpg")
        assert (tmp_path / rec["check_out_photo_path"]).is_file()

    def test_break_end_still_succeeds_when_unenrolled(self, tmp_path, monkeypatch, eyes):
        db = self._wire(monkeypatch, tmp_path)
        started = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
        opened = (datetime.now(timezone.utc) - timedelta(minutes=40)).isoformat()
        db.attendance.docs = [{
            "record_id": "att_open",
            "user_id": "emp",
            "date": opened[:10],
            "check_in": opened,
            "check_out": None,
            "on_break": True,
            "total_break_minutes": 0,
            "breaks": [{"break_id": "brk_1", "start": started, "end": None}],
        }]
        user = _person(face_descriptor=None, face_enrolled=False)
        result = asyncio.run(server.break_end(server.BreakRequest(
            lat=12.97, lng=77.59, accuracy=8, image_b64=TINY_JPEG_B64,
        ), user))
        assert result["ok"] is True
        assert eyes.calls == 0
        brk = db.attendance.docs[0]["breaks"][-1]
        assert brk["end"] is not None
        assert brk["end_photo_path"].endswith(".jpg")

    def test_recognition_off_still_allows_checkin_without_enrollment(self, tmp_path, monkeypatch):
        monkeypatch.setenv("FACE_RECOGNITION_ENABLED", "false")
        face_engine.clear_verifier()
        db = self._wire(monkeypatch, tmp_path)
        result = self._check_in(_person(face_descriptor=[0.1] * 128, face_enrolled=True))
        assert result["ok"] is True
        rec = db.attendance.docs[0]
        assert rec["check_in_photo_path"].endswith(".jpg")
        assert "check_in_face_verified" not in rec
        assert (tmp_path / rec["check_in_photo_path"]).is_file()

    def test_model_failed_to_load_still_allows_checkin(self, tmp_path, monkeypatch):
        monkeypatch.setenv("FACE_RECOGNITION_ENABLED", "true")
        face_engine.clear_verifier()
        monkeypatch.setattr(face_engine, "insightface_verifier", lambda: None)
        db = self._wire(monkeypatch, tmp_path)
        result = self._check_in(_person(face_enrolled=True, face_descriptor=axis(0)))
        assert result["ok"] is True
        rec = db.attendance.docs[0]
        assert rec["check_in_photo_path"].endswith(".jpg")
        assert "check_in_face_verified" not in rec
        assert (tmp_path / rec["check_in_photo_path"]).is_file()


def _match(doc, query):
    if not query:
        return True
    for key, expected in query.items():
        value = doc.get(key)
        if isinstance(expected, dict) and "$ne" in expected:
            if value == expected["$ne"]:
                return False
            continue
        if value != expected:
            return False
    return True


class _Result:
    def __init__(self, modified):
        self.modified_count = modified


class _Col:
    def __init__(self):
        self.docs = []

    async def find_one(self, query=None, projection=None, sort=None):
        for doc in self.docs:
            if _match(doc, query or {}):
                return copy.deepcopy(doc)
        return None

    def find(self, query=None, projection=None):
        rows = [copy.deepcopy(doc) for doc in self.docs if _match(doc, query or {})]

        class _Cursor:
            def __init__(self, items):
                self.items = items

            def sort(self, *args, **kwargs):
                return self

            async def to_list(self, n):
                return self.items[:n]

        return _Cursor(rows)

    async def insert_one(self, doc):
        self.docs.append(copy.deepcopy(doc))

    async def update_one(self, query, update):
        for doc in self.docs:
            if _match(doc, query or {}):
                doc.update(update.get("$set") or {})
                for key, value in (update.get("$push") or {}).items():
                    doc.setdefault(key, []).append(copy.deepcopy(value))
                return _Result(1)
        return _Result(0)


class _DB:
    def __init__(self):
        self._cols = {}

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return self._cols.setdefault(name, _Col())
