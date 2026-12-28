"""App-level security audit fixes (28 Dec 2026)."""
import asyncio
import base64
import hashlib
import hmac
import io
import os
import sys
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from openpyxl import load_workbook
from starlette.websockets import WebSocketDisconnect

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
os.environ.setdefault("DB_NAME", "kelasa_security_audit_test")
os.environ.setdefault("VAPID_PUBLIC_KEY", "test-public")
os.environ.setdefault("VAPID_PRIVATE_KEY", "test-private")
os.environ.setdefault("VAPID_SUBJECT", "mailto:security-test@example.com")
os.environ.setdefault("WEBHOOK_CRON_SECRET", "security-test-secret")
os.environ.setdefault("LOCAL_STORAGE_DIR", "/tmp/kelasa-security-uploads")
os.environ.setdefault("FACE_RECOGNITION_ENABLED", "false")
os.environ.setdefault("CORS_ORIGINS", "https://kelasa.gtgroups.in,http://testserver")


BANK = "123456789012"
PENDING_BANK = "998877665544"


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def _seed(database):
    now = datetime.now(timezone.utc)
    people = [
        ("sec_admin", "admin", None, "Sec Admin", [], []),
        ("sec_sub", "sub_admin", "HQ", "Sec Sub", ["HQ"], ["Ops"]),
        ("sec_sub2", "sub_admin", "HQ", "Sec Sub Two", ["HQ"], ["Ops"]),
        ("sec_emp", "employee", "HQ", "Sec Emp", [], []),
    ]
    for user_id, role, site, name, sites, depts in people:
        await database.users.insert_one({
            "user_id": user_id,
            "email": f"{user_id}@security.example",
            "name": name,
            "role": role,
            "site": site,
            "department": "Ops" if role != "admin" else None,
            "managed_sites": sites,
            "managed_departments": depts,
            "timezone": "Asia/Kolkata",
            "password_hash": "hashed-secret",
            "must_change_password": False,
            "created_at": now.isoformat(),
        })
        await database.user_sessions.insert_one({
            "user_id": user_id,
            "session_token": f"tok_{user_id}",
            "expires_at": (now + timedelta(days=2)).isoformat(),
            "created_at": now.isoformat(),
        })
    await database.employee_profiles.insert_one({
        "user_id": "sec_emp",
        "bank": {"account_holder": "Sec Emp", "account_number": BANK, "ifsc": "SBIN0001234", "bank_name": "SBI"},
        "uan": "100200300401",
    })
    await database.bank_change_requests.insert_one({
        "request_id": "bank_sec_pending",
        "user_id": "sec_emp",
        "user_name": "Sec Emp",
        "account_holder": "Sec Emp",
        "account_number": PENDING_BANK,
        "ifsc": "HDFC0001234",
        "status": "pending",
        "created_at": now.isoformat(),
    })
    await database.regularizations.insert_one({
        "request_id": "reg_sec_emp",
        "user_id": "sec_emp",
        "date": "2026-12-01",
        "check_in": "09:00",
        "check_out": "18:00",
        "reason": "Missed punch",
        "status": "pending",
        "created_at": now.isoformat(),
    })
    await database.user_sessions.insert_one({
        "user_id": "sec_admin",
        "session_token": "legacy_plain_admin",
        "expires_at": (now + timedelta(days=2)).isoformat(),
        "created_at": now.isoformat(),
    })
    await database.user_sessions.insert_one({
        "user_id": "sec_emp",
        "session_token": _hash("hashed_live_emp"),
        "session_token_hash": _hash("hashed_live_emp"),
        "expires_at": (now + timedelta(days=2)).isoformat(),
        "created_at": now.isoformat(),
    })
    await database.password_reset_tokens.insert_one({
        "token": "legacy_reset_plain",
        "user_id": "sec_emp",
        "used": False,
        "created_at": now,
        "expires_at": now + timedelta(hours=1),
    })
    await database.users.update_one(
        {"user_id": "sec_emp"},
        {"$set": {"password_hash": __import__("server").hash_password("EmpPass@123")}},
    )


@pytest.fixture(scope="module")
def api():
    from mongomock_motor import AsyncMongoMockClient
    import server
    import calls
    import admin_tools
    server.LOCAL_STORAGE_DIR = Path("/tmp/kelasa-security-uploads")
    server.LOCAL_STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    server.db = AsyncMongoMockClient()["kelasa_security_audit_test"]
    admin_tools.configure_admin_tools(
        get_current_user=server.get_current_user, database=server.db, log_activity=server.log_activity,
    )
    asyncio.run(_seed(server.db))
    from fastapi.testclient import TestClient
    with TestClient(server.app) as client:
        yield client
    calls.reset_state()


