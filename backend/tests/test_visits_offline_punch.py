"""Visit logs, branch scoping, and offline punch idempotency."""
import os
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests
from pymongo import MongoClient

from conftest import TINY_JPEG_B64

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "http://127.0.0.1:8000").rstrip("/")
API = f"{BASE_URL}/api"
DB = MongoClient(os.environ.get("MONGO_URL", "mongodb://127.0.0.1:27017"))[os.environ.get("DB_NAME", "kelasa_test")]
IST = ZoneInfo("Asia/Kolkata")
GEO = {"lat": 12.9716, "lng": 77.5946, "accuracy": 12}


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _uuid() -> str:
    return str(uuid.uuid4())


def _user(role, name, site=None, managed_sites=None, field_staff=False):
    uid = f"user_TEST_{uuid.uuid4().hex[:10]}"
    token = f"TEST_sess_{uuid.uuid4().hex}"
    now = datetime.now(timezone.utc).isoformat()
    DB.users.insert_one({
        "user_id": uid,
        "email": f"TEST_{uid}@example.com",
        "name": name,
        "role": role,
        "site": site,
        "managed_sites": managed_sites or [],
        "managed_departments": [],
        "field_staff": field_staff,
        "timezone": "Asia/Kolkata",
        "shift_start": "09:00",
        "shift_end": "18:00",
        "break_max_minutes": 60,
        "face_enrolled": False,
        "created_at": now,
        "must_change_password": False,
    })
    DB.user_sessions.insert_one({
        "user_id": uid,
        "session_token": token,
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
        "created_at": now,
    })
    return {"uid": uid, "h": {"Authorization": f"Bearer {token}"}, "token": token}


def _cleanup(uid):
    DB.attendance.delete_many({"user_id": uid})
    DB.locations.delete_many({"user_id": uid})
    DB.visit_logs.delete_many({"user_id": uid})
    DB.punch_receipts.delete_many({"user_id": uid})
    DB.activity_log.delete_many({"actor_id": uid})
    DB.user_sessions.delete_many({"user_id": uid})
    DB.users.delete_one({"user_id": uid})


def _punch(headers, kind, **extra):
    body = {**GEO, "image_b64": TINY_JPEG_B64, **extra}
    return requests.post(f"{API}/attendance/{kind}", json=body, headers=headers)


