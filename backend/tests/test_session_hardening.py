"""Session expiry, cookie flags, forgot-password limits, and CSV formula safety."""
import csv
import io
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests
from pymongo import MongoClient

from csv_safe import csv_safe_cell

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "http://localhost:8000").rstrip("/")
API = f"{BASE_URL}/api"
MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "test_database")
ADMIN = {"Authorization": "Bearer test_session_admin_001"}
TODAY = datetime.now(timezone.utc).date().isoformat()
FILE_PATH = "gtg-attendance/avatars/user_testadmin01/missing.jpg"


@pytest.fixture
def db():
    client = MongoClient(MONGO_URL)
    yield client[DB_NAME]
    client.close()


@pytest.fixture(autouse=True)
def clear_attempts(db):
    db.login_attempts.delete_many({})
    yield
    db.login_attempts.delete_many({})


def _insert_session(db, user_id, token, *, expired=False, must_change=False):
    now = datetime.now(timezone.utc)
    expires = now - timedelta(minutes=5) if expired else now + timedelta(days=1)
    db.users.update_one({"user_id": user_id}, {"$set": {"must_change_password": must_change}})
    db.user_sessions.delete_many({"session_token": token})
    db.user_sessions.insert_one({
        "user_id": user_id,
        "session_token": token,
        "expires_at": expires.isoformat(),
        "created_at": now.isoformat(),
    })
    return token


@pytest.fixture
def expired_admin(db):
    token = f"TEST_expired_admin_{uuid.uuid4().hex[:8]}"
    _insert_session(db, "user_testadmin01", token, expired=True)
    yield token
    db.user_sessions.delete_many({"session_token": token})


@pytest.fixture
def expired_emp(db):
    token = f"TEST_expired_emp_{uuid.uuid4().hex[:8]}"
    _insert_session(db, "user_testemp01", token, expired=True)
    yield token
    db.user_sessions.delete_many({"session_token": token})


@pytest.fixture
def forced_admin(db):
    token = f"TEST_mustchg_admin_{uuid.uuid4().hex[:8]}"
    _insert_session(db, "user_testadmin01", token, must_change=True)
    yield token
    db.users.update_one({"user_id": "user_testadmin01"}, {"$set": {"must_change_password": False}})
    db.user_sessions.delete_many({"session_token": token})


@pytest.fixture
def forced_emp(db):
    token = f"TEST_mustchg_emp_{uuid.uuid4().hex[:8]}"
    original = db.users.find_one({"user_id": "user_testemp01"}, {"must_change_password": 1})
    _insert_session(db, "user_testemp01", token, must_change=True)
    yield token
    db.users.update_one(
        {"user_id": "user_testemp01"},
        {"$set": {"must_change_password": bool((original or {}).get("must_change_password"))}},
    )
    db.user_sessions.delete_many({"session_token": token})


MANUAL_TOKEN_ROUTES = [
    ("GET", f"/files/{FILE_PATH}", None),
    ("GET", f"/admin/reports.csv?from={TODAY}&to={TODAY}", None),
    ("GET", "/admin/reports/payroll-details.csv", None),
    ("GET", f"/admin/reports/punches.csv?from={TODAY}&to={TODAY}", None),
    ("GET", f"/admin/geofence-alerts/history.csv?from={TODAY}&to={TODAY}", None),
    ("GET", f"/admin/reports/payroll-summary?month={TODAY[:7]}&format=csv", None),
    ("GET", f"/me/calendar.csv?month={TODAY[:7]}", None),
]


class TestExpiredSessions:
    @pytest.mark.parametrize("method,path,_", MANUAL_TOKEN_ROUTES)
    def test_expired_bearer_is_401(self, expired_admin, method, path, _):
        r = requests.request(method, f"{API}{path}", headers={"Authorization": f"Bearer {expired_admin}"})
        assert r.status_code == 401, r.text
        assert "expired" in r.json()["detail"].lower() or "invalid" in r.json()["detail"].lower() or r.status_code == 401

    def test_expired_cookie_is_401_on_files_and_csv(self, expired_admin):
        cookies = {"session_token": expired_admin}
        for path in (
            f"/files/{FILE_PATH}",
            f"/admin/reports.csv?from={TODAY}&to={TODAY}",
            "/admin/reports/payroll-details.csv",
        ):
            r = requests.get(f"{API}{path}", cookies=cookies)
            assert r.status_code == 401, (path, r.status_code, r.text)

    def test_query_auth_is_rejected(self, expired_admin):
        r = requests.get(
            f"{API}/admin/reports.csv",
            params={"from": TODAY, "to": TODAY, "auth": expired_admin},
        )
        assert r.status_code == 401
        live = requests.get(
            f"{API}/admin/reports.csv",
            params={"from": TODAY, "to": TODAY, "auth": "test_session_admin_001"},
        )
        assert live.status_code == 401