def test_sub_admin_sees_masked_bank_and_cannot_export_payroll_csv(api):
    admin = api.get("/api/admin/employees/sec_emp/profile", headers=_headers("tok_sec_admin")).json()
    assert admin["bank"]["account_number"] == BANK
    assert admin["pending_bank"]["account_number"] == PENDING_BANK

    sub = api.get("/api/admin/employees/sec_emp/profile", headers=_headers("tok_sec_sub")).json()
    assert sub["bank"]["account_number"] == "••••9012"
    assert sub["pending_bank"]["account_number"] == "••••5544"
    assert BANK not in str(sub)
    assert PENDING_BANK not in str(sub)

    assert api.get("/api/admin/reports/payroll-details.csv", headers=_headers("tok_sec_admin")).status_code == 200
    denied = api.get("/api/admin/reports/payroll-details.csv", headers=_headers("tok_sec_sub"))
    assert denied.status_code == 403


def test_sub_admin_cannot_decide_attendance_corrections(api):
    direct = api.post(
        "/api/admin/regularizations/reg_sec_emp/decide",
        headers=_headers("tok_sec_sub"),
        json={"decision": "approved", "note": "ok"},
    )
    assert direct.status_code == 403
    unified = api.post(
        "/api/admin/approvals/correction/reg_sec_emp/decide",
        headers=_headers("tok_sec_sub"),
        json={"decision": "approved", "note": "ok"},
    )
    assert unified.status_code == 403
    still = api.get("/api/admin/regularizations?status=pending", headers=_headers("tok_sec_admin")).json()
    assert any(item["request_id"] == "reg_sec_emp" for item in still["items"])


def test_sub_admin_cannot_delete_another_sub_admin(api):
    denied = api.delete("/api/admin/employees/sec_sub2", headers=_headers("tok_sec_sub"))
    assert denied.status_code == 403
    still = api.get("/api/admin/employees/sec_sub2/profile", headers=_headers("tok_sec_admin"))
    assert still.status_code == 200


def test_ice_config_uses_ephemeral_turn_credentials(api, monkeypatch):
    monkeypatch.setenv("TURN_URLS", "turn:turn.example:3478")
    monkeypatch.setenv("TURN_AUTH_SECRET", "coturn-secret")
    monkeypatch.setenv("TURN_CREDENTIAL_TTL", "3600")
    monkeypatch.setenv("TURN_USERNAME", "static-user")
    monkeypatch.setenv("TURN_CREDENTIAL", "static-pass")
    before = int(time.time())
    body = api.get("/api/calls/ice-config", headers=_headers("tok_sec_emp")).json()
    turn = body["iceServers"][1]
    username = turn["username"]
    expiry, user_id = username.split(":", 1)
    assert user_id == "sec_emp"
    assert before + 3600 <= int(expiry) <= int(time.time()) + 3600
    expected = base64.b64encode(hmac.new(b"coturn-secret", username.encode(), hashlib.sha1).digest()).decode()
    assert turn["credential"] == expected
    assert turn["credential"] != "static-pass"

    monkeypatch.delenv("TURN_AUTH_SECRET", raising=False)
    fallback = api.get("/api/calls/ice-config", headers=_headers("tok_sec_emp")).json()["iceServers"][1]
    assert fallback["username"] == "static-user"
    assert fallback["credential"] == "static-pass"


def test_login_json_omits_session_token_and_query_auth_is_rejected(api):
    login = api.post("/api/auth/login", json={"email": "sec_emp@security.example", "password": "EmpPass@123"})
    assert login.status_code == 200, login.text
    assert "session_token" not in login.json()
    cookie = login.cookies.get("session_token")
    assert cookie
    me = api.get("/api/auth/me", cookies={"session_token": cookie})
    assert me.status_code == 200

    today = datetime.now(timezone.utc).date().isoformat()
    stolen = api.get(f"/api/admin/reports.csv?from={today}&to={today}&auth=tok_sec_admin")
    assert stolen.status_code == 401
    file_q = api.get("/api/files/gtg-attendance/avatars/sec_emp/missing.jpg?auth=tok_sec_admin")
    assert file_q.status_code == 401
    history = api.get(f"/api/admin/geofence-alerts/history.csv?from={today}&to={today}&auth=tok_sec_admin")
    assert history.status_code == 401


