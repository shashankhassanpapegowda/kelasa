"""InsightFace enrolment and punch checks, with a stand-in verifier.

The real buffalo_sc model is not loaded. FACE_RECOGNITION_ENABLED stays off
for the rest of the suite via conftest; these tests turn it on and install
a scripted inspector.
"""
import asyncio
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


def axis(index):
    vector = [0.0] * punch_photos.EMBEDDING_DIM
    vector[index] = 1.0
    return vector


def blend(similarity):
    """A unit vector whose cosine with axis(0) is `similarity`."""
    rest = (1 - similarity * similarity) ** 0.5
    vector = [0.0] * punch_photos.EMBEDDING_DIM
    vector[0] = similarity
    vector[1] = rest
    return vector


class Script:
    def __init__(self, view):
        self.view = view
        self.calls = 0

    def inspect(self, data):
        self.calls += 1
        assert data
        return self.view


@pytest.fixture
def eyes(monkeypatch):
    monkeypatch.setenv("FACE_RECOGNITION_ENABLED", "true")
    holder = {}

    class Gate:
        def inspect(self, data):
            return holder["script"].inspect(data)

    face_engine.set_verifier(Gate())

    def use(view):
        holder["script"] = Script(view)
        return holder["script"]

    yield use
    face_engine.clear_verifier()


def view(embedding=None, faces=1, low_light=False, det_score=0.95, **extra):
    body = {"face_count": faces, "low_light": low_light, "embedding": embedding, "det_score": det_score}
    body.update(extra)
    return body


class TestDecision:
    def test_clean_borderline_mismatch_and_quality(self):
        enrolled = axis(0)
        clean = punch_photos.decide_observation(view(enrolled), enrolled)
        assert clean["verified"] is True and clean["store_photo"] is False
        assert clean["match_score"] == 100.0
        assert clean["review_status"] == "verified"

        borderline = punch_photos.decide_observation(view(blend(0.40)), enrolled)
        assert borderline["store_photo"] is True
        assert "borderline match" in borderline["reason"]
        assert borderline["review_status"] == "pending"
        assert borderline["match_score"] == 40.0

        mismatch = punch_photos.decide_observation(view(blend(0.20)), enrolled)
        assert "face mismatch" in mismatch["reason"]
        # A strong match of the stored template is accepted in dim light.
        # A weak one is still kept for review.
        dim_match = punch_photos.decide_observation(view(enrolled, low_light=True), enrolled)
        assert dim_match["verified"] is True and dim_match["store_photo"] is False
        dim_weak = punch_photos.decide_observation(view(blend(0.40), low_light=True), enrolled)
        assert "low light" in dim_weak["reason"] and dim_weak["store_photo"] is True
        assert punch_photos.decide_observation(view(faces=0, embedding=None), enrolled)["reason"] == "no face"
        assert "multiple faces" in punch_photos.decide_observation(view(faces=2, embedding=None), enrolled)["reason"]
        unclear = punch_photos.decide_observation(view(enrolled, det_score=0.2), enrolled)
        assert "unclear face" in unclear["reason"] and unclear["store_photo"] is True

    def test_stored_template_stays_compatible_and_a_second_look_cannot_accept_a_mismatch(self):
        enrolled = axis(0)
        # The same 512-d vector already in Mongo still scores a perfect match.
        assert punch_photos.cosine_similarity(enrolled, list(enrolled)) == pytest.approx(1.0)
        assert punch_photos.insightface_embedding([0.1] * 128) is None
        lifted = punch_photos.decide_observation(view(blend(0.40), alternates=[axis(0)]), enrolled)
        assert lifted["verified"] is True and lifted["store_photo"] is False
        blocked = punch_photos.decide_observation(view(blend(0.20), alternates=[axis(0)]), enrolled)
        assert blocked["verified"] is False and "face mismatch" in blocked["reason"]
        angled = punch_photos.decide_observation(view(blend(0.40), yaw=55), enrolled)
        assert "angled face" in angled["reason"] and angled["store_photo"] is True
        assert punch_photos.decide_observation(view(axis(0), yaw=12), enrolled)["verified"] is True