class TestVisits:
    def test_requires_checkin_place_and_purpose(self):
        emp = _user("employee", "TEST Visit Staff", site="TEST_Alpha_9983")
        try:
            r = requests.post(f"{API}/visits", json={**GEO, "place_name": "School", "purpose": "school_visit"}, headers=emp["h"])
            assert r.status_code == 400 and "check in" in r.json()["detail"].lower()
            assert _punch(emp["h"], "checkin").status_code == 200
            r = requests.post(f"{API}/visits", json={**GEO, "place_name": "  ", "purpose": "school_visit"}, headers=emp["h"])
            assert r.status_code == 400
            r = requests.post(f"{API}/visits", json={**GEO, "place_name": "Town school", "purpose": "other"}, headers=emp["h"])
            assert r.status_code == 400 and "purpose" in r.json()["detail"].lower()
            r = requests.post(f"{API}/visits", json={**GEO, "place_name": "Town school", "purpose": "nope"}, headers=emp["h"])
            assert r.status_code == 422
        finally:
            _cleanup(emp["uid"])

    def test_logs_visit_with_photo_and_lists_own_day(self):
        emp = _user("employee", "TEST Field Runner", site="TEST_Alpha_9983", field_staff=True)
        admin = None
        try:
            assert _punch(emp["h"], "checkin").status_code == 200
            r = requests.post(f"{API}/visits", json={
                **GEO, "place_name": "Govt High School", "purpose": "school_visit",
                "note": "Collected attendance sheets", "image_b64": TINY_JPEG_B64,
            }, headers=emp["h"])
            assert r.status_code == 200, r.text
            visit = r.json()["visit"]
            assert visit["place_name"] == "Govt High School"
            assert visit["purpose"] == "school_visit"
            assert visit["purpose_label"] == "School/College Visit"
            assert visit["note"] == "Collected attendance sheets"
            assert "photo_path" not in visit
            assert visit["lat"] == GEO["lat"] and visit["visited_at"]
            listed = requests.get(f"{API}/visits/me", headers=emp["h"])
            assert listed.status_code == 200
            assert [v["visit_id"] for v in listed.json()["visits"]] == [visit["visit_id"]]
            month = visit["date"][:7]
            cal = requests.get(f"{API}/me/calendar", params={"month": month}, headers=emp["h"]).json()
            day = next(d for d in cal["days"] if d["date"] == visit["date"])
            assert day["visits"][0]["visit_id"] == visit["visit_id"]
            admin = _user("admin", "TEST Photo Admin")
            listed_admin = requests.get(f"{API}/admin/visits", params={"date": visit["date"]}, headers=admin["h"])
            assert listed_admin.status_code == 200, listed_admin.text
            stored = next(row for row in listed_admin.json()["visits"] if row["visit_id"] == visit["visit_id"])
            assert stored["photo_path"].startswith("gtg-attendance/visit/")
            photo = requests.get(f"{API}/files/{stored['photo_path']}", headers=emp["h"])
            assert photo.status_code == 403
            opened = requests.get(f"{API}/files/{stored['photo_path']}", headers=admin["h"])
            assert opened.status_code == 200 and opened.headers["content-type"].startswith("image/")
            stranger = _user("employee", "TEST Stranger", site="TEST_Beta_9983")
            try:
                denied = requests.get(f"{API}/files/{stored['photo_path']}", headers=stranger["h"])
                assert denied.status_code == 403
            finally:
                _cleanup(stranger["uid"])
        finally:
            _cleanup(emp["uid"])
            if admin:
                _cleanup(admin["uid"])

    def test_branch_scope_for_admin_and_sub_admin(self):
        tag = uuid.uuid4().hex[:6]
        site_a, site_b = f"TEST_Alpha_{tag}", f"TEST_Beta_{tag}"
        alpha = _user("employee", "TEST Alpha Staff", site=site_a, field_staff=True)
        beta = _user("employee", "TEST Beta Staff", site=site_b, field_staff=True)
        sub = _user("sub_admin", "TEST Sub Alpha", site=site_a, managed_sites=[site_a])
        admin = _user("admin", "TEST Admin All")
        try:
            assert _punch(alpha["h"], "checkin").status_code == 200
            assert _punch(beta["h"], "checkin").status_code == 200
            va = requests.post(f"{API}/visits", json={**GEO, "place_name": "Alpha College", "purpose": "client_meeting"}, headers=alpha["h"])
            vb = requests.post(f"{API}/visits", json={**GEO, "place_name": "Beta Bank", "purpose": "bank_errand", "purpose_text": "DD"}, headers=beta["h"])
            assert va.status_code == 200 and vb.status_code == 200, (va.text, vb.text)
            day = va.json()["visit"]["date"]
            admin_list = requests.get(f"{API}/admin/visits", params={"date": day}, headers=admin["h"])
            assert admin_list.status_code == 200
            admin_ids = {v["visit_id"] for v in admin_list.json()["visits"]}
            assert va.json()["visit"]["visit_id"] in admin_ids
            assert vb.json()["visit"]["visit_id"] in admin_ids
            sub_list = requests.get(f"{API}/admin/visits", params={"date": day}, headers=sub["h"])
            assert sub_list.status_code == 200
            sub_ids = {v["visit_id"] for v in sub_list.json()["visits"]}
            assert va.json()["visit"]["visit_id"] in sub_ids
            assert vb.json()["visit"]["visit_id"] not in sub_ids
            route = requests.get(f"{API}/admin/employees/{alpha['uid']}/route", params={"date": day}, headers=sub["h"])
            assert route.status_code == 200
            assert route.json()["visits"][0]["place_name"] == "Alpha College"
            denied = requests.get(f"{API}/admin/employees/{beta['uid']}/route", params={"date": day}, headers=sub["h"])
            assert denied.status_code == 403
            denied_list = requests.get(f"{API}/admin/visits", params={"date": day, "user_id": beta["uid"]}, headers=sub["h"])
            assert denied_list.status_code == 403
            own = requests.get(f"{API}/visits/me", params={"date": day}, headers=alpha["h"]).json()["visits"]
            assert len(own) == 1 and own[0]["place_name"] == "Alpha College"
            assert requests.get(f"{API}/admin/visits", headers=alpha["h"]).status_code == 403
        finally:
            for person in (alpha, beta, sub, admin):
                _cleanup(person["uid"])


