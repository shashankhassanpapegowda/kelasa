"""Only an admin can approve corrections, and the day then counts in the month summary."""
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
os.environ.setdefault("DB_NAME", "kelasa_reg_summary_test")
os.environ.setdefault("VAPID_PUBLIC_KEY", "test-public")
os.environ.setdefault("VAPID_PRIVATE_KEY", "test-private")
os.environ.setdefault("VAPID_SUBJECT", "mailto:reg-test@example.com")
os.environ.setdefault("WEBHOOK_CRON_SECRET", "reg-secret")
os.environ.setdefault("LOCAL_STORAGE_DIR", "/tmp/kelasa-reg-uploads")

IST = ZoneInfo("Asia/Kolkata")


def _recent_weekday():
    day = datetime.now(IST).date() - timedelta(days=2)
    while day.weekday() == 6:
        day -= timedelta(days=1)
    return day


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def api():
    from cryptography.fernet import Fernet
    os.environ["PAYROLL_DATA_KEY"] = Fernet.generate_key().decode()
    from mongomock_motor import AsyncMongoMockClient
    import server
    server.LOCAL_STORAGE_DIR = Path("/tmp/kelasa-reg-uploads")
    server.LOCAL_STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    server.db = AsyncMongoMockClient()["kelasa_reg_summary_test"]
    now = datetime.now(timezone.utc).isoformat()
    day = _recent_weekday()
    people = [
        ("emp", "employee", "GTWAV", "Emp One", []),
        ("sub", "sub_admin", "GTWAV", "Sub Wave", ["GTWAV"]),
        ("other", "sub_admin", "GTWAL", "Sub Wall", ["GTWAL"]),
        ("admin", "admin", None, "Admin", []),
    ]
    import asyncio
    async def seed():
        for user_id, role, site, name, managed in people:
            await server.db.users.insert_one({
                "user_id": user_id, "email": f"{user_id}@reg.example", "name": name, "role": role,
                "site": site, "timezone": "Asia/Kolkata", "managed_sites": managed, "managed_departments": [],
                "shift_start": "09:00", "shift_end": "18:00", "break_max_minutes": 60,
                "pending_invite": False, "created_at": "2020-01-01T00:00:00+00:00", "must_change_password": False,
            })
            await server.db.user_sessions.insert_one({
                "user_id": user_id, "session_token": f"tok_{user_id}",
                "expires_at": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(), "created_at": now,
            })
        await server.db.sites.insert_one({"unit_id": "site_gtwav", "name": "GTWAV", "created_at": now})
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
        client.day = day
        yield client
    server.push_to_subscriptions = original


def test_subadmin_approval_updates_attendance_and_month_summary(api):
    day = api.day.isoformat()
    month = day[:7]
    before = api.get("/api/me/month-summary", params={"month": month}, headers=_headers("tok_emp"))
    assert before.status_code == 200, before.text
    prior = before.json()

    filed = api.post("/api/regularizations", headers=_headers("tok_emp"), json={
        "date": day, "check_in": "09:00", "check_out": "18:00", "reason": "Forgot to punch at the gate",
    })
    assert filed.status_code == 200, filed.text
    rid = filed.json()["request"]["request_id"]

    assert api.post(f"/api/admin/regularizations/{rid}/decide", headers=_headers("tok_emp"), json={"decision": "approved"}).status_code == 403
    outsider = api.post(f"/api/admin/regularizations/{rid}/decide", headers=_headers("tok_other"), json={"decision": "approved"})
    assert outsider.status_code == 403, outsider.text

    own = api.post("/api/regularizations", headers=_headers("tok_sub"), json={
        "date": day, "check_in": "09:00", "check_out": "18:00", "reason": "My own missed punch",
    })
    assert own.status_code == 200, own.text
    own_id = own.json()["request"]["request_id"]
    assert api.post(f"/api/admin/regularizations/{own_id}/decide", headers=_headers("tok_sub"), json={"decision": "approved"}).status_code == 403

    denied = api.post(f"/api/admin/regularizations/{rid}/decide", headers=_headers("tok_sub"), json={"decision": "approved", "note": "Seen on the gate log"})
    assert denied.status_code == 403, denied.text
    approved = api.post(f"/api/admin/regularizations/{rid}/decide", headers=_headers("tok_admin"), json={"decision": "approved", "note": "Seen on the gate log"})
    assert approved.status_code == 200, approved.text
    assert api.post(f"/api/admin/regularizations/{rid}/decide", headers=_headers("tok_admin"), json={"decision": "approved"}).status_code == 400

    import asyncio
    import server
    rec = asyncio.run(server.db.attendance.find_one({"user_id": "emp", "date": day}))
    reg = asyncio.run(server.db.regularizations.find_one({"request_id": rid}))
    assert rec["regularized"] is True
    assert rec["regularized_by"] == "admin"
    assert rec["regularized_at"]
    assert reg["decided_by"] == "admin" and reg["decided_at"] and reg["status"] == "approved"

    after = api.get("/api/me/month-summary", params={"month": month}, headers=_headers("tok_emp")).json()
    assert after["present"] == prior["present"] + 1
    assert after["lop"] == pytest.approx(prior["lop"] - 1)
    assert after["ndp"] == pytest.approx(prior["ndp"] + 1)
    assert after["punch_errors"] == prior["punch_errors"]
