"""Admin tools: payroll prep, approvals, punctuality, notice targeting, incomplete profiles."""
import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
os.environ.setdefault("DB_NAME", "kelasa_admin_tools_test")
os.environ.setdefault("VAPID_PUBLIC_KEY", "test-public")
os.environ.setdefault("VAPID_PRIVATE_KEY", "test-private")
os.environ.setdefault("VAPID_SUBJECT", "mailto:admin-tools@example.com")
os.environ.setdefault("WEBHOOK_CRON_SECRET", "admin-tools-secret")
os.environ.setdefault("LOCAL_STORAGE_DIR", "/tmp/kelasa-admin-tools-uploads")
os.environ.setdefault("FACE_RECOGNITION_ENABLED", "false")

IST = ZoneInfo("Asia/Kolkata")
MONTH = "2026-11"
DAY = "2026-11-26"  # Thursday
SALARY_KEYS = {"salary", "ctc", "gross", "net", "amount", "bank", "account_number"}


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def _at(day, hour, minute):
    local = datetime.fromisoformat(f"{day}T{hour:02d}:{minute:02d}:00").replace(tzinfo=IST)
    return local.astimezone(timezone.utc).isoformat()


def _embedding():
    return [0.01] * 512


async def _seed(database):
    now = datetime.now(timezone.utc).isoformat()
    people = [
        ("ada", "employee", "GTWAV", "Ada Wave", {"shift_start": "09:00", "shift_end": "18:00",
                                                 "employee_code": "W1", "face_descriptor": _embedding()}),
        ("avi", "employee", "GTWAV", "=Avi Wave", {"shift_start": "09:00", "shift_end": "18:00",
                                                  "employee_code": "W2"}),
        ("ben", "employee", "GTWAL", "Ben Wall", {"shift_start": "09:00", "shift_end": "18:00",
                                                 "employee_code": "L1", "face_descriptor": _embedding()}),
        ("sia", "employee", "SVCOE", "Sia College", {"shift_start": "09:00", "shift_end": "18:00",
                                                    "employee_code": "S1", "face_descriptor": _embedding()}),
        ("sam", "sub_admin", "GTWAV", "Sam Wave", {"managed_sites": ["GTWAV"], "shift_start": "09:00",
                                                  "shift_end": "18:00", "face_descriptor": _embedding()}),
        ("sid", "sub_admin", "GTWAL", "Sid Wall", {"managed_sites": ["GTWAL"], "shift_start": "09:00",
                                                  "shift_end": "18:00", "face_descriptor": _embedding()}),
        ("amy", "admin", None, "Amy Admin", {}),
    ]
    for user_id, role, site, name, extra in people:
        await database.users.insert_one({
            "user_id": user_id,
            "email": f"{user_id}@tools.example",
            "name": name,
            "role": role,
            "site": site,
            "timezone": "Asia/Kolkata",
            "managed_sites": extra.get("managed_sites") or [],
            "managed_departments": [],
            "pending_invite": False,
            "shift_start": extra.get("shift_start"),
            "shift_end": extra.get("shift_end"),
            "weekly_off": [6],
            "face_enrolled": bool(extra.get("face_descriptor")),
            "face_descriptor": extra.get("face_descriptor"),
            "employee_code": extra.get("employee_code"),
            "created_at": now,
            "must_change_password": False,
        })
        await database.user_sessions.insert_one({
            "user_id": user_id,
            "session_token": f"tok_{user_id}",
            "expires_at": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
            "created_at": now,
        })
    for name in ("GTWAV", "GTWAL", "SVCOE", "REAL ESTATE"):
        await database.sites.insert_one({"unit_id": f"site_{name}", "name": name, "created_at": now})
    week = {str(i): {"working": True, "start": "09:00", "end": "18:00"} for i in range(7)}
    await database.work_schedules.insert_one({
        "user_id": "ada", "grace_minutes": 15, "week": week, "updated_at": now,
    })
    await database.leave_types.insert_one({
        "type_id": "lt_lv", "code": "LV", "name": "Leave", "paid": True, "active": True,
    })
    await database.attendance.insert_many([
        {
            "record_id": "att_ada", "user_id": "ada", "date": DAY,
            "check_in": _at(DAY, 9, 1), "check_out": _at(DAY, 18, 0),
            "late_by_minutes": 0, "net_work_minutes": 480, "status": "off_duty",
        },
        {
            "record_id": "att_avi_miss", "user_id": "avi", "date": DAY,
            "check_in": _at(DAY, 9, 0), "check_out": None,
            "late_by_minutes": 0, "net_work_minutes": 0, "status": "on_duty",
        },
        {
            "record_id": "att_ben", "user_id": "ben", "date": DAY,
            "check_in": _at(DAY, 9, 0), "check_out": _at(DAY, 18, 0),
            "late_by_minutes": 0, "net_work_minutes": 480, "status": "off_duty",
        },
        {
            "record_id": "att_sia", "user_id": "sia", "date": DAY,
            "check_in": _at(DAY, 10, 5), "check_out": _at(DAY, 18, 0),
            "late_by_minutes": 0, "net_work_minutes": 420, "status": "off_duty",
        },
    ])
    await database.leave_requests.insert_many([
        {
            "leave_id": "lv_ada", "user_id": "ada", "user_name": "Ada Wave", "status": "approved",
            "type_id": "lt_lv", "type_name": "Leave", "start_date": "2026-11-25", "end_date": "2026-11-25",
            "days": 1, "paid_days": 1, "lop_days": 0, "paid_dates": ["2026-11-25"], "lop_dates": [],
            "created_at": now,
        },
        {
            "leave_id": "lv_pending_ada", "user_id": "ada", "user_name": "Ada Wave", "status": "pending",
            "type_id": "lt_lv", "type_name": "Leave", "start_date": "2026-11-27", "end_date": "2026-11-27",
            "days": 1, "reason": "Family", "created_at": now,
        },
        {
            "leave_id": "lv_pending_ben", "user_id": "ben", "user_name": "Ben Wall", "status": "pending",
            "type_id": "lt_lv", "type_name": "Leave", "start_date": "2026-11-27", "end_date": "2026-11-27",
            "days": 1, "reason": "Personal", "created_at": now,
        },
    ])
    await database.regularizations.insert_one({
        "request_id": "reg_avi", "user_id": "avi", "date": DAY,
        "status": "pending", "check_in": "09:00", "check_out": "18:00", "reason": "Forgot checkout",
        "created_at": now,
    })
    await database.bank_change_requests.insert_one({
        "request_id": "bank_ada", "user_id": "ada", "user_name": "Ada Wave", "status": "pending",
        "account_holder": "Ada Wave", "account_number": "1234567890", "ifsc": "HDFC0001234",
        "bank_name": "HDFC", "created_at": now,
    })
    await database.employee_profiles.insert_one({
        "user_id": "ben", "bank": {"account_number": "999", "ifsc": "HDFC0001"},
    })
    await database.document_requirements.insert_many([
        {"requirement_id": "req_aadhaar", "key": "aadhaar", "name": "Aadhaar", "roles": [], "branches": [], "sort": 1},
    ])
    await database.employee_documents.insert_one({
        "document_id": "doc_ben", "user_id": "ben", "doc_type": "aadhaar", "created_at": now,
    })
    await database.holidays.insert_one({
        "holiday_id": "hol_wave", "date": "2026-11-24", "name": "Wave Day",
        "branches": ["GTWAV"], "created_at": now,
    })
    await database.announcements.insert_many([
        {
            "announcement_id": "ann_legacy", "title": "Legacy notice", "body": "All staff",
            "pinned": False, "author_id": "amy", "author_name": "Amy Admin",
            "created_at": now,
        },
        {
            "announcement_id": "ann_wave", "title": "Wave only", "body": "GTWAV",
            "pinned": False, "author_id": "amy", "author_name": "Amy Admin",
            "audience": "branches", "branches": ["GTWAV"], "created_at": now,
        },
    ])


