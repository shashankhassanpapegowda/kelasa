"""Proxy attendance: managers and admin-delegated staff mark punches for others."""
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
os.environ.setdefault("DB_NAME", "kelasa_proxy_attendance_test")
os.environ.setdefault("VAPID_PUBLIC_KEY", "test-public")
os.environ.setdefault("VAPID_PRIVATE_KEY", "test-private")
os.environ.setdefault("VAPID_SUBJECT", "mailto:proxy-test@example.com")
os.environ.setdefault("WEBHOOK_CRON_SECRET", "proxy-secret")
os.environ.setdefault("LOCAL_STORAGE_DIR", "/tmp/kelasa-proxy-uploads")
os.environ.setdefault("FACE_RECOGNITION_ENABLED", "false")

IST = ZoneInfo("Asia/Kolkata")


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def _today():
    return datetime.now(timezone.utc).astimezone(IST).date()


def _iso_day(days_ago=0):
    return (_today() - timedelta(days=days_ago)).isoformat()


def _past_hm(minutes_ago):
    now = datetime.now(timezone.utc).astimezone(IST)
    stamp = now - timedelta(minutes=minutes_ago)
    if stamp.date() != now.date():
        stamp = now.replace(hour=0, minute=max(0, now.minute - 1), second=0, microsecond=0)
    if stamp >= now:
        stamp = now - timedelta(minutes=1)
    return stamp.strftime("%H:%M")


@pytest.fixture
def api():
    from cryptography.fernet import Fernet
    os.environ["PAYROLL_DATA_KEY"] = Fernet.generate_key().decode()
    from mongomock_motor import AsyncMongoMockClient
    import server
    server.LOCAL_STORAGE_DIR = Path("/tmp/kelasa-proxy-uploads")
    server.LOCAL_STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    server.db = AsyncMongoMockClient()["kelasa_proxy_attendance_test"]
    now = datetime.now(timezone.utc)
    people = [
        ("emp", "employee", "Yard", "Emp One", [], False, False),
        ("emp2", "employee", "Yard", "Emp Two", [], False, False),
        ("noface", "employee", "Yard", "No Face", [], False, False),
        ("other", "employee", "Mill", "Other Emp", [], False, False),
        ("clerk", "employee", "Yard", "Yard Clerk", [], False, False),
        ("sub", "sub_admin", "Yard", "Sub Yard", ["Yard"], False, False),
        ("admin", "admin", None, "Admin", [], False, False),
    ]
    import asyncio

    async def seed():
        for user_id, role, site, name, managed, field, enrolled in people:
            await server.db.users.insert_one({
                "user_id": user_id, "email": f"{user_id}@proxy.example", "name": name, "role": role,
                "site": site, "timezone": "Asia/Kolkata", "managed_sites": managed, "managed_departments": [],
                "shift_start": "09:00", "shift_end": "18:00", "break_max_minutes": 60,
                "field_staff": field, "face_enrolled": enrolled, "face_descriptor": None,
                "pending_invite": False, "must_change_password": False,
                "can_mark_proxy_attendance": False, "proxy_attendance_all_branches": False,
                "created_at": "2020-01-01T00:00:00+00:00",
            })
            await server.db.user_sessions.insert_one({
                "user_id": user_id, "session_token": f"tok_{user_id}",
                "expires_at": (now + timedelta(days=2)).isoformat(), "created_at": now.isoformat(),
            })

    asyncio.run(seed())
    from payroll_api import configure_payroll
    configure_payroll(
        get_current_user=server.get_current_user, database=server.db, log_activity=server.log_activity,
        push_user=server.spawn_user_push, put_object=server.put_object, get_object=server.get_object,
    )
    from fastapi.testclient import TestClient
    original = server.push_to_subscriptions

    async def capture(subs, payload):
        return len(subs)

    server.push_to_subscriptions = capture
    with TestClient(server.app) as client:
        yield client
    server.push_to_subscriptions = original


