"""Zero grace late marking, and the branch-scoped Late Today list."""
import asyncio
import os
import sys
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
os.environ.setdefault("DB_NAME", "kelasa_late_today_test")
os.environ.setdefault("VAPID_PUBLIC_KEY", "test-public")
os.environ.setdefault("VAPID_PRIVATE_KEY", "test-private")
os.environ.setdefault("VAPID_SUBJECT", "mailto:late-test@example.com")
os.environ.setdefault("WEBHOOK_CRON_SECRET", "late-today-secret")
os.environ.setdefault("LOCAL_STORAGE_DIR", "/tmp/kelasa-late-uploads")
os.environ.setdefault("FACE_RECOGNITION_ENABLED", "false")

from attendance_calc import is_late, late_by
from work_timing import late_minutes, resolve_day

IST = ZoneInfo("Asia/Kolkata")
DAY = datetime.now(IST).date()
SENSITIVE = {
    "email", "phone", "password_hash", "face_descriptor", "bank", "uan", "esi",
    "salary", "documents", "user_id", "picture", "photo_path",
}


def _at(hour, minute):
    return datetime.combine(DAY, time(hour, minute), IST).astimezone(timezone.utc).isoformat()


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def ist(hhmm: str) -> datetime:
    local = datetime.fromisoformat(f"{DAY.isoformat()}T{hhmm}:00").replace(tzinfo=IST)
    return local.astimezone(timezone.utc)


async def _seed(database):
    now = datetime.now(timezone.utc).isoformat()
    people = [
        ("ada", "employee", "LateAlpha", "Ada Alpha", {"shift_start": "09:00", "shift_end": "18:00",
                                                       "email": "ada@late.example", "phone": "9000000001"}),
        ("avi", "employee", "LateAlpha", "Avi Alpha", {"shift_start": "09:00", "shift_end": "18:00"}),
        ("ann", "employee", "LateAlpha", "Ann Alpha", {"shift_start": "09:00", "shift_end": "18:00"}),
        ("ben", "employee", "LateBeta", "Ben Beta", {"shift_start": "09:00", "shift_end": "18:00",
                                                     "email": "ben@late.example", "phone": "9000000002"}),
        ("sam", "sub_admin", "LateAlpha", "Sam Alpha", {"managed_sites": ["LateAlpha"]}),
        ("sid", "sub_admin", "LateBeta", "Sid Beta", {"managed_sites": ["LateBeta"]}),
        ("amy", "admin", None, "Amy Admin", {}),
        ("emp", "employee", "LateAlpha", "Emp Viewer", {"shift_start": "09:00", "shift_end": "18:00"}),
    ]
    for user_id, role, site, name, extra in people:
        await database.users.insert_one({
            "user_id": user_id,
            "email": extra.get("email") or f"{user_id}@late.example",
            "phone": extra.get("phone"),
            "name": name,
            "role": role,
            "site": site,
            "timezone": "Asia/Kolkata",
            "managed_sites": extra.get("managed_sites") or [],
            "managed_departments": [],
            "pending_invite": False,
            "shift_start": extra.get("shift_start"),
            "shift_end": extra.get("shift_end"),
            "created_at": now,
            "must_change_password": False,
        })
        await database.user_sessions.insert_one({
            "user_id": user_id,
            "session_token": f"tok_{user_id}",
            "expires_at": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
            "created_at": now,
        })
    for name in ("LateAlpha", "LateBeta"):
        await database.sites.insert_one({"unit_id": f"site_{name}", "name": name, "created_at": now})
    week = {str(i): {"working": True, "start": "09:00", "end": "18:00"} for i in range(7)}
    await database.work_schedules.insert_one({
        "user_id": "ada", "grace_minutes": 10, "week": week, "updated_at": now,
    })
    await database.work_schedules.insert_one({
        "user_id": "ben", "grace_minutes": 15, "week": week, "updated_at": now,
    })
    await database.attendance.insert_many([
        {
            "record_id": "att_ada", "user_id": "ada", "date": DAY.isoformat(),
            "check_in": _at(9, 1), "check_out": None, "late_by_minutes": 0, "status": "on_duty",
        },
        {
            "record_id": "att_avi", "user_id": "avi", "date": DAY.isoformat(),
            "check_in": _at(9, 0), "check_out": None, "late_by_minutes": 0, "status": "on_duty",
        },
        {
            "record_id": "att_ann", "user_id": "ann", "date": DAY.isoformat(),
            "check_in": _at(8, 50), "check_out": None, "late_by_minutes": 0, "status": "on_duty",
        },
        {
            "record_id": "att_ben", "user_id": "ben", "date": DAY.isoformat(),
            "check_in": _at(10, 5), "check_out": None, "late_by_minutes": 0, "status": "on_duty",
        },
    ])


