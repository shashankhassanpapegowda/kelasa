"""Legacy 128-d enrolment is not InsightFace enrolment.

A stored face_enrolled flag is not enough. Profile and auth responses report
face_enrolled only for a valid 512-d vector, so people who enrolled on the old
system are asked to take a new photo. While recognition is on, that legacy
vector cannot check in. A real 512-d embedding is checked on every punch, and
a clean match does not keep the JPEG.
"""
import asyncio
import copy
import os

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


def axis(index, scale=1.0):
    vector = [0.0] * punch_photos.EMBEDDING_DIM
    vector[index] = scale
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
        "password_hash": "hashed-secret",
        "phone": "9990001111",
        "face_enrolled": True,
        "face_descriptor": [0.25] * 128,
        "face_photo_path": "gtg-attendance/enrollment/emp/old.jpg",
        "timezone": "Asia/Kolkata",
    }
    doc.update(extra)
    return doc


class TestLegacyIsNotEnrolled:
    def test_profile_and_auth_hide_a_128_vector(self, monkeypatch):
        stored = _person()
        db = _DB()
        db.users.docs = [stored]
        monkeypatch.setattr(server, "db", db)

        profile = asyncio.run(server.my_profile(stored))
        assert profile["face_enrolled"] is False
        assert profile["face_needs_reenroll"] is True
        assert "face_descriptor" not in profile
        assert "password_hash" not in profile
        assert profile["name"] == "Ada"
        assert profile["face_photo_path"].endswith("old.jpg")

        me = asyncio.run(server.get_me(stored))
        assert me["face_enrolled"] is False
        assert me["face_needs_reenroll"] is True
        assert "face_descriptor" not in me
        assert "password_hash" not in me

        # Reading the profile does not rewrite the stored enrolment.
        assert db.users.updates == []
        assert db.users.docs[0]["face_enrolled"] is True
        assert len(db.users.docs[0]["face_descriptor"]) == 128
        assert db.users.docs[0]["password_hash"] == "hashed-secret"

    @pytest.mark.parametrize("descriptor", [
        None,
        [],
        [0.1] * 128,
        ["nope"] * 512,
        [0.0] * 512,
        [float("nan")] * 512,
    ])
    def test_missing_or_invalid_vectors_are_not_enrolled(self, descriptor):
        me = asyncio.run(server.get_me(_person(face_descriptor=descriptor, face_photo_path=None, face_enrolled=False)))
        assert me["face_enrolled"] is False
        assert "face_descriptor" not in me

    def test_a_512_vector_is_enrolled_on_profile_and_auth(self, monkeypatch):
        stored = _person(face_descriptor=axis(0), face_photo_path="gtg-attendance/enrollment/emp/new.jpg")
        db = _DB()
        db.users.docs = [stored]
        monkeypatch.setattr(server, "db", db)
        profile = asyncio.run(server.my_profile(stored))
        me = asyncio.run(server.get_me(stored))
        assert profile["face_enrolled"] is True and profile["face_needs_reenroll"] is False
        assert me["face_enrolled"] is True and me["face_needs_reenroll"] is False
        assert "face_descriptor" not in profile and "face_descriptor" not in me


class TestFreshEnrollment:
    def test_an_enrolled_user_can_replace_their_face(self, tmp_path, monkeypatch, eyes):
        monkeypatch.setattr(server, "LOCAL_STORAGE_DIR", tmp_path)
        old = server.upload_face_image("emp", TINY_JPEG_B64, "enrollment")
        eyes.embedding = axis(3, scale=4.0)
        db = _DB()
        db.users.docs = [_person(face_descriptor=axis(1), face_photo_path=old)]
        monkeypatch.setattr(server, "db", db)

        result = asyncio.run(server.enroll_my_face(server.FaceEnrollIn(image_b64=TINY_JPEG_B64), db.users.docs[0]))
        assert result["face_enrolled"] is True
        assert "face_descriptor" not in result
        saved = db.users.docs[0]
        assert saved["face_enrolled"] is True
        assert len(saved["face_descriptor"]) == 512
        assert saved["face_descriptor"][3] == pytest.approx(1.0)
        assert abs(sum(x * x for x in saved["face_descriptor"]) - 1) < 1e-6
        assert saved["password_hash"] == "hashed-secret"
        assert saved["phone"] == "9990001111"
        assert saved["face_photo_path"] != old
        assert (tmp_path / saved["face_photo_path"]).is_file()
        assert not (tmp_path / old).exists()
        written = db.users.updates[-1][1]["$set"]
        assert set(written) == {"face_enrolled", "face_descriptor", "face_photo_path"}


