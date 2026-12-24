"""Anomaly alerts (anti-proxy) and the append-only admin audit log."""
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
os.environ.setdefault("DB_NAME", "kelasa_anomaly_audit_test")
os.environ.setdefault("VAPID_PUBLIC_KEY", "test-public")
os.environ.setdefault("VAPID_PRIVATE_KEY", "test-private")
os.environ.setdefault("VAPID_SUBJECT", "mailto:anomaly-test@example.com")
os.environ.setdefault("WEBHOOK_CRON_SECRET", "anomaly-secret")
os.environ.setdefault("LOCAL_STORAGE_DIR", "/tmp/kelasa-anomaly-uploads")
os.environ.setdefault("FACE_RECOGNITION_ENABLED", "false")

TINY_JPEG_B64 = (
    "/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0a"
    "HBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIy"
    "MjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAABAAEDASIA"
    "AhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQA"
    "AAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3"
    "ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWm"
    "p6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEA"
    "AwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSEx"
    "BhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElK"
    "U1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3"
    "uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwD8/wAo"
    "oooA/9k="
)

# Assigned branch circle around MG Road, Bengaluru.
BRANCH = {"unit_id": "site_yard", "name": "Yard", "lat": 12.9720, "lng": 77.5946, "radius_m": 200}
INSIDE = (12.9720, 77.5946)
# ~2 km north of the branch centre.
FAR = (12.9900, 77.5946)


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def _today():
    return datetime.now(timezone.utc).astimezone(__import__("zoneinfo").ZoneInfo("Asia/Kolkata")).date().isoformat()