@pytest.fixture(scope="module")
def api():
    from mongomock_motor import AsyncMongoMockClient
    import server
    server.LOCAL_STORAGE_DIR = Path("/tmp/kelasa-late-uploads")
    server.LOCAL_STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    server.db = AsyncMongoMockClient()["kelasa_late_today_test"]
    asyncio.run(_seed(server.db))
    from fastapi.testclient import TestClient
    with TestClient(server.app) as client:
        yield client


def test_one_minute_past_start_is_late_even_with_stored_grace():
    schedule = {"grace_minutes": 10, "week": {str(DAY.weekday()): {"working": True, "start": "09:00", "end": "18:00"}}}
    timing = resolve_day(DAY, schedule, None, "09:00", "18:00")
    assert late_minutes(ist("09:01"), DAY, timing, "Asia/Kolkata") == 1
    schedule["grace_minutes"] = 15
    timing = resolve_day(DAY, schedule, None, "08:00", "17:00")
    assert late_minutes(ist("09:01"), DAY, timing, "Asia/Kolkata") == 1
    shift = resolve_day(DAY, None, None, "09:00", "18:00")
    assert late_minutes(ist("09:01"), DAY, shift, "Asia/Kolkata") == 1
    assert late_by(1) == 1 and is_late(1, True)


def test_on_time_checkin_is_not_late():
    schedule = {"grace_minutes": 10, "week": {str(DAY.weekday()): {"working": True, "start": "09:00", "end": "18:00"}}}
    timing = resolve_day(DAY, schedule, None, "09:00", "18:00")
    assert late_minutes(ist("09:00"), DAY, timing, "Asia/Kolkata") == 0
    assert late_minutes(ist("08:59"), DAY, timing, "Asia/Kolkata") == 0
    shift = resolve_day(DAY, None, None, "09:00", "18:00")
    assert late_minutes(ist("09:00"), DAY, shift, "Asia/Kolkata") == 0
    assert late_by(0) == 0 and not is_late(0, True)


def test_compute_late_minutes_ignores_legacy_grace(api):
    import server
    user = {"shift_start": "09:00", "timezone": "Asia/Kolkata"}
    assert server.compute_late_minutes(_at(9, 1), user) == 1
    assert server.compute_late_minutes(_at(9, 0), user) == 0
    assert server.compute_late_minutes(_at(8, 50), user) == 0


def _assert_public(row):
    assert set(row) <= {"name", "branch", "check_in", "late_minutes", "scheduled_start"}
    assert not (SENSITIVE & set(row))
    assert "email" not in row and "phone" not in row