@pytest.fixture(scope="module")
def api():
    from mongomock_motor import AsyncMongoMockClient
    import server
    import admin_tools
    import payroll_api
    server.LOCAL_STORAGE_DIR = Path("/tmp/kelasa-admin-tools-uploads")
    server.LOCAL_STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    server.db = AsyncMongoMockClient()["kelasa_admin_tools_test"]
    admin_tools.configure_admin_tools(
        get_current_user=server.get_current_user, database=server.db, log_activity=server.log_activity,
    )
    payroll_api.configure_payroll(get_current_user=server.get_current_user, database=server.db)
    asyncio.run(_seed(server.db))
    asyncio.run(server.ensure_document_requirements())
    from fastapi.testclient import TestClient
    with TestClient(server.app) as client:
        yield client


def _row(payload, user_id):
    return next(row for row in payload["rows"] if row["user_id"] == user_id)


def test_payroll_prep_uses_zero_grace_and_hides_salary(api):
    res = api.get(f"/api/admin/payroll-prep?month={MONTH}", headers=_headers("tok_amy"))
    assert res.status_code == 200, res.text
    body = res.json()
    ada = _row(body, "ada")
    assert ada["late_count"] == 1
    assert ada["late_minutes"] == 1
    assert ada["present_days"] >= 1
    assert ada["approved_leave_days"] >= 1
    assert ada["worked_hours"] >= 8
    for row in body["rows"]:
        assert SALARY_KEYS.isdisjoint(row)
        assert "salary" not in row
    sia = _row(body, "sia")
    assert sia["late_count"] == 1
    assert sia["late_minutes"] == 65