class TestEnrolment:
    def test_success_stores_embedding_and_photo_not_the_response(self, tmp_path, monkeypatch, eyes):
        monkeypatch.setattr(server, "LOCAL_STORAGE_DIR", tmp_path)
        db = _DB()
        db.users.docs = [{"user_id": "emp", "name": "Ada", "face_enrolled": False, "face_photo_path": None}]
        monkeypatch.setattr(server, "db", db)
        eyes(view(axis(0)))
        result = asyncio.run(server.enroll_my_face(server.FaceEnrollIn(image_b64=TINY_JPEG_B64), db.users.docs[0]))
        assert result["face_enrolled"] is True
        assert "face_descriptor" not in result
        assert result["face_photo_path"].startswith("gtg-attendance/enrollment/emp/")
        saved = db.users.docs[0]
        assert saved["face_enrolled"] is True
        assert len(saved["face_descriptor"]) == 512
        assert (tmp_path / result["face_photo_path"]).is_file()

    @pytest.mark.parametrize("seen,detail", [
        (view(faces=0, embedding=None), "No face"),
        (view(faces=2, embedding=None), "More than one face"),
        (view(axis(0), low_light=True), "too dark"),
        (view(axis(0), det_score=0.1), "not clear enough"),
    ])
    def test_rejects_a_bad_enrolment_photo(self, monkeypatch, eyes, seen, detail):
        db = _DB()
        db.users.docs = [{"user_id": "emp", "name": "Ada"}]
        monkeypatch.setattr(server, "db", db)
        eyes(seen)
        with pytest.raises(HTTPException) as exc:
            asyncio.run(server.enroll_my_face(server.FaceEnrollIn(image_b64=TINY_JPEG_B64), db.users.docs[0]))
        assert exc.value.status_code == 400
        assert detail.lower() in exc.value.detail.lower()
        assert db.users.docs[0].get("face_enrolled") is not True

    def test_unavailable_engine_does_not_crash(self, monkeypatch):
        monkeypatch.setenv("FACE_RECOGNITION_ENABLED", "false")
        face_engine.clear_verifier()
        with pytest.raises(HTTPException) as exc:
            asyncio.run(server.enroll_my_face(
                server.FaceEnrollIn(image_b64=TINY_JPEG_B64),
                {"user_id": "emp", "name": "Ada"},
            ))
        assert exc.value.status_code == 503