def test_employee_late_today_is_same_branch_only(api):
    res = api.get("/api/late-today", headers=_headers("tok_emp"))
    assert res.status_code == 200, res.text
    body = res.json()
    names = [row["name"] for row in body["people"]]
    assert names == ["Ada Alpha"]
    assert body["people"][0]["late_minutes"] == 1
    assert body["people"][0]["branch"] == "LateAlpha"
    assert body["people"][0]["scheduled_start"] == "09:00"
    assert body["people"][0]["check_in"]
    for row in body["people"]:
        _assert_public(row)
    assert [group["branch"] for group in body["branches"]] == ["LateAlpha"]
    beta = api.get("/api/late-today", headers=_headers("tok_ben"))
    assert [row["name"] for row in beta.json()["people"]] == ["Ben Beta"]
    assert beta.json()["people"][0]["late_minutes"] == 65
    for row in beta.json()["people"]:
        _assert_public(row)
        assert row["branch"] == "LateBeta"


def test_sub_admin_sees_scoped_branches_and_admin_sees_all(api):
    sam = api.get("/api/late-today", headers=_headers("tok_sam"))
    assert sam.status_code == 200, sam.text
    assert [row["name"] for row in sam.json()["people"]] == ["Ada Alpha"]
    assert all(row["branch"] == "LateAlpha" for row in sam.json()["people"])
    sid = api.get("/api/late-today", headers=_headers("tok_sid")).json()
    assert [row["name"] for row in sid["people"]] == ["Ben Beta"]
    admin = api.get("/api/late-today", headers=_headers("tok_amy")).json()
    names = [row["name"] for row in admin["people"]]
    assert names == ["Ben Beta", "Ada Alpha"]
    assert admin["people"][0]["late_minutes"] == 65
    assert admin["people"][1]["late_minutes"] == 1
    assert {row["branch"] for row in admin["people"]} == {"LateAlpha", "LateBeta"}
    for row in admin["people"]:
        _assert_public(row)
    assert api.get("/api/late-today").status_code == 401


def test_late_today_kpi_matches_live_zero_grace_when_stored_late_is_zero(api):
    """Punches saved under the old grace still have late_by_minutes 0.
    The Overview KPI must recompute lateness the same way as Late arrivals."""
    stats = api.get("/api/admin/stats", headers=_headers("tok_amy"))
    digest = api.get("/api/admin/morning-digest", headers=_headers("tok_amy"))
    late = api.get("/api/late-today", headers=_headers("tok_amy"))
    assert stats.status_code == 200, stats.text
    assert digest.status_code == 200, digest.text
    assert late.status_code == 200, late.text
    digest_names = [row["name"] for row in digest.json()["late"]]
    late_names = [row["name"] for row in late.json()["people"]]
    assert digest_names == ["Ben Beta", "Ada Alpha"]
    assert late_names == ["Ben Beta", "Ada Alpha"]
    assert stats.json()["late_today"] == 2
    assert stats.json()["late_today"] == len(digest.json()["late"]) == len(late.json()["people"])
    stored = api.get("/api/admin/attendance", params={"date": DAY.isoformat()}, headers=_headers("tok_amy"))
    assert stored.status_code == 200, stored.text
    by_user = {row["user_id"]: row for row in stored.json().get("records") or []}
    assert by_user["ada"]["late_by_minutes"] == 0
    assert by_user["ben"]["late_by_minutes"] == 0


def test_morning_digest_includes_managers_and_unassigned_to_match_kpis(api):
    digest = api.get("/api/admin/morning-digest", headers=_headers("tok_amy")).json()
    stats = api.get("/api/admin/stats", headers=_headers("tok_amy")).json()
    branches = {row["branch"]: row for row in digest["branches"]}
    assert "Unassigned" in branches
    assert branches["Unassigned"]["headcount"] >= 1  # Amy Admin has no site
    assert digest["totals"]["headcount"] == sum(row["headcount"] for row in digest["branches"])
    assert digest["totals"]["checked_in"] == sum(row["checked_in"] for row in digest["branches"])
    assert stats["total_employees"] == digest["totals"]["headcount"]
    assert stats["today_checkins"] == digest["totals"]["checked_in"]
    # Managers are part of headcount: 5 employees + 2 sub-admins + 1 admin.
    assert stats["total_employees"] == 8
    assert stats["today_checkins"] == 4