class TestOfflinePunch:
    def test_online_checkin_unchanged(self):
        emp = _user("employee", "TEST Online")
        try:
            r = _punch(emp["h"], "checkin")
            assert r.status_code == 200, r.text
            body = r.json()
            assert body["ok"] is True and body["record_id"].startswith("att_")
            assert "offline_synced" not in body
            rec = DB.attendance.find_one({"record_id": body["record_id"]})
            assert "offline_synced" not in rec
            assert "client_timestamp" not in rec
            assert "check_in_client_punch_id" not in rec
            assert rec["check_out"] is None
        finally:
            _cleanup(emp["uid"])

    def test_idempotent_offline_session_and_bounds(self):
        emp = _user("employee", "TEST Offline")
        try:
            now_ist = datetime.now(IST).replace(microsecond=0)
            captured = now_ist.replace(hour=11, minute=0, second=0)
            if captured > now_ist - timedelta(minutes=45):
                captured -= timedelta(days=1)
            cin_id, brk_id, end_id, out_id = _uuid(), _uuid(), _uuid(), _uuid()
            cin = _punch(emp["h"], "checkin", client_punch_id=cin_id, client_timestamp=_iso(captured), offline_sync=True)
            assert cin.status_code == 200, cin.text
            assert cin.json()["offline_synced"] is True
            again = _punch(emp["h"], "checkin", client_punch_id=cin_id, client_timestamp=_iso(captured), offline_sync=True)
            assert again.status_code == 200 and again.json()["replayed"] is True
            assert again.json()["record_id"] == cin.json()["record_id"]
            assert DB.attendance.count_documents({"user_id": emp["uid"]}) == 1
            rec = DB.attendance.find_one({"record_id": cin.json()["record_id"]})
            assert rec["offline_synced"] is True
            assert rec["check_in_client_punch_id"] == cin_id
            assert rec["date"] == captured.date().isoformat()
            assert datetime.fromisoformat(rec["check_in"]) == captured.astimezone(timezone.utc)
            assert rec["synced_at"] > rec["client_timestamp"]
            assert DB.activity_log.count_documents({"actor_id": emp["uid"], "action": "offline_punch_synced"}) == 1

            reused = _punch(emp["h"], "checkout", client_punch_id=cin_id, client_timestamp=_iso(captured + timedelta(minutes=20)), offline_sync=True)
            assert reused.status_code == 409

            start = _punch(emp["h"], "break/start", client_punch_id=brk_id, client_timestamp=_iso(captured + timedelta(minutes=10)), offline_sync=True)
            assert start.status_code == 200, start.text
            assert start.json()["offline_synced"] is True
            start_again = _punch(emp["h"], "break/start", client_punch_id=brk_id, client_timestamp=_iso(captured + timedelta(minutes=10)), offline_sync=True)
            assert start_again.status_code == 200 and start_again.json()["replayed"] is True
            assert start_again.json()["break_id"] == start.json()["break_id"]

            end = _punch(emp["h"], "break/end", client_punch_id=end_id, client_timestamp=_iso(captured + timedelta(minutes=20)), offline_sync=True)
            assert end.status_code == 200, end.text
            end_again = _punch(emp["h"], "break/end", client_punch_id=end_id, client_timestamp=_iso(captured + timedelta(minutes=20)), offline_sync=True)
            assert end_again.status_code == 200 and end_again.json()["replayed"] is True
            assert DB.attendance.find_one({"record_id": rec["record_id"]})["breaks"][0]["end_offline_synced"] is True

            out = _punch(emp["h"], "checkout", client_punch_id=out_id, client_timestamp=_iso(captured + timedelta(minutes=30)), offline_sync=True)
            assert out.status_code == 200, out.text
            out_again = _punch(emp["h"], "checkout", client_punch_id=out_id, client_timestamp=_iso(captured + timedelta(minutes=30)), offline_sync=True)
            assert out_again.status_code == 200 and out_again.json()["replayed"] is True
            closed = DB.attendance.find_one({"record_id": rec["record_id"]})
            assert closed["check_out_offline_synced"] is True
            assert closed["check_out_client_punch_id"] == out_id
            assert closed["net_work_minutes"] == 20  # 30 min span minus 10 min break
            assert DB.attendance.count_documents({"user_id": emp["uid"]}) == 1

            other = _user("employee", "TEST Other Punch")
            try:
                stolen = _punch(other["h"], "checkin", client_punch_id=cin_id, client_timestamp=_iso(captured), offline_sync=True)
                assert stolen.status_code == 409
            finally:
                _cleanup(other["uid"])
        finally:
            _cleanup(emp["uid"])

    def test_timestamp_edges_and_optional_id_without_offline_flag(self):
        emp = _user("employee", "TEST Edges")
        try:
            now = datetime.now(timezone.utc)
            bad_id = _punch(emp["h"], "checkin", client_punch_id="not-a-uuid", client_timestamp=_iso(now), offline_sync=True)
            assert bad_id.status_code == 400
            missing_ts = _punch(emp["h"], "checkin", client_punch_id=_uuid(), offline_sync=True)
            assert missing_ts.status_code == 400
            junk_ts = _punch(emp["h"], "checkin", client_punch_id=_uuid(), client_timestamp="yesterday", offline_sync=True)
            assert junk_ts.status_code == 400
            future = _punch(emp["h"], "checkin", client_punch_id=_uuid(), client_timestamp=_iso(now + timedelta(minutes=10)), offline_sync=True)
            assert future.status_code == 400 and "future" in future.json()["detail"].lower()
            old = _punch(emp["h"], "checkin", client_punch_id=_uuid(), client_timestamp=_iso(now - timedelta(days=8)), offline_sync=True)
            assert old.status_code == 400 and "old" in old.json()["detail"].lower()
            assert DB.attendance.count_documents({"user_id": emp["uid"]}) == 0

            skew_id = _uuid()
            skew = _punch(emp["h"], "checkin", client_punch_id=skew_id, client_timestamp=_iso(now + timedelta(seconds=30)), offline_sync=True)
            assert skew.status_code == 200, skew.text
            _punch(emp["h"], "checkout")

            plain_id = _uuid()
            plain = _punch(emp["h"], "checkin", client_punch_id=plain_id)
            assert plain.status_code == 200, plain.text
            assert "offline_synced" not in plain.json()
            stored = DB.attendance.find_one({"record_id": plain.json()["record_id"]})
            assert stored.get("check_in_client_punch_id") == plain_id
            assert "offline_synced" not in stored
            retry = _punch(emp["h"], "checkin", client_punch_id=plain_id, client_timestamp=_iso(now - timedelta(minutes=5)), offline_sync=True)
            assert retry.status_code == 200 and retry.json()["replayed"] is True
            assert retry.json()["record_id"] == plain.json()["record_id"]
            assert "offline_synced" not in DB.attendance.find_one({"record_id": plain.json()["record_id"]})
            before = _punch(emp["h"], "checkout", client_punch_id=_uuid(), client_timestamp=_iso(now - timedelta(days=1)), offline_sync=True)
            assert before.status_code == 400 and "before" in before.json()["detail"].lower()
        finally:
            _cleanup(emp["uid"])