class TestPunches:
    def _user(self, enrolled=True):
        return {
            "user_id": "emp",
            "name": "Ada",
            "role": "employee",
            "face_enrolled": enrolled,
            "face_descriptor": axis(0) if enrolled else None,
            "timezone": "Asia/Kolkata",
        }

    def test_each_flagged_case_keeps_a_file(self, tmp_path, monkeypatch, eyes):
        monkeypatch.setattr(server, "LOCAL_STORAGE_DIR", tmp_path)
        user = self._user()
        cases = [
            ("checkin", view(blend(0.40)), "borderline match"),
            ("checkout", view(blend(0.10)), "face mismatch"),
            ("break_start", view(blend(0.40), low_light=True), "low light"),
            ("break_end", view(faces=0, embedding=None), "no face"),
        ]
        for kind, seen, reason in cases:
            eyes(seen)
            path, meta = asyncio.run(server.prepare_punch_photo(user, TINY_JPEG_B64, kind))
            prefix = punch_photos.KIND_PREFIX[kind]
            assert path and path.endswith(".jpg")
            assert (tmp_path / path).is_file()
            assert meta[f"{prefix}_face_verified"] is False
            assert meta[f"{prefix}_face_review_status"] == "pending"
            assert reason in meta[f"{prefix}_face_review_reason"]

    def test_unenrolled_and_disabled_keep_the_selfie(self, tmp_path, monkeypatch, eyes):
        monkeypatch.setattr(server, "LOCAL_STORAGE_DIR", tmp_path)
        eyes(view(axis(0)))
        path, meta = asyncio.run(server.prepare_punch_photo(self._user(False), TINY_JPEG_B64, "checkin"))
        assert path.endswith(".jpg") and meta == {}
        monkeypatch.setenv("FACE_RECOGNITION_ENABLED", "false")
        face_engine.clear_verifier()
        path2, meta2 = asyncio.run(server.prepare_punch_photo(self._user(True), TINY_JPEG_B64, "checkout"))
        assert path2.endswith(".jpg") and meta2 == {}

    def test_checkin_records_a_clean_match_without_a_file(self, tmp_path, monkeypatch, eyes):
        monkeypatch.setattr(server, "LOCAL_STORAGE_DIR", tmp_path)
        eyes(view(axis(0)))
        db = _DB()
        monkeypatch.setattr(server, "db", db)

        async def geo(*args, **kwargs):
            return "HQ"

        async def timing(user, day):
            return DayTiming(source="default", working=True)

        monkeypatch.setattr(server, "enforce_geofence", geo)
        monkeypatch.setattr(server, "timing_for_user", timing)
        user = self._user()
        result = asyncio.run(server.check_in(server.CheckRequest(
            lat=12.97, lng=77.59, accuracy=8, image_b64=TINY_JPEG_B64,
        ), user))
        assert result["ok"] is True
        rec = db.attendance.docs[0]
        assert rec["check_in_photo_path"] is None
        assert rec["check_in_face_verified"] is True
        assert rec["check_in_face_review_status"] == "verified"
        assert rec["check_in_face_match_score"] == 100.0
        assert _files(tmp_path) == []


class TestReset:
    def test_admin_reset_clears_the_embedding_and_the_photo(self, tmp_path, monkeypatch):
        monkeypatch.setattr(server, "LOCAL_STORAGE_DIR", tmp_path)
        path = server.upload_face_image("emp", TINY_JPEG_B64, "enrollment")
        db = _DB()
        db.users.docs = [{
            "user_id": "emp", "name": "Ada", "role": "employee",
            "face_enrolled": True, "face_descriptor": axis(0), "face_photo_path": path,
        }]
        monkeypatch.setattr(server, "db", db)
        admin = {"user_id": "admin", "name": "Admin", "role": "admin"}
        result = asyncio.run(server.admin_reset_face("emp", admin))
        assert result == {"ok": True}
        saved = db.users.docs[0]
        assert saved["face_enrolled"] is False
        assert saved["face_descriptor"] is None
        assert saved["face_photo_path"] is None
        assert not (tmp_path / path).exists()


def _files(root):
    return [p for p in root.rglob("*") if p.is_file()]


def _match(doc, query):
    if not query:
        return True
    for key, expected in query.items():
        if isinstance(expected, dict):
            value = doc.get(key)
            if "$ne" in expected and value == expected["$ne"]:
                return False
            continue
        if doc.get(key) != expected:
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
                return dict(doc)
        return None

    def find(self, query=None, projection=None):
        rows = [dict(doc) for doc in self.docs if _match(doc, query or {})]

        class _Cursor:
            def __init__(self, items):
                self.items = items

            def sort(self, *args, **kwargs):
                return self

            async def to_list(self, n):
                return self.items[:n]

        return _Cursor(rows)

    async def insert_one(self, doc):
        self.docs.append(dict(doc))

    async def update_one(self, query, update):
        for doc in self.docs:
            if _match(doc, query or {}):
                doc.update(update.get("$set") or {})
                return _Result(1)
        return _Result(0)

    async def delete_one(self, query=None):
        return _Result(0)


class _DB:
    def __init__(self):
        self._cols = {}

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return self._cols.setdefault(name, _Col())