class TestMustChangePassword:
    @pytest.mark.parametrize("method,path,_", MANUAL_TOKEN_ROUTES)
    def test_forced_password_blocks_manual_token_routes(self, forced_admin, method, path, _):
        r = requests.request(method, f"{API}{path}", headers={"Authorization": f"Bearer {forced_admin}"})
        assert r.status_code == 403, (path, r.status_code, r.text)
        assert "password" in r.json()["detail"].lower()

    def test_forced_password_still_allows_me(self, forced_admin):
        r = requests.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {forced_admin}"})
        assert r.status_code == 200
        assert r.json()["must_change_password"] is True

    def test_employee_file_route_enforces_must_change(self, forced_emp):
        r = requests.get(f"{API}/files/{FILE_PATH}", headers={"Authorization": f"Bearer {forced_emp}"})
        assert r.status_code == 403


class TestSessionCookie:
    def test_login_sets_httponly_secure_lax(self):
        r = requests.post(f"{API}/auth/login", json={"email": "emp1.test@gtgroups.local", "password": "RaviReset@26"})
        assert r.status_code == 200, r.text
        sc = r.headers.get("set-cookie", "").lower()
        assert "session_token=" in sc
        assert "httponly" in sc
        assert "secure" in sc
        assert "samesite=lax" in sc
        assert "samesite=none" not in sc

    def test_cookie_alone_authenticates(self):
        r = requests.post(f"{API}/auth/login", json={"email": "emp1.test@gtgroups.local", "password": "RaviReset@26"})
        assert r.status_code == 200, r.text
        token = r.cookies.get("session_token")
        assert token
        assert "session_token" not in r.json()
        cookies = {"session_token": token}
        me = requests.get(f"{API}/auth/me", cookies=cookies)
        assert me.status_code == 200
        assert me.json()["email"] == "emp1.test@gtgroups.local"
        csv_r = requests.get(f"{API}/me/calendar.csv", params={"month": TODAY[:7]}, cookies=cookies)
        assert csv_r.status_code == 200
        assert "text/csv" in csv_r.headers.get("content-type", "")
        out = requests.post(f"{API}/auth/logout", cookies=cookies)
        assert out.status_code == 200
        assert requests.get(f"{API}/auth/me", cookies=cookies).status_code == 401


class TestForgotPasswordRateLimit:
    def test_email_limit(self):
        email = f"forgot_rl_{uuid.uuid4().hex[:8]}@gtgroups.local"
        for _ in range(5):
            r = requests.post(f"{API}/auth/forgot-password", json={"email": email})
            assert r.status_code == 200, r.text
        blocked = requests.post(f"{API}/auth/forgot-password", json={"email": email})
        assert blocked.status_code == 429
        assert "minute" in blocked.json()["detail"].lower()

    def test_ip_limit(self):
        for i in range(10):
            r = requests.post(
                f"{API}/auth/forgot-password",
                json={"email": f"forgot_ip_{uuid.uuid4().hex[:8]}@gtgroups.local"},
            )
            assert r.status_code == 200, (i, r.text)
        blocked = requests.post(
            f"{API}/auth/forgot-password",
            json={"email": f"forgot_ip_{uuid.uuid4().hex[:8]}@gtgroups.local"},
        )
        assert blocked.status_code == 429


class TestCsvFormulaNeutralization:
    def test_csv_safe_cell_rules(self):
        assert csv_safe_cell("=CMD()") == "'=CMD()"
        assert csv_safe_cell("+SUM(A1)") == "'+SUM(A1)"
        assert csv_safe_cell("-2+3") == "'-2+3"
        assert csv_safe_cell("@SUM(A1)") == "'@SUM(A1)"
        assert csv_safe_cell("\t=1+1") == "'\t=1+1"
        assert csv_safe_cell("\r=1+1") == "'\r=1+1"
        assert csv_safe_cell("-12.5") == "-12.5"
        assert csv_safe_cell("+3") == "+3"
        assert csv_safe_cell(-4) == -4
        assert csv_safe_cell(7.25) == 7.25
        assert csv_safe_cell("Ravi Kumar") == "Ravi Kumar"
        assert csv_safe_cell("") == ""
        assert csv_safe_cell(None) == ""

    def test_reports_csv_quotes_formula_names(self, db):
        uid = f"user_csv_{uuid.uuid4().hex[:8]}"
        token = f"TEST_csv_admin_{uuid.uuid4().hex[:8]}"
        db.users.insert_one({
            "user_id": uid,
            "email": f"{uid}@gtgroups.local",
            "name": "=1+1",
            "role": "employee",
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        try:
            r = requests.get(
                f"{API}/admin/reports.csv",
                params={"from": TODAY, "to": TODAY},
                headers=ADMIN,
            )
            assert r.status_code == 200, r.text
            rows = list(csv.reader(io.StringIO(r.text)))
            names = [row[0] for row in rows[1:]]
            assert "'=1+1" in names
            assert "=1+1" not in names
        finally:
            db.users.delete_one({"user_id": uid})
            db.user_sessions.delete_many({"session_token": token})
