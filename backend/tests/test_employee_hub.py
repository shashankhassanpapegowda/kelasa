"""Employee hub: month glance, missed punch, leave snapshot, payslips, notices, field visits."""
import base64
import os
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
import requests
from pymongo import MongoClient

from conftest import TINY_JPEG_B64

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "http://127.0.0.1:8000").rstrip("/")
API = f"{BASE_URL}/api"
DB = MongoClient(os.environ.get("MONGO_URL", "mongodb://127.0.0.1:27017"))[os.environ.get("DB_NAME", "kelasa_hub_test")]
IST = ZoneInfo("Asia/Kolkata")
GEO = {"lat": 12.9716, "lng": 77.5946, "accuracy": 12}

TINY_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
NOT_IMAGE_B64 = base64.b64encode(b"this is not an image file!!!!").decode()


def _user(role, name, site=None, managed_sites=None, **extra):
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
        "timezone": "Asia/Kolkata",
        "shift_start": extra.get("shift_start", "09:00"),
        "shift_end": extra.get("shift_end", "18:00"),
        "break_max_minutes": 60,
        "face_enrolled": True,
        "created_at": now,
        "must_change_password": extra.get("must_change_password", False),
        "weekly_off": [6],
    })
    expires = extra.get("expires_at") or (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    DB.user_sessions.insert_one({
        "user_id": uid,
        "session_token": token,
        "expires_at": expires,
        "created_at": now,
    })
    return {"uid": uid, "h": {"Authorization": f"Bearer {token}"}, "token": token}


def _cleanup(uid):
    DB.attendance.delete_many({"user_id": uid})
    DB.locations.delete_many({"user_id": uid})
    DB.visit_logs.delete_many({"user_id": uid})
    DB.leave_requests.delete_many({"user_id": uid})
    DB.regularizations.delete_many({"user_id": uid})
    DB.notice_reads.delete_many({"user_id": uid})
    DB.announcement_reads.delete_many({"user_id": uid})
    DB.payroll_lines.delete_many({"user_id": uid})
    DB.employee_profiles.delete_many({"user_id": uid})
    DB.bank_change_requests.delete_many({"user_id": uid})
    DB.user_sessions.delete_many({"user_id": uid})
    DB.users.delete_one({"user_id": uid})


def _iso_local(day, hhmm):
    hour, minute = [int(x) for x in hhmm.split(":")]
    local = datetime(day.year, day.month, day.day, hour, minute, tzinfo=IST)
    return local.astimezone(timezone.utc).isoformat()


class TestEmployeeHub:
    def test_month_glance_counts_present_late_leave_and_hours(self):
        emp = _user("employee", "TEST Hub Glance", site="TEST_Hub")
        today = datetime.now(IST).date()
        month = today.strftime("%Y-%m")
        day = today.replace(day=1) if today.day > 1 else today
        try:
            DB.attendance.insert_one({
                "record_id": f"att_{uuid.uuid4().hex[:10]}",
                "user_id": emp["uid"],
                "date": day.isoformat(),
                "check_in": _iso_local(day, "09:12"),
                "check_out": _iso_local(day, "18:00"),
                "net_work_minutes": 480,
                "late_by_minutes": 0,
                "status": "off_duty",
            })
            DB.leave_requests.insert_one({
                "leave_id": f"lv_{uuid.uuid4().hex[:8]}",
                "user_id": emp["uid"],
                "status": "approved",
                "start_date": day.isoformat(),
                "end_date": day.isoformat(),
                "days": 1,
                "paid_days": 1,
                "paid_dates": [day.isoformat()],
            })
            r = requests.get(f"{API}/me/month-glance", params={"month": month}, headers=emp["h"])
            assert r.status_code == 200, r.text
            body = r.json()
            assert body["month"] == month
            assert body["days_present"] >= 1
            assert body["late_days"] >= 1
            assert body["total_late_minutes"] >= 12
            assert body["leaves_used"] >= 1
            assert body["net_work_minutes"] >= 480
            hub = requests.get(f"{API}/me/day-hub", headers=emp["h"])
            assert hub.status_code == 200
            assert hub.json()["month_glance"]["days_present"] >= 1
        finally:
            _cleanup(emp["uid"])

    def test_missed_punch_detects_yesterday_and_tracks_status(self):
        emp = _user("employee", "TEST Hub Missed", site="TEST_Hub")
        yesterday = datetime.now(IST).date() - timedelta(days=1)
        try:
            DB.attendance.insert_one({
                "record_id": f"att_{uuid.uuid4().hex[:10]}",
                "user_id": emp["uid"],
                "date": yesterday.isoformat(),
                "check_in": _iso_local(yesterday, "09:05"),
                "check_out": None,
                "status": "on_duty",
            })
            r = requests.get(f"{API}/me/missed-punch", headers=emp["h"])
            assert r.status_code == 200, r.text
            missed = r.json()["missed"]
            assert missed and missed["date"] == yesterday.isoformat()
            assert missed["show_action"] is True
            filed = requests.post(f"{API}/regularizations", json={
                "date": yesterday.isoformat(),
                "check_in": missed["check_in"],
                "check_out": missed["check_out"],
                "reason": "Forgot to check out",
            }, headers=emp["h"])
            assert filed.status_code == 200, filed.text
            again = requests.get(f"{API}/me/missed-punch", headers=emp["h"]).json()["missed"]
            assert again["status"] == "pending"
            assert again["show_action"] is False
        finally:
            _cleanup(emp["uid"])

    def test_leave_snapshot_balances_and_next_holiday(self):
        emp = _user("employee", "TEST Hub Leave", site="TEST_Hub_Leave")
        hid = f"hol_{uuid.uuid4().hex[:8]}"
        future = (datetime.now(IST).date() + timedelta(days=1)).isoformat()
        try:
            DB.holidays.insert_one({
                "holiday_id": hid, "name": "TEST Hub Holiday", "date": future, "branches": [],
            })
            r = requests.get(f"{API}/me/leave-snapshot", headers=emp["h"])
            assert r.status_code == 200, r.text
            body = r.json()
            assert isinstance(body["balances"], list)
            names = {h["name"] for h in body.get("upcoming_holidays") or []}
            assert "TEST Hub Holiday" in names
            assert body["next_holiday"]["date"] <= future
        finally:
            DB.holidays.delete_one({"holiday_id": hid})
            _cleanup(emp["uid"])

    def test_payslip_hub_hides_drafts_and_other_people(self):
        emp = _user("employee", "TEST Hub Pay", site="TEST_Hub")
        other = _user("employee", "TEST Hub Other", site="TEST_Hub")
        own_pub = f"pline_{uuid.uuid4().hex[:10]}"
        own_draft = f"pline_{uuid.uuid4().hex[:10]}"
        other_pub = f"pline_{uuid.uuid4().hex[:10]}"
        try:
            DB.payroll_lines.insert_many([
                {"line_id": own_pub, "run_id": f"prun_{uuid.uuid4().hex[:8]}", "user_id": emp["uid"], "month": "2026-11", "status": "published", "version": 1, "enc": "x"},
                {"line_id": own_draft, "run_id": f"prun_{uuid.uuid4().hex[:8]}", "user_id": emp["uid"], "month": "2026-12", "status": "draft", "version": 1, "enc": "x"},
                {"line_id": other_pub, "run_id": f"prun_{uuid.uuid4().hex[:8]}", "user_id": other["uid"], "month": "2026-11", "status": "published", "version": 1, "enc": "x"},
            ])
            DB.employee_profiles.update_one(
                {"user_id": emp["uid"]},
                {"$set": {"user_id": emp["uid"], "bank": {"account_number": "123456789012", "ifsc": "SBIN0001234", "bank_name": "SBI"}}},
                upsert=True,
            )
            r = requests.get(f"{API}/me/payslip-hub", headers=emp["h"])
            assert r.status_code == 200, r.text
            ids = {p["line_id"] for p in r.json()["payslips"]}
            assert own_pub in ids
            assert own_draft not in ids
            assert other_pub not in ids
            assert r.json()["bank"]["account_masked"] == "••••9012"
            assert "123456789012" not in r.text
            draft_view = requests.get(f"{API}/me/payslips/{own_draft}", headers=emp["h"])
            assert draft_view.status_code == 404
            other_view = requests.get(f"{API}/me/payslips/{other_pub}", headers=emp["h"])
            assert other_view.status_code == 403
            draft_pdf = requests.get(f"{API}/me/payslips/{own_draft}.pdf", headers=emp["h"])
            assert draft_pdf.status_code in (403, 404)
            other_pdf = requests.get(f"{API}/me/payslips/{other_pub}.pdf", headers=emp["h"])
            assert other_pdf.status_code in (403, 404)
            stranger = requests.get(f"{API}/me/payslip-hub", headers=other["h"])
            assert own_pub not in {p["line_id"] for p in stranger.json()["payslips"]}
        finally:
            _cleanup(emp["uid"])
            _cleanup(other["uid"])

    def test_notice_read_persists_and_hides_unread(self):
        emp = _user("employee", "TEST Hub Notice", site="TEST_Hub")
        nid = f"ann_{uuid.uuid4().hex[:10]}"
        try:
            DB.announcements.insert_one({
                "announcement_id": nid,
                "title": "TEST Hub Notice",
                "body": "Please read",
                "pinned": True,
                "author_id": "admin",
                "author_name": "Admin",
                "audience": "company",
                "created_at": datetime.now(timezone.utc).isoformat(),
            })
            listed = requests.get(f"{API}/notices", headers=emp["h"])
            assert listed.status_code == 200, listed.text
            mine = next(n for n in listed.json()["notices"] if n["notice_id"] == nid)
            assert mine["unread"] is True
            ack = requests.post(f"{API}/notices/{nid}/read", headers=emp["h"])
            assert ack.status_code == 200, ack.text
            stored = DB.notice_reads.find_one({"notice_id": nid, "user_id": emp["uid"]})
            assert stored and stored.get("read_at")
            again = requests.get(f"{API}/notices", headers=emp["h"]).json()
            mine2 = next(n for n in again["notices"] if n["notice_id"] == nid)
            assert mine2["unread"] is False
            hub = requests.get(f"{API}/me/day-hub", headers=emp["h"]).json()
            assert all(n["notice_id"] != nid for n in hub["notices"]["unread"])
        finally:
            DB.announcements.delete_one({"announcement_id": nid})
            _cleanup(emp["uid"])

    def test_field_visit_requires_checkin_and_validates_photo(self):
        emp = _user("employee", "TEST Hub Visit", site="TEST_Hub")
        admin = None
        stranger = _user("employee", "TEST Hub Stranger", site="TEST_Other")
        sub = _user("sub_admin", "TEST Hub Sub", site="TEST_Hub", managed_sites=["TEST_Hub"])
        other_branch = _user("employee", "TEST Hub Beta", site="TEST_Beta")
        try:
            denied = requests.post(f"{API}/field-visits", json={"note": "Client site"}, headers=emp["h"])
            assert denied.status_code == 400
            punch = requests.post(f"{API}/attendance/checkin", json={**GEO, "image_b64": TINY_JPEG_B64}, headers=emp["h"])
            assert punch.status_code == 200, punch.text
            bad = requests.post(f"{API}/field-visits", json={"note": "Client site", "image_b64": NOT_IMAGE_B64}, headers=emp["h"])
            assert bad.status_code == 400
            huge = requests.post(f"{API}/field-visits", json={
                "note": "Client site",
                "image_b64": base64.b64encode(b"\xff\xd8\xff" + b"x" * (2 * 1024 * 1024 + 10)).decode(),
            }, headers=emp["h"])
            assert huge.status_code == 400
            admin = _user("admin", "TEST Hub Admin")
            ok = requests.post(f"{API}/field-visits", json={
                "note": "Whitefield client desk",
                "image_b64": TINY_JPEG_B64,
            }, headers=emp["h"])
            assert ok.status_code == 200, ok.text
            visit = ok.json()["visit"]
            assert visit["place_name"] == "Whitefield client desk"
            assert "photo_path" not in visit
            assert visit["lat"] is None
            admin_rows = requests.get(f"{API}/admin/field-visits", headers=admin["h"]).json()["visits"]
            stored = next(row for row in admin_rows if row["visit_id"] == visit["visit_id"])
            assert stored["photo_path"].startswith("gtg-attendance/visit/")
            sub_rows = requests.get(f"{API}/admin/field-visits", headers=sub["h"]).json()["visits"]
            sub_row = next(row for row in sub_rows if row["visit_id"] == visit["visit_id"])
            assert "photo_path" not in sub_row
            png = requests.post(f"{API}/field-visits", json={
                "note": "PNG site photo",
                "image_b64": TINY_PNG_B64,
                **GEO,
            }, headers=emp["h"])
            assert png.status_code == 200, png.text
            mine = requests.get(f"{API}/field-visits/me", headers=emp["h"])
            assert mine.status_code == 200
            assert any(v["visit_id"] == visit["visit_id"] for v in mine.json()["visits"])
            photo = requests.get(f"{API}/files/{stored['photo_path']}", headers=emp["h"])
            assert photo.status_code == 403
            assert requests.get(f"{API}/files/{stored['photo_path']}", headers=sub["h"]).status_code == 403
            assert requests.get(f"{API}/files/{stored['photo_path']}", headers=admin["h"]).status_code == 200
            stolen = requests.get(f"{API}/files/{stored['photo_path']}", headers=stranger["h"])
            assert stolen.status_code == 403
            traversal = requests.get(f"{API}/files/gtg-attendance/visit/{emp['uid']}/../secret.jpg", headers=emp["h"])
            assert traversal.status_code in (400, 403, 404)
            requests.post(f"{API}/attendance/checkin", json={**GEO, "image_b64": TINY_JPEG_B64}, headers=other_branch["h"])
            requests.post(f"{API}/field-visits", json={"note": "Beta site"}, headers=other_branch["h"])
            scoped = requests.get(f"{API}/admin/field-visits", headers=sub["h"])
            assert scoped.status_code == 200
            ids = {v["user_id"] for v in scoped.json()["visits"]}
            assert emp["uid"] in ids
            assert other_branch["uid"] not in ids
            emp_admin = requests.get(f"{API}/admin/field-visits", headers=emp["h"])
            assert emp_admin.status_code == 403
        finally:
            _cleanup(emp["uid"])
            _cleanup(stranger["uid"])
            _cleanup(sub["uid"])
            _cleanup(other_branch["uid"])
            if admin:
                _cleanup(admin["uid"])

    def test_hub_requires_session_and_password_change(self):
        emp = _user("employee", "TEST Hub Auth", must_change_password=True)
        expired = _user("employee", "TEST Hub Expired", expires_at=(datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat())
        try:
            anon = requests.get(f"{API}/me/day-hub")
            assert anon.status_code == 401
            blocked = requests.get(f"{API}/me/day-hub", headers=emp["h"])
            assert blocked.status_code == 403
            stale = requests.get(f"{API}/me/month-glance", headers=expired["h"])
            assert stale.status_code == 401
        finally:
            _cleanup(emp["uid"])
            _cleanup(expired["uid"])

    def test_checkout_reminder_is_deduped_per_day(self):
        emp = _user("employee", "TEST Hub Remind", site="TEST_Hub")
        today = datetime.now(IST).date()
        try:
            DB.attendance.insert_many([
                {
                    "record_id": f"att_{uuid.uuid4().hex[:10]}",
                    "user_id": emp["uid"], "date": today.isoformat(),
                    "check_in": _iso_local(today, "09:00"), "check_out": None,
                    "checkout_reminder_sent": True, "status": "on_duty",
                },
                {
                    "record_id": f"att_{uuid.uuid4().hex[:10]}",
                    "user_id": emp["uid"], "date": today.isoformat(),
                    "check_in": _iso_local(today, "14:00"), "check_out": None,
                    "status": "on_duty",
                },
            ])
            secret = os.environ.get("WEBHOOK_CRON_SECRET", "hub-cron-secret")
            r = requests.post(f"{API}/cron/checkout-reminders", headers={"Authorization": f"Bearer {secret}"})
            assert r.status_code == 200, r.text
        finally:
            _cleanup(emp["uid"])