class TestPunchesUseInsightFace:
    def _wire(self, monkeypatch, tmp_path):
        monkeypatch.setattr(server, "LOCAL_STORAGE_DIR", tmp_path)
        db = _DB()
        monkeypatch.setattr(server, "db", db)

        async def geo(*args, **kwargs):
            return "HQ"

        async def timing(user, day):
            return DayTiming(source="default", working=True)

        async def quiet(*args, **kwargs):
            return None

        monkeypatch.setattr(server, "enforce_geofence", geo)
        monkeypatch.setattr(server, "timing_for_user", timing)
        monkeypatch.setattr(server, "resolve_alerts", quiet)
        return db

    def test_legacy_checkin_is_rejected_before_insightface(self, tmp_path, monkeypatch, eyes):
        db = self._wire(monkeypatch, tmp_path)
        user = _person()
        with pytest.raises(HTTPException) as exc:
            asyncio.run(server.check_in(server.CheckRequest(
                lat=12.97, lng=77.59, accuracy=8, image_b64=TINY_JPEG_B64,
            ), user))
        assert exc.value.status_code == 400
        assert exc.value.detail == server.CHECKIN_ENROLLMENT_REQUIRED
        assert eyes.calls == 0
        assert db.attendance.docs == []

    def test_clean_512_match_on_every_punch_skips_the_jpeg(self, tmp_path, monkeypatch, eyes):
        db = self._wire(monkeypatch, tmp_path)
        user = _person(face_descriptor=axis(0))
        body = dict(lat=12.97, lng=77.59, accuracy=8, image_b64=TINY_JPEG_B64)
        assert asyncio.run(server.check_in(server.CheckRequest(**body), user))["ok"] is True
        assert asyncio.run(server.break_start(server.BreakRequest(**body), user))["ok"] is True
        assert asyncio.run(server.break_end(server.BreakRequest(**body), user))["ok"] is True
        done = asyncio.run(server.check_out(server.CheckRequest(**body), user))
        assert done["ok"] is True
        assert eyes.calls == 4

        rec = db.attendance.docs[0]
        assert rec["check_in_photo_path"] is None
        assert rec["check_in_face_verified"] is True
        assert rec["check_in_face_match_score"] == 100.0
        assert rec["check_in_face_review_status"] == "verified"
        assert rec["check_out_photo_path"] is None
        assert rec["check_out_face_verified"] is True
        assert rec["check_out_face_match_score"] == 100.0
        assert rec["check_out_face_review_status"] == "verified"
        brk = rec["breaks"][-1]
        assert brk["start_photo_path"] is None and brk["end_photo_path"] is None
        assert brk["start_face_verified"] is True and brk["end_face_verified"] is True
        assert brk["start_face_match_score"] == 100.0 and brk["end_face_match_score"] == 100.0
        assert brk["start_face_review_status"] == "verified"
        assert brk["end_face_review_status"] == "verified"
        assert [p for p in tmp_path.rglob("*") if p.is_file()] == []

    def test_a_512_vector_is_checked_even_when_the_flag_is_false(self, tmp_path, monkeypatch, eyes):
        self._wire(monkeypatch, tmp_path)
        user = _person(face_enrolled=False, face_descriptor=axis(0), face_photo_path=None)
        path, meta = asyncio.run(server.prepare_punch_photo(user, TINY_JPEG_B64, "checkout"))
        assert eyes.calls == 1
        assert path is None
        assert meta["check_out_face_verified"] is True
        assert meta["check_out_face_match_score"] == 100.0
        assert meta["check_out_face_review_status"] == "verified"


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


class _Cursor:
    def __init__(self, docs):
        self.docs = docs

    async def to_list(self, limit):
        return [copy.deepcopy(d) for d in self.docs[:limit]]


class _Col:
    def __init__(self):
        self.docs = []
        self.updates = []

    async def find_one(self, query=None, projection=None, sort=None):
        for doc in self.docs:
            if _match(doc, query or {}):
                return copy.deepcopy(doc)
        return None

    def find(self, query=None, projection=None):
        return _Cursor([d for d in self.docs if _match(d, query or {})])

    async def insert_one(self, doc):
        self.docs.append(copy.deepcopy(doc))

    async def update_one(self, query, update):
        self.updates.append((query, update))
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