def test_payroll_prep_respects_branch_holiday(api):
    wave = api.get(f"/api/admin/payroll-prep?month={MONTH}&branch=GTWAV", headers=_headers("tok_amy")).json()
    wall = api.get(f"/api/admin/payroll-prep?month={MONTH}&branch=GTWAL", headers=_headers("tok_amy")).json()
    assert _row(wave, "ada")["holidays"] >= 1
    assert all(row["site"] == "GTWAV" for row in wave["rows"])
    assert _row(wall, "ben")["holidays"] == 0


def test_sub_admin_payroll_prep_is_branch_scoped(api):
    res = api.get(f"/api/admin/payroll-prep?month={MONTH}", headers=_headers("tok_sam"))
    assert res.status_code == 200, res.text
    ids = {row["user_id"] for row in res.json()["rows"]}
    assert "ada" in ids and "avi" in ids
    assert "ben" not in ids and "sia" not in ids
    blocked = api.get(f"/api/admin/payroll-prep?month={MONTH}&branch=GTWAL", headers=_headers("tok_sam"))
    assert blocked.status_code == 403
    emp = api.get(f"/api/admin/payroll-prep?month={MONTH}", headers=_headers("tok_ada"))
    assert emp.status_code == 403


def test_payroll_prep_csv_neutralizes_formulas_and_uses_session(api):
    anon = api.get(f"/api/admin/payroll-prep.csv?month={MONTH}")
    assert anon.status_code == 401
    res = api.get(f"/api/admin/payroll-prep.csv?month={MONTH}&branch=GTWAV", headers=_headers("tok_amy"))
    assert res.status_code == 200, res.text
    assert "text/csv" in res.headers.get("content-type", "")
    text = res.text
    assert "Present days" in text
    assert "'=Avi Wave" in text
    assert "salary" not in text.lower()
    sub = api.get(f"/api/admin/payroll-prep.csv?month={MONTH}", headers=_headers("tok_sam"))
    assert sub.status_code == 200
    assert "Ben Wall" not in sub.text


def test_approvals_queue_scopes_and_hides_bank_from_sub_admin(api):
    admin = api.get("/api/admin/approvals", headers=_headers("tok_amy")).json()
    kinds = {item["kind"] for item in admin["items"]}
    assert kinds == {"leave", "correction", "bank"}
    assert admin["pending_count"] >= 4
    sub = api.get("/api/admin/approvals", headers=_headers("tok_sam")).json()
    sub_ids = {(item["kind"], item["id"]) for item in sub["items"]}
    assert ("leave", "lv_pending_ada") in sub_ids
    assert ("leave", "lv_pending_ben") not in sub_ids
    assert ("correction", "reg_avi") in sub_ids
    assert all(item["kind"] != "bank" for item in sub["items"])
    denied = api.post(
        "/api/admin/approvals/bank/bank_ada/decide",
        headers=_headers("tok_sam"),
        json={"decision": "approved", "note": ""},
    )
    assert denied.status_code == 403


def test_approval_decide_logs_and_clears_pending(api):
    res = api.post(
        "/api/admin/approvals/leave/lv_pending_ada/decide",
        headers=_headers("tok_sam"),
        json={"decision": "rejected", "note": "Need coverage"},
    )
    assert res.status_code == 200, res.text
    leftover = api.get("/api/admin/approvals", headers=_headers("tok_sam")).json()
    assert all(item["id"] != "lv_pending_ada" for item in leftover["items"])
    logs = api.get("/api/admin/activity", headers=_headers("tok_amy"))
    # Activity is admin-only; confirm the write landed even if the list shape differs.
    import server
    found = asyncio.run(server.db.activity_log.find_one({"action": "leave_rejected", "target_name": "Ada Wave"}))
    assert found