def _audit_rows():
    import asyncio
    import server
    return asyncio.run(server.db.audit_log.find({}, {"_id": 0}).to_list(200))


def _attendance(user_id, day=None):
    import asyncio
    import server
    query = {"user_id": user_id}
    if day:
        query["date"] = day
    return asyncio.run(server.db.attendance.find(query, {"_id": 0}).to_list(20))


def _mark(api, token, **body):
    payload = {"reason": "forgot_phone", **body}
    return api.post("/api/proxy-attendance", headers=_headers(token), json=payload)


class TestProxyPermissions:
    def test_sub_admin_marks_in_scope_check_in_out_and_both(self, api):
        day = _iso_day()
        cin = _mark(api, "tok_sub", user_id="emp", date=day, action="check_in", check_in=_past_hm(90))
        assert cin.status_code == 200, cin.text
        rec = cin.json()["record"]
        assert rec["check_in"] and rec["check_out"] is None
        assert rec["proxy_marked"] is True
        assert rec["marked_by_name"] == "Sub Yard"
        assert rec["proxy_reason"] == "forgot_phone"
        assert rec["check_in_proxy"] is True
        assert rec.get("check_in_device_id") is None
        assert rec.get("check_in_lat") is None

        cout = _mark(api, "tok_sub", user_id="emp", date=day, action="check_out",
                     check_out=_past_hm(10), reason="no_smartphone")
        assert cout.status_code == 200, cout.text
        rec = cout.json()["record"]
        assert rec["check_out"]
        assert rec["net_work_minutes"] is not None
        assert rec["check_out_proxy"] is True

        both = _mark(api, "tok_sub", user_id="emp2", date=day, action="both",
                     check_in=_past_hm(80), check_out=_past_hm(5), reason="other", note="Gate log")
        assert both.status_code == 200, both.text
        rec = both.json()["record"]
        assert rec["check_in"] and rec["check_out"]
        assert rec["proxy_note"] == "Gate log"

    def test_employee_without_face_enrollment_can_be_marked(self, api):
        day = _iso_day()
        marked = _mark(api, "tok_sub", user_id="noface", date=day, action="both",
                       check_in=_past_hm(70), check_out=_past_hm(8), reason="no_smartphone")
        assert marked.status_code == 200, marked.text
        rec = marked.json()["record"]
        assert rec["user_id"] == "noface"
        assert rec["check_in"] and rec["check_out"]
        listed = api.get("/api/admin/attendance", headers=_headers("tok_admin"), params={"date": day})
        assert listed.status_code == 200
        row = next(r for r in listed.json()["records"] if r["user_id"] == "noface")
        assert row["proxy_marked"] is True
        assert row["marked_by_role"] == "sub_admin"

    def test_sub_admin_blocked_out_of_scope_and_self(self, api):
        day = _iso_day()
        out = _mark(api, "tok_sub", user_id="other", date=day, action="check_in", check_in=_past_hm(40))
        assert out.status_code == 403
        own = _mark(api, "tok_sub", user_id="sub", date=day, action="check_in", check_in=_past_hm(40))
        assert own.status_code == 403

    def test_admin_can_mark_any_employee(self, api):
        day = _iso_day()
        marked = _mark(api, "tok_admin", user_id="other", date=day, action="check_in", check_in=_past_hm(30))
        assert marked.status_code == 200, marked.text
        assert marked.json()["record"]["marked_by_role"] == "admin"

    def test_regular_employee_blocked(self, api):
        day = _iso_day()
        blocked = _mark(api, "tok_emp", user_id="emp2", date=day, action="check_in", check_in=_past_hm(20))
        assert blocked.status_code == 403
        listed = api.get("/api/proxy-attendance", headers=_headers("tok_emp"))
        assert listed.status_code == 403

    def test_future_date_rejected(self, api):
        future = (_today() + timedelta(days=1)).isoformat()
        bad = _mark(api, "tok_admin", user_id="emp", date=future, action="both", check_in="09:00", check_out="18:00")
        assert bad.status_code == 400
        listed = api.get("/api/proxy-attendance", headers=_headers("tok_admin"), params={"date": future})
        assert listed.status_code == 400