@pytest.fixture
def api():
    from cryptography.fernet import Fernet
    os.environ["PAYROLL_DATA_KEY"] = Fernet.generate_key().decode()
    from mongomock_motor import AsyncMongoMockClient
    import server
    server.LOCAL_STORAGE_DIR = Path("/tmp/kelasa-anomaly-uploads")
    server.LOCAL_STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    server.db = AsyncMongoMockClient()["kelasa_anomaly_audit_test"]
    now = datetime.now(timezone.utc)
    day = _today()
    people = [
        ("emp", "employee", "Yard", "Emp One", [], False),
        ("emp2", "employee", "Yard", "Emp Two", [], False),
        ("field", "employee", "Yard", "Field One", [], True),
        ("other", "employee", "Mill", "Other Emp", [], False),
        ("sub", "sub_admin", "Yard", "Sub Yard", ["Yard"], False),
        ("admin", "admin", None, "Admin", [], False),
    ]
    import asyncio

    async def seed():
        for user_id, role, site, name, managed, field in people:
            await server.db.users.insert_one({
                "user_id": user_id, "email": f"{user_id}@anomaly.example", "name": name, "role": role,
                "site": site, "timezone": "Asia/Kolkata", "managed_sites": managed, "managed_departments": [],
                "shift_start": "09:00", "shift_end": "18:00", "break_max_minutes": 60,
                "field_staff": field, "pending_invite": False, "must_change_password": False,
                "created_at": "2020-01-01T00:00:00+00:00",
            })
            await server.db.user_sessions.insert_one({
                "user_id": user_id, "session_token": f"tok_{user_id}",
                "expires_at": (now + timedelta(days=2)).isoformat(), "created_at": now.isoformat(),
            })
        await server.db.sites.insert_one({**BRANCH, "created_at": now.isoformat()})
        await server.db.sites.insert_one({
            "unit_id": "site_mill", "name": "Mill", "lat": 13.10, "lng": 77.60, "radius_m": 200,
            "created_at": now.isoformat(),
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
        client.day = day
        yield client
    server.push_to_subscriptions = original


def _insert_attendance(record):
    import asyncio
    import server
    asyncio.run(server.db.attendance.insert_one(record))


def _audit_rows():
    import asyncio
    import server
    return asyncio.run(server.db.audit_log.find({}, {"_id": 0}).to_list(200))


class TestAnomalyDetection:
    def test_repeated_face_mismatches_same_day(self, api):
        day = api.day
        _insert_attendance({
            "record_id": "att_face1", "user_id": "emp", "date": day,
            "check_in": f"{day}T03:30:00+00:00", "check_out": f"{day}T12:30:00+00:00",
            "check_in_face_verified": False, "check_in_face_review_reason": "face mismatch",
            "check_out_face_verified": False, "check_out_face_review_reason": "face mismatch, no face",
            "breaks": [],
        })
        listed = api.get("/api/admin/anomalies", headers=_headers("tok_admin"), params={"from": day, "to": day})
        assert listed.status_code == 200, listed.text
        faces = [row for row in listed.json()["items"] if row["type"] == "face_mismatch" and row["user_id"] == "emp"]
        assert len(faces) == 1
        assert faces[0]["status"] == "open"
        assert faces[0]["details"]["count"] >= 2
        assert faces[0]["details"]["threshold"] == 2

    def test_unfiltered_open_list_matches_summary_for_earlier_dates(self, api):
        today = api.day
        earlier = (datetime.fromisoformat(today) - timedelta(days=2)).date().isoformat()
        _insert_attendance({
            "record_id": "att_face_earlier", "user_id": "emp", "date": earlier,
            "check_in": f"{earlier}T03:30:00+00:00", "check_out": f"{earlier}T12:30:00+00:00",
            "check_in_face_verified": False, "check_in_face_review_reason": "face mismatch",
            "check_out_face_verified": False, "check_out_face_review_reason": "face mismatch, no face",
            "breaks": [],
        })
        _insert_attendance({
            "record_id": "att_face_today", "user_id": "emp2", "date": today,
            "check_in": f"{today}T03:30:00+00:00", "check_out": f"{today}T12:30:00+00:00",
            "check_in_face_verified": False, "check_in_face_review_reason": "face mismatch",
            "check_out_face_verified": False, "check_out_face_review_reason": "face mismatch",
            "breaks": [],
        })

        summary = api.get("/api/admin/anomalies/summary", headers=_headers("tok_admin"))
        assert summary.status_code == 200, summary.text
        open_count = summary.json()["open_count"]
        assert open_count >= 2

        omitted = api.get("/api/admin/anomalies", headers=_headers("tok_admin"), params={"status": "open"})
        assert omitted.status_code == 200, omitted.text
        omitted_items = omitted.json()["items"]
        assert omitted.json()["open_count"] == open_count
        assert len(omitted_items) == open_count
        dates = {row["date"] for row in omitted_items}
        assert earlier in dates
        assert today in dates
        assert omitted_items == sorted(omitted_items, key=lambda row: (row["date"], row["created_at"]), reverse=True)

        empty = api.get(
            "/api/admin/anomalies",
            headers=_headers("tok_admin"),
            params={"status": "open", "from": "", "to": ""},
        )
        assert empty.status_code == 200, empty.text
        assert empty.json()["open_count"] == open_count
        assert {row["alert_id"] for row in empty.json()["items"]} == {row["alert_id"] for row in omitted_items}

        today_only = api.get(
            "/api/admin/anomalies",
            headers=_headers("tok_admin"),
            params={"status": "open", "from": today, "to": today},
        )
        assert today_only.status_code == 200, today_only.text
        today_ids = {row["alert_id"] for row in today_only.json()["items"]}
        earlier_ids = {row["alert_id"] for row in omitted_items if row["date"] == earlier}
        assert earlier_ids
        assert today_ids.isdisjoint(earlier_ids)
        assert today_only.json()["open_count"] < open_count

    def test_one_face_mismatch_does_not_flag(self, api):
        day = api.day
        _insert_attendance({
            "record_id": "att_face_one", "user_id": "emp2", "date": day,
            "check_in": f"{day}T03:30:00+00:00",
            "check_in_face_verified": False, "check_in_face_review_reason": "face mismatch",
            "breaks": [],
        })
        listed = api.get("/api/admin/anomalies", headers=_headers("tok_admin"), params={"type": "face_mismatch"})
        assert listed.status_code == 200
        assert not [row for row in listed.json()["items"] if row["user_id"] == "emp2"]

    def test_out_of_branch_punch_records_distance_and_branch(self, api):
        day = api.day
        _insert_attendance({
            "record_id": "att_far", "user_id": "field", "date": day,
            "check_in": f"{day}T03:30:00+00:00",
            "check_in_lat": FAR[0], "check_in_lng": FAR[1], "check_in_accuracy": 10,
            "breaks": [],
        })
        listed = api.get("/api/admin/anomalies", headers=_headers("tok_admin"), params={"type": "out_of_branch"})
        assert listed.status_code == 200, listed.text
        rows = [row for row in listed.json()["items"] if row["user_id"] == "field"]
        assert len(rows) == 1
        assert rows[0]["details"]["branch_name"] == "Yard"
        assert rows[0]["details"]["distance_m"] > 150
        assert "Yard" in rows[0]["summary"]

    def test_inside_assigned_branch_is_not_flagged(self, api):
        day = api.day
        _insert_attendance({
            "record_id": "att_in", "user_id": "emp", "date": day,
            "check_in": f"{day}T03:30:00+00:00",
            "check_in_lat": INSIDE[0], "check_in_lng": INSIDE[1], "check_in_accuracy": 8,
            "breaks": [],
        })
        listed = api.get("/api/admin/anomalies", headers=_headers("tok_admin"), params={"type": "out_of_branch"})
        assert not [row for row in listed.json()["items"] if row.get("details", {}).get("record_id") == "att_in"]

    def test_shared_device_two_employees_same_day(self, api):
        day = api.day
        device = "phone-shared-001"
        _insert_attendance({
            "record_id": "att_dev1", "user_id": "emp", "date": day,
            "check_in": f"{day}T03:30:00+00:00", "check_in_device_id": device, "breaks": [],
        })
        _insert_attendance({
            "record_id": "att_dev2", "user_id": "emp2", "date": day,
            "check_in": f"{day}T04:00:00+00:00", "check_in_device_id": device, "breaks": [],
        })
        listed = api.get("/api/admin/anomalies", headers=_headers("tok_admin"), params={"type": "shared_device"})
        assert listed.status_code == 200, listed.text
        rows = listed.json()["items"]
        assert len(rows) == 1
        assert set(rows[0]["involved_user_ids"]) == {"emp", "emp2"}
        assert rows[0]["details"]["device_id"] == device

    def test_punch_without_device_id_still_works(self, api):
        punched = api.post("/api/attendance/checkin", headers=_headers("tok_field"), json={
            "lat": INSIDE[0], "lng": INSIDE[1], "accuracy": 8, "image_b64": TINY_JPEG_B64,
        })
        assert punched.status_code == 200, punched.text
        listed = api.get("/api/admin/anomalies", headers=_headers("tok_admin"), params={"type": "shared_device"})
        assert listed.status_code == 200
        assert listed.json()["items"] == []

    def test_live_punches_with_same_device_flag_shared_device(self, api):
        device = "browser-live-99"
        first = api.post("/api/attendance/checkin", headers=_headers("tok_emp"), json={
            "lat": INSIDE[0], "lng": INSIDE[1], "accuracy": 8, "image_b64": TINY_JPEG_B64, "device_id": device,
        })
        assert first.status_code == 200, first.text
        second = api.post("/api/attendance/checkin", headers=_headers("tok_emp2"), json={
            "lat": INSIDE[0], "lng": INSIDE[1], "accuracy": 8, "image_b64": TINY_JPEG_B64, "device_id": device,
        })
        assert second.status_code == 200, second.text
        listed = api.get("/api/admin/anomalies", headers=_headers("tok_admin"), params={"type": "shared_device"})
        rows = listed.json()["items"]
        assert len(rows) == 1
        assert set(rows[0]["involved_user_ids"]) == {"emp", "emp2"}


class TestAnomalyAckAndScope:
    def _open_face_alert(self, api):
        day = api.day
        _insert_attendance({
            "record_id": "att_ack", "user_id": "emp", "date": day,
            "check_in": f"{day}T03:30:00+00:00", "check_out": f"{day}T12:30:00+00:00",
            "check_in_face_review_reason": "face mismatch", "check_in_face_verified": False,
            "check_out_face_review_reason": "face mismatch", "check_out_face_verified": False,
            "breaks": [],
        })
        listed = api.get("/api/admin/anomalies", headers=_headers("tok_admin"), params={"type": "face_mismatch"})
        rows = [row for row in listed.json()["items"] if row["user_id"] == "emp"]
        assert rows, listed.text
        return rows[0]

    def test_acknowledge_persists_and_does_not_reopen(self, api):
        alert = self._open_face_alert(api)
        acked = api.post(f"/api/admin/anomalies/{alert['alert_id']}/ack", headers=_headers("tok_admin"))
        assert acked.status_code == 200, acked.text
        assert acked.json()["alert"]["status"] == "acknowledged"
        # Another mismatch on the same day updates details but must stay closed.
        day = api.day
        _insert_attendance({
            "record_id": "att_ack2", "user_id": "emp", "date": day,
            "check_in": f"{day}T13:00:00+00:00",
            "check_in_face_review_reason": "face mismatch", "check_in_face_verified": False,
            "breaks": [],
        })
        again = api.get("/api/admin/anomalies", headers=_headers("tok_admin"), params={"type": "face_mismatch"})
        same = [row for row in again.json()["items"] if row["alert_id"] == alert["alert_id"]]
        assert len(same) == 1
        assert same[0]["status"] == "acknowledged"
        assert same[0]["acknowledged_at"]
        open_only = api.get("/api/admin/anomalies", headers=_headers("tok_admin"), params={"status": "open", "type": "face_mismatch"})
        assert not [row for row in open_only.json()["items"] if row["alert_id"] == alert["alert_id"]]

    def test_admin_sees_all_subadmin_sees_scope_employee_forbidden(self, api):
        day = api.day
        _insert_attendance({
            "record_id": "att_yard", "user_id": "emp", "date": day,
            "check_in": f"{day}T03:30:00+00:00", "check_out": f"{day}T12:00:00+00:00",
            "check_in_face_review_reason": "face mismatch", "check_out_face_review_reason": "face mismatch",
            "breaks": [],
        })
        _insert_attendance({
            "record_id": "att_mill", "user_id": "other", "date": day,
            "check_in": f"{day}T03:30:00+00:00", "check_out": f"{day}T12:00:00+00:00",
            "check_in_face_review_reason": "face mismatch", "check_out_face_review_reason": "face mismatch",
            "breaks": [],
        })
        admin = api.get("/api/admin/anomalies", headers=_headers("tok_admin"), params={"type": "face_mismatch"})
        assert admin.status_code == 200
        admin_users = {row["user_id"] for row in admin.json()["items"]}
        assert {"emp", "other"} <= admin_users

        sub = api.get("/api/admin/anomalies", headers=_headers("tok_sub"), params={"type": "face_mismatch"})
        assert sub.status_code == 200, sub.text
        sub_users = {row["user_id"] for row in sub.json()["items"]}
        assert "emp" in sub_users
        assert "other" not in sub_users

        emp = api.get("/api/admin/anomalies", headers=_headers("tok_emp"))
        assert emp.status_code == 403
        emp_ack = api.post("/api/admin/anomalies/anm_missing/ack", headers=_headers("tok_emp"))
        assert emp_ack.status_code == 403

        mill = [row for row in admin.json()["items"] if row["user_id"] == "other"][0]
        denied = api.post(f"/api/admin/anomalies/{mill['alert_id']}/ack", headers=_headers("tok_sub"))
        assert denied.status_code == 403


class TestAuditLog:
    def test_mutations_are_captured_and_passwords_redacted(self, api):
        secret = "TempPass#99"
        reset = api.patch("/api/admin/employees/emp/password", headers=_headers("tok_admin"), json={"password": secret})
        assert reset.status_code == 200, reset.text
        listed = api.get("/api/admin/audit-log", headers=_headers("tok_admin"), params={"q": "password"})
        assert listed.status_code == 200, listed.text
        entries = listed.json()["entries"]
        assert entries
        blob = str(listed.json())
        assert secret not in blob
        assert "password_hash" not in blob
        stored = _audit_rows()
        stored_blob = str(stored)
        assert secret not in stored_blob
        assert "$2" not in stored_blob
        password_rows = [row for row in stored if row["action"] == "password_set"]
        assert password_rows
        assert password_rows[0]["actor_id"] == "admin"
        assert password_rows[0]["actor_role"] == "admin"
        assert password_rows[0]["target_user_id"] == "emp"
        assert password_rows[0]["timestamp"]
        password_change = password_rows[0]["changes"]["password"]
        if isinstance(password_change, dict):
            assert password_change.get("after") == "[redacted]"
        else:
            assert password_change == "[redacted]"

    def test_leave_regularisation_timing_and_anomaly_ack_are_logged(self, api):
        import asyncio
        import server
        day = api.day
        leave_id = "lv_audit1"
        asyncio.run(server.db.leave_requests.insert_one({
            "leave_id": leave_id, "user_id": "emp", "user_name": "Emp One",
            "type_name": "Paid leave", "start_date": day, "end_date": day, "days": 1,
            "status": "pending", "created_at": datetime.now(timezone.utc).isoformat(),
        }))
        decided = api.post(f"/api/admin/leave/{leave_id}/decide", headers=_headers("tok_admin"), json={"status": "approved"})
        assert decided.status_code == 200, decided.text

        filed = api.post("/api/regularizations", headers=_headers("tok_emp"), json={
            "date": (datetime.fromisoformat(day) - timedelta(days=2)).date().isoformat()
            if datetime.fromisoformat(day).weekday() != 0
            else (datetime.fromisoformat(day) - timedelta(days=3)).date().isoformat(),
            "check_in": "09:00", "check_out": "18:00", "reason": "Forgot to punch at the gate",
        })
        # Regularisation window may reject older dates; fall back to a direct pending row.
        if filed.status_code == 200:
            rid = filed.json()["request"]["request_id"]
        else:
            rid = "reg_audit1"
            past = (datetime.fromisoformat(day) - timedelta(days=2)).date().isoformat()
            asyncio.run(server.db.regularizations.insert_one({
                "request_id": rid, "user_id": "emp", "date": past,
                "check_in": "09:00", "check_out": "18:00", "reason": "Forgot to punch",
                "status": "pending", "created_at": datetime.now(timezone.utc).isoformat(),
            }))
        decided_reg = api.post(f"/api/admin/regularizations/{rid}/decide", headers=_headers("tok_admin"),
                               json={"decision": "rejected", "note": "Times do not match the gate log"})
        assert decided_reg.status_code == 200, decided_reg.text

        shift = api.patch("/api/admin/employees/emp/shift", headers=_headers("tok_admin"), json={"shift_start": "08:30"})
        assert shift.status_code == 200, shift.text

        alert = TestAnomalyAckAndScope()._open_face_alert(api)
        acked = api.post(f"/api/admin/anomalies/{alert['alert_id']}/ack", headers=_headers("tok_sub"))
        assert acked.status_code == 200, acked.text

        actions = {row["action"] for row in _audit_rows()}
        assert "leave_approved" in actions
        assert "regularization_rejected" in actions
        assert "shift_updated" in actions
        assert "anomaly_acknowledged" in actions

    def test_audit_log_is_admin_only_and_immutable(self, api):
        assert api.get("/api/admin/audit-log", headers=_headers("tok_emp")).status_code == 403
        assert api.get("/api/admin/audit-log", headers=_headers("tok_sub")).status_code == 403
        api.patch("/api/admin/employees/emp/password", headers=_headers("tok_admin"), json={"password": "TempPass#99"})
        assert api.get("/api/admin/audit-log", headers=_headers("tok_admin")).status_code == 200
        assert api.post("/api/admin/audit-log", headers=_headers("tok_admin"), json={"summary": "nope"}).status_code in (404, 405)
        assert api.put("/api/admin/audit-log", headers=_headers("tok_admin"), json={"summary": "nope"}).status_code in (404, 405)
        assert api.patch("/api/admin/audit-log", headers=_headers("tok_admin"), json={"summary": "nope"}).status_code in (404, 405)
        assert api.delete("/api/admin/audit-log", headers=_headers("tok_admin")).status_code in (404, 405)
        rows = _audit_rows()
        assert rows
        audit_id = rows[0]["audit_id"]
        assert api.delete(f"/api/admin/audit-log/{audit_id}", headers=_headers("tok_admin")).status_code in (404, 405)
        assert api.patch(f"/api/admin/audit-log/{audit_id}", headers=_headers("tok_admin"), json={"summary": "x"}).status_code in (404, 405)


class TestHelpers:
    def test_redaction_and_device_id(self):
        import audit_log
        import anomalies
        cleaned = audit_log.redact_changes({
            "password": "secret",
            "password_hash": "$2b$12$abcdefghijklmnopqrstuuABCDEFGHIJKLMNOPQRSTUVWX12",
            "nested": {"token": "abc", "role": "admin"},
        })
        assert cleaned["password"] == "[redacted]"
        assert cleaned["password_hash"] == "[redacted]"
        assert cleaned["nested"]["token"] == "[redacted]"
        assert cleaned["nested"]["role"] == "admin"
        assert anomalies.normalize_device_id("phone-shared-001") == "phone-shared-001"
        assert anomalies.normalize_device_id("bad") is None
        assert anomalies.normalize_device_id(None) is None
        assert anomalies.is_face_mismatch("face mismatch")
        assert not anomalies.is_face_mismatch("low light")