def test_punctuality_ranks_latecomers_and_missed_checkouts(api):
    res = api.get(f"/api/admin/punctuality?month={MONTH}", headers=_headers("tok_amy"))
    assert res.status_code == 200, res.text
    body = res.json()
    late_ids = [row["user_id"] for row in body["latecomers"]]
    assert late_ids[0] == "sia"
    assert "ada" in late_ids
    missed_ids = [row["user_id"] for row in body["missed_checkouts"]]
    assert "avi" in missed_ids
    punctual_ids = [row["user_id"] for row in body["punctual"]]
    assert punctual_ids[0] in {"ben", "avi"}
    sub = api.get(f"/api/admin/punctuality?month={MONTH}", headers=_headers("tok_sid")).json()
    assert all(row["site"] == "GTWAL" for row in sub["latecomers"] + sub["missed_checkouts"] + sub["punctual"])


def test_legacy_notice_stays_company_wide_and_branch_notice_is_targeted(api):
    emp_wave = api.get("/api/announcements", headers=_headers("tok_ada")).json()["announcements"]
    emp_wall = api.get("/api/announcements", headers=_headers("tok_ben")).json()["announcements"]
    wave_ids = {row["announcement_id"] for row in emp_wave}
    wall_ids = {row["announcement_id"] for row in emp_wall}
    assert "ann_legacy" in wave_ids and "ann_legacy" in wall_ids
    assert "ann_wave" in wave_ids
    assert "ann_wave" not in wall_ids


def test_notice_read_receipts_and_alias_endpoint(api):
    unread = api.post("/api/notices/ann_wave/read", headers=_headers("tok_ada"))
    assert unread.status_code == 200, unread.text
    again = api.post("/api/notices/ann_wave/read", headers=_headers("tok_ada"))
    assert again.status_code == 200
    hidden = api.post("/api/notices/ann_wave/read", headers=_headers("tok_ben"))
    assert hidden.status_code == 404
    receipts = api.get("/api/admin/notices/ann_wave/receipts", headers=_headers("tok_amy")).json()
    assert receipts["read_count"] >= 1
    assert any(person["user_id"] == "ada" for person in receipts["read"])
    import server
    stored = asyncio.run(server.db.notice_reads.find_one({"notice_id": "ann_wave", "user_id": "ada"}))
    assert stored and stored.get("read_at")


def test_holiday_and_notice_edit_keep_branch_scope(api):
    patched = api.patch(
        "/api/admin/holidays/hol_wave",
        headers=_headers("tok_amy"),
        json={"branches": ["GTWAV", "GTWAL"], "name": "Wave and Wall"},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["holiday"]["branches"] == ["GTWAL", "GTWAV"]
    blocked = api.patch(
        "/api/admin/holidays/hol_wave",
        headers=_headers("tok_sam"),
        json={"branches": ["SVCOE"]},
    )
    assert blocked.status_code == 403
    notice = api.patch(
        "/api/admin/announcements/ann_wave",
        headers=_headers("tok_amy"),
        json={"audience": "branches", "branches": ["GTWAV", "GTWAL"], "title": "Wave and Wall"},
    )
    assert notice.status_code == 200, notice.text
    wall = api.get("/api/announcements", headers=_headers("tok_ben")).json()["announcements"]
    assert any(row["announcement_id"] == "ann_wave" for row in wall)
    college = api.get("/api/announcements", headers=_headers("tok_sia")).json()["announcements"]
    assert all(row["announcement_id"] != "ann_wave" for row in college)


def test_incomplete_profiles_flags_missing_items_and_scopes(api):
    admin = api.get("/api/admin/incomplete-profiles", headers=_headers("tok_amy")).json()
    by_id = {row["user_id"]: row for row in admin["rows"]}
    assert "avi" in by_id
    assert "face" in by_id["avi"]["missing"]
    assert "bank" in by_id["avi"]["missing"]
    assert "documents" in by_id["avi"]["missing"]
    assert "amy" not in by_id or "face" not in by_id["amy"]["missing"]
    assert "ben" not in by_id
    sub = api.get("/api/admin/incomplete-profiles", headers=_headers("tok_sam")).json()
    assert all(row["site"] == "GTWAV" for row in sub["rows"])
    assert all(row["user_id"] != "ben" for row in sub["rows"])
    emp = api.get("/api/admin/incomplete-profiles", headers=_headers("tok_ada"))
    assert emp.status_code == 403