class TestExistingPunchesAndQueries:
    def test_missing_checkout_does_not_clobber_verified_check_in(self, api):
        import asyncio
        import server
        day = _iso_day()
        check_in = (datetime.now(timezone.utc) - timedelta(minutes=40)).isoformat()
        asyncio.run(server.db.attendance.insert_one({
            "record_id": "att_keep", "user_id": "emp", "date": day,
            "check_in": check_in, "check_out": None, "status": "on_duty",
            "check_in_face_verified": True, "check_in_face_match_score": 0.91,
            "check_in_photo_path": "gtg-attendance/checkin/emp/keep.jpg",
            "check_in_lat": 12.97, "check_in_lng": 77.59, "check_in_device_id": "phone-emp-1",
            "breaks": [], "total_break_minutes": 0,
        }))
        marked = _mark(api, "tok_sub", user_id="emp", date=day, action="check_out",
                       check_out=_past_hm(3), reason="forgot_phone")
        assert marked.status_code == 200, marked.text
        rec = marked.json()["record"]
        assert rec["check_in"] == check_in
        assert rec["check_in_face_verified"] is True
        # Sub-admins do not receive punch photo paths. The stored file stays.
        assert "check_in_photo_path" not in rec
        saved = asyncio.run(server.db.attendance.find_one({"record_id": "att_keep"}, {"_id": 0}))
        assert saved["check_in_photo_path"] == "gtg-attendance/checkin/emp/keep.jpg"
        assert rec["check_in_device_id"] == "phone-emp-1"
        assert rec["check_out"]
        assert rec.get("check_in_proxy") is not True
        assert rec["check_out_proxy"] is True

        listed = api.get("/api/admin/attendance", headers=_headers("tok_sub"), params={"date": day})
        row = next(r for r in listed.json()["records"] if r["record_id"] == "att_keep")
        assert row["marked_by_name"] == "Sub Yard"
        cal = api.get("/api/me/calendar", headers=_headers("tok_emp"), params={"month": day[:7]})
        assert cal.status_code == 200, cal.text
        sessions = next(d["sessions"] for d in cal.json()["days"] if d["date"] == day)
        assert sessions[0]["proxy_marked"] is True
        assert sessions[0]["check_out_proxy"] is True

    def test_audit_log_written_on_every_proxy_mark(self, api):
        day = _iso_day()
        first = _mark(api, "tok_sub", user_id="emp2", date=day, action="check_in", check_in=_past_hm(50))
        assert first.status_code == 200, first.text
        second = _mark(api, "tok_sub", user_id="emp2", date=day, action="check_out", check_out=_past_hm(4))
        assert second.status_code == 200, second.text
        rows = [r for r in _audit_rows() if r["action"] == "proxy_attendance_marked"]
        assert len(rows) >= 2
        assert rows[0]["target_user_id"] == "emp2"
        assert "check_in" in rows[0]["changes"]
        assert rows[0]["actor_id"] == "sub"

    def test_proxy_marks_do_not_raise_false_anomalies(self, api):
        day = _iso_day()
        for uid in ("emp", "emp2"):
            marked = _mark(api, "tok_sub", user_id=uid, date=day, action="both",
                           check_in=_past_hm(60), check_out=_past_hm(6), reason="no_smartphone")
            assert marked.status_code == 200, marked.text
        listed = api.get("/api/admin/anomalies", headers=_headers("tok_admin"), params={"from": day, "to": day})
        assert listed.status_code == 200, listed.text
        types = {row["type"] for row in listed.json()["items"]}
        assert "shared_device" not in types
        assert "out_of_branch" not in types
        assert "face_mismatch" not in types