def test_session_and_reset_tokens_are_hashed_with_legacy_fallback(api):
    hashed_me = api.get("/api/auth/me", headers=_headers("hashed_live_emp"))
    assert hashed_me.status_code == 200
    assert hashed_me.json()["user_id"] == "sec_emp"

    legacy_me = api.get("/api/auth/me", headers=_headers("legacy_plain_admin"))
    assert legacy_me.status_code == 200
    assert legacy_me.json()["role"] == "admin"

    login = api.post("/api/auth/login", json={"email": "sec_emp@security.example", "password": "EmpPass@123"})
    raw = login.cookies.get("session_token")
    import server
    stored = asyncio.run(server.db.user_sessions.find_one({"user_id": "sec_emp", "session_token": _hash(raw)}))
    assert stored is not None
    assert stored["session_token"] != raw
    assert stored.get("session_token_hash") == _hash(raw)

    reset = api.post("/api/auth/reset-password", json={"token": "legacy_reset_plain", "new_password": "EmpPass@999"})
    assert reset.status_code == 200, reset.text
    again = api.post("/api/auth/login", json={"email": "sec_emp@security.example", "password": "EmpPass@999"})
    assert again.status_code == 200
    asyncio.run(server.db.users.update_one(
        {"user_id": "sec_emp"},
        {"$set": {"password_hash": server.hash_password("EmpPass@123")}},
    ))


def test_write_and_websocket_reject_disallowed_origin(api, monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "https://kelasa.gtgroups.in,http://testserver")
    bad = api.post(
        "/api/auth/login",
        json={"email": "sec_emp@security.example", "password": "EmpPass@123"},
        headers={"Origin": "https://evil.example"},
    )
    assert bad.status_code == 403

    ok = api.post(
        "/api/auth/login",
        json={"email": "sec_emp@security.example", "password": "EmpPass@123"},
        headers={"Origin": "https://kelasa.gtgroups.in"},
    )
    assert ok.status_code == 200

    no_origin = api.post(
        "/api/auth/login",
        json={"email": "sec_emp@security.example", "password": "EmpPass@123"},
    )
    assert no_origin.status_code == 200

    with api.websocket_connect(
        "/api/calls/ws",
        headers={"Cookie": "session_token=tok_sec_admin", "Origin": "https://evil.example"},
    ) as ws:
        err = ws.receive_json()
        assert err["code"] == "forbidden"
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
        assert closed.value.code == 1008

    with api.websocket_connect(
        "/api/calls/ws",
        headers={"Cookie": "session_token=tok_sec_admin", "Origin": "https://kelasa.gtgroups.in"},
    ) as ws:
        ready = ws.receive_json()
        assert ready["type"] == "ready"


def test_export_redacts_secrets_and_xlsx_neutralizes_formulas(api, tmp_path, monkeypatch):
    import export_job
    from pymongo import MongoClient

    mongo_url = os.environ.get("MONGO_URL", "mongodb://127.0.0.1:27017")
    db_name = f"kelasa_export_redact_{os.getpid()}"
    client = MongoClient(mongo_url)
    db = client[db_name]
    db.users.insert_one({"user_id": "u1", "password_hash": "secret-hash", "name": "=CMD()"})
    db.removed_users.insert_one({"user_id": "u2", "password_hash": "removed-hash"})
    db.user_sessions.insert_one({"user_id": "u1", "session_token": "plain-or-hash", "session_token_hash": "abc"})
    db.password_reset_tokens.insert_one({"user_id": "u1", "token": "reset-plain", "token_hash": "reset-hash"})
    try:
        job = {
            "job_id": "job1", "status": "running", "progress": 0, "size_bytes": 0,
            "error": None, "stage": "Starting", "file": str(tmp_path / "export.zip"),
        }
        export_job._run(job, mongo_url, db_name, "gtg-attendance/", lambda path: (b"", "image/jpeg"))
        assert job["status"] == "done", job
        with zipfile.ZipFile(job["file"]) as zf:
            users = zf.read("db/users.json").decode()
            sessions = zf.read("db/user_sessions.json").decode()
            resets = zf.read("db/password_reset_tokens.json").decode()
            removed = zf.read("db/removed_users.json").decode()
        assert "password_hash" not in users and "secret-hash" not in users
        assert "password_hash" not in removed and "removed-hash" not in removed
        assert "session_token" not in sessions and "plain-or-hash" not in sessions
        assert "token" not in resets and "reset-plain" not in resets
    finally:
        client.drop_database(db_name)
        client.close()

    import server
    asyncio.run(server.db.users.update_one({"user_id": "sec_emp"}, {"$set": {"name": "=1+1"}}))
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    xlsx = api.get(
        f"/api/admin/reports/payroll-summary?month={month}&format=xlsx",
        headers=_headers("tok_sec_admin"),
    )
    assert xlsx.status_code == 200, xlsx.text
    wb = load_workbook(io.BytesIO(xlsx.content))
    names = [row[0] for row in wb.active.iter_rows(min_row=2, values_only=True)]
    assert "'=1+1" in names
    assert "=1+1" not in names