class TestDelegatedStaff:
    def test_admin_grants_and_revokes_with_audit(self, api):
        grant = api.patch("/api/admin/employees/clerk/proxy-attendance", headers=_headers("tok_admin"), json={
            "can_mark_proxy_attendance": True, "proxy_attendance_all_branches": False,
        })
        assert grant.status_code == 200, grant.text
        me = api.get("/api/auth/me", headers=_headers("tok_clerk"))
        assert me.json()["can_mark_proxy_attendance"] is True
        rows = [r for r in _audit_rows() if r["action"] == "proxy_attendance_permission"]
        assert rows
        assert rows[-1]["changes"]["can_mark_proxy_attendance"]["after"] is True

        revoke = api.patch("/api/admin/employees/clerk/proxy-attendance", headers=_headers("tok_admin"), json={
            "can_mark_proxy_attendance": False,
        })
        assert revoke.status_code == 200, revoke.text
        me = api.get("/api/auth/me", headers=_headers("tok_clerk"))
        assert me.json()["can_mark_proxy_attendance"] is False
        blocked = _mark(api, "tok_clerk", user_id="emp", date=_iso_day(), action="check_in", check_in=_past_hm(15))
        assert blocked.status_code == 403

    def test_sub_admin_cannot_grant_permission(self, api):
        denied = api.patch("/api/admin/employees/clerk/proxy-attendance", headers=_headers("tok_sub"), json={
            "can_mark_proxy_attendance": True,
        })
        assert denied.status_code == 403
        denied_emp = api.patch("/api/admin/employees/clerk/proxy-attendance", headers=_headers("tok_emp"), json={
            "can_mark_proxy_attendance": True,
        })
        assert denied_emp.status_code == 403

    def test_delegated_employee_marks_same_branch_colleague(self, api):
        grant = api.patch("/api/admin/employees/clerk/proxy-attendance", headers=_headers("tok_admin"), json={
            "can_mark_proxy_attendance": True,
        })
        assert grant.status_code == 200, grant.text
        listed = api.get("/api/proxy-attendance", headers=_headers("tok_clerk"))
        assert listed.status_code == 200, listed.text
        ids = {row["user_id"] for row in listed.json()["staff"]}
        assert "emp" in ids
        assert "clerk" not in ids
        assert "other" not in ids
        day = _iso_day()
        marked = _mark(api, "tok_clerk", user_id="emp", date=day, action="both",
                       check_in=_past_hm(45), check_out=_past_hm(2), reason="forgot_phone")
        assert marked.status_code == 200, marked.text
        rec = marked.json()["record"]
        assert rec["marked_by_name"] == "Yard Clerk"
        assert rec["marked_by_role"] == "employee"
        rows = [r for r in _audit_rows() if r["action"] == "proxy_attendance_marked" and r["actor_id"] == "clerk"]
        assert rows
        listed_admin = api.get("/api/admin/attendance", headers=_headers("tok_clerk"))
        assert listed_admin.status_code == 403
        anomalies = api.get("/api/admin/anomalies", headers=_headers("tok_clerk"))
        assert anomalies.status_code == 403
        audit = api.get("/api/admin/audit-log", headers=_headers("tok_clerk"))
        assert audit.status_code == 403

    def test_delegated_employee_blocked_out_of_branch_and_self(self, api):
        api.patch("/api/admin/employees/clerk/proxy-attendance", headers=_headers("tok_admin"), json={
            "can_mark_proxy_attendance": True,
        })
        day = _iso_day()
        out = _mark(api, "tok_clerk", user_id="other", date=day, action="check_in", check_in=_past_hm(12))
        assert out.status_code == 403
        own = _mark(api, "tok_clerk", user_id="clerk", date=day, action="check_in", check_in=_past_hm(12))
        assert own.status_code == 403

    def test_all_branches_flag_lets_delegate_mark_other_branch(self, api):
        api.patch("/api/admin/employees/clerk/proxy-attendance", headers=_headers("tok_admin"), json={
            "can_mark_proxy_attendance": True, "proxy_attendance_all_branches": True,
        })
        marked = _mark(api, "tok_clerk", user_id="other", date=_iso_day(), action="check_in", check_in=_past_hm(11))
        assert marked.status_code == 200, marked.text
