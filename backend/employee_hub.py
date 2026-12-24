"""Employee self-service hub for Kelasa.

Month glance, missed-punch detection, leave snapshot, published payslips,
notice read receipts, and quick field-visit logs. Routes are mounted on the
existing `/api` router so session checks stay the same as the rest of the app.
"""
from __future__ import annotations

import base64
import binascii
import logging
import uuid
from datetime import date as ddate, datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

from payroll_auth import require_own_payslip_access
from payroll_calc import mask_account
from staff_rules import CORRECTION_WINDOW_DAYS, announcement_visible, select_announcements
from work_timing import late_minutes

logger = logging.getLogger(__name__)

D: dict = {}
DEFAULT_TZ = "Asia/Kolkata"
MAX_VISIT_PHOTO_BYTES = 2 * 1024 * 1024
NOTE_MAX = 160
JPEG_MAGIC = b"\xff\xd8\xff"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


class FieldVisitIn(BaseModel):
    note: str = Field(..., min_length=1, max_length=NOTE_MAX)
    image_b64: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    accuracy: Optional[float] = None


def configure(deps: dict):
    D.update(deps)
    router = deps["router"]
    user_dep = Depends(deps["get_current_user"])
    manager_dep = Depends(deps["require_manager"])

    @router.get("/me/day-hub")
    async def day_hub(user: dict = user_dep):
        return await build_day_hub(user)

    @router.get("/me/month-glance")
    async def month_glance(user: dict = user_dep, month: Optional[str] = None):
        return await month_glance_for(user, month)

    @router.get("/me/missed-punch")
    async def missed_punch(user: dict = user_dep):
        return {"missed": await missed_punch_for(user)}

    @router.get("/me/leave-snapshot")
    async def leave_snapshot(user: dict = user_dep):
        return await leave_snapshot_for(user)

    @router.get("/me/payslip-hub")
    async def payslip_hub(user: dict = user_dep):
        return await payslip_hub_for(user)

    @router.get("/notices")
    async def list_notices(user: dict = user_dep, limit: int = 20):
        return await notices_for(user, limit)

    @router.post("/notices/{notice_id}/read")
    async def read_notice(notice_id: str, user: dict = user_dep):
        return await mark_notice_read(user, notice_id)

    @router.post("/field-visits")
    async def create_field_visit(payload: FieldVisitIn, user: dict = user_dep):
        return await log_field_visit(user, payload)

    @router.get("/field-visits/me")
    async def my_field_visits(user: dict = user_dep, date: Optional[str] = None):
        day = _parse_day(date) if date else D["user_local_today"](user)
        return {"date": day, "visits": await visits_for_user(user["user_id"], day)}

    @router.get("/admin/field-visits")
    async def admin_field_visits(
        user: dict = manager_dep,
        date: Optional[str] = None,
        branch: Optional[str] = None,
        user_id: Optional[str] = None,
    ):
        return await manager_field_visits(user, date, branch, user_id)


async def ensure_indexes():
    database = db()
    await database.notice_reads.create_index([("notice_id", 1), ("user_id", 1)], unique=True)
    await database.notice_reads.create_index("user_id")
    await database.visit_logs.create_index([("user_id", 1), ("date", -1)])


def db():
    try:
        import server
        if getattr(server, "db", None) is not None:
            return server.db
    except Exception:
        pass
    return D["db"]


def now_utc() -> datetime:
    return D["now_utc"]()


def _parse_day(value: str) -> str:
    try:
        return ddate.fromisoformat(value).isoformat()
    except ValueError:
        raise HTTPException(status_code=400, detail="Use a YYYY-MM-DD date") from None


def _month_key(user: dict, month: Optional[str]) -> str:
    if month:
        if len(month) != 7 or month[4] != "-":
            raise HTTPException(status_code=400, detail="month must be YYYY-MM")
        try:
            ddate.fromisoformat(f"{month}-01")
        except ValueError:
            raise HTTPException(status_code=400, detail="month must be YYYY-MM") from None
        return month
    today = D["user_local_today"](user)
    return today[:7]


def sniff_image(data: bytes) -> Optional[tuple[str, str]]:
    if data.startswith(JPEG_MAGIC):
        return "jpg", "image/jpeg"
    if data.startswith(PNG_MAGIC):
        return "png", "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", "image/webp"
    return None


def decode_visit_image(image_b64: Optional[str]) -> Optional[tuple[bytes, str, str]]:
    """Return (bytes, extension, content_type) for a real JPG/PNG/WebP, or None."""
    if image_b64 is None or not str(image_b64).strip():
        return None
    raw = str(image_b64).split(",", 1)[-1].strip()
    if len(raw) < 24:
        raise HTTPException(status_code=400, detail="Photo could not be read")
    try:
        data = base64.b64decode(raw, validate=False)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=400, detail="Photo could not be read") from None
    if not data:
        raise HTTPException(status_code=400, detail="Photo could not be read")
    if len(data) > MAX_VISIT_PHOTO_BYTES:
        raise HTTPException(status_code=400, detail="Photo is too large")
    kind = sniff_image(data)
    if not kind:
        raise HTTPException(status_code=400, detail="Use a JPG, PNG, or WebP photo")
    return data, kind[0], kind[1]


def store_visit_image(user_id: str, image_b64: Optional[str]) -> Optional[str]:
    decoded = decode_visit_image(image_b64)
    if not decoded:
        return None
    data, ext, content_type = decoded
    path = f"{D['APP_NAME']}/visit/{user_id}/{uuid.uuid4().hex}.{ext}"
    D["put_object"](path, data, content_type)
    return path


def mask_bank_account(number: Optional[str]) -> str:
    digits = "".join(ch for ch in str(number or "") if ch.isdigit())
    if not digits:
        return ""
    tail = digits[-4:]
    return f"••••{tail}"


def public_visit(doc: dict) -> dict:
    return {
        "visit_id": doc.get("visit_id"),
        "user_id": doc.get("user_id"),
        "date": doc.get("date"),
        "place_name": doc.get("place_name") or "",
        "purpose": doc.get("purpose") or "other",
        "purpose_text": doc.get("purpose_text") or "",
        "note": doc.get("note") or "",
        "lat": doc.get("lat"),
        "lng": doc.get("lng"),
        "accuracy": doc.get("accuracy"),
        "photo_path": doc.get("photo_path"),
        "visited_at": doc.get("visited_at"),
        "record_id": doc.get("record_id"),
        "quick": bool(doc.get("quick")),
    }


async def build_day_hub(user: dict) -> dict:
    month = await month_glance_for(user, None)
    missed = await missed_punch_for(user)
    leave = await leave_snapshot_for(user)
    notices = await notices_for(user, 20)
    today = D["user_local_today"](user)
    visits = await visits_for_user(user["user_id"], today)
    unread = [n for n in notices["notices"] if n.get("unread")]
    return {
        "month_glance": month,
        "missed_punch": missed,
        "leave": leave,
        "notices": {
            "unread": unread,
            "unread_count": notices["unread_count"],
            "items": notices["notices"],
        },
        "field_visits": visits,
        "today": today,
    }


async def month_glance_for(user: dict, month: Optional[str]) -> dict:
    key = _month_key(user, month)
    start, end = f"{key}-01", _month_end(key)
    recs = await db().attendance.find(
        {"user_id": user["user_id"], "date": {"$gte": start, "$lte": end}, "superseded_by": {"$exists": False}},
        {"_id": 0},
    ).sort("check_in", 1).to_list(400)
    first_by_day: dict = {}
    minutes = 0
    for rec in recs:
        if rec.get("superseded_by"):
            continue
        minutes += int(rec.get("net_work_minutes") or rec.get("duration_minutes") or 0)
        day = rec.get("date")
        if not day or not rec.get("check_in"):
            continue
        prev = first_by_day.get(day)
        if prev is None or rec["check_in"] < prev["check_in"]:
            first_by_day[day] = rec
    late_days = 0
    late_mins = 0
    dates = [ddate.fromisoformat(day) for day in first_by_day]
    resolve = await D["load_resolution"]({user["user_id"]: user}, [d.isoformat() for d in dates])
    tz = user.get("timezone") or DEFAULT_TZ
    for day, rec in first_by_day.items():
        timing = resolve(user["user_id"], ddate.fromisoformat(day))
        late = await _live_late_minutes(user, rec, timing, tz)
        if late and late > 0:
            late_days += 1
            late_mins += int(late)
    leaves_used = await _leaves_used(user["user_id"], key)
    hours = round(minutes / 60.0, 2)
    return {
        "month": key,
        "days_present": len(first_by_day),
        "late_days": late_days,
        "total_late_minutes": late_mins,
        "leaves_used": leaves_used,
        "total_hours_worked": hours,
        "net_work_minutes": minutes,
    }


def _month_end(month: str) -> str:
    year, mon = int(month[:4]), int(month[5:7])
    if mon == 12:
        nxt = ddate(year + 1, 1, 1)
    else:
        nxt = ddate(year, mon + 1, 1)
    return (nxt - timedelta(days=1)).isoformat()


async def _live_late_minutes(user: dict, rec: dict, timing, tz: str) -> Optional[int]:
    if not rec.get("check_in"):
        return None
    day = ddate.fromisoformat(rec.get("date") or D["user_local_today"](user))
    if timing.uses_schedule:
        return late_minutes(D["parse_iso"](rec["check_in"]), day, timing, tz)
    if user.get("shift_start"):
        return D["compute_late_minutes"](rec["check_in"], user)
    return None


async def _leaves_used(user_id: str, month: str) -> float:
    reqs = await db().leave_requests.find(
        {"user_id": user_id, "status": "approved"}, {"_id": 0}
    ).to_list(500)
    used = 0.0
    for req in reqs:
        dates = req.get("paid_dates") or req.get("dates") or []
        if dates:
            used += sum(1 for raw in dates if str(raw)[:7] == month)
            continue
        start, end = req.get("start_date") or "", req.get("end_date") or ""
        if start[:7] == month or end[:7] == month:
            used += float(req.get("paid_days") if req.get("paid_days") is not None else req.get("days") or 0)
    return round(used, 1)


async def missed_punch_for(user: dict) -> Optional[dict]:
    today = ddate.fromisoformat(D["user_local_today"](user))
    start = (today - timedelta(days=CORRECTION_WINDOW_DAYS)).isoformat()
    yesterday = (today - timedelta(days=1)).isoformat()
    recs = await db().attendance.find(
        {"user_id": user["user_id"], "date": {"$gte": start, "$lt": today.isoformat()}},
        {"_id": 0},
    ).sort("date", -1).to_list(200)
    by_day: dict = {}
    for rec in recs:
        if rec.get("superseded_by") or rec.get("regularized"):
            continue
        by_day.setdefault(rec["date"], []).append(rec)
    chosen = None
    for day in sorted(by_day, reverse=True):
        sessions = by_day[day]
        missed = False
        check_in = None
        for rec in sessions:
            if not rec.get("check_in"):
                continue
            check_in = check_in or rec["check_in"]
            if rec.get("check_out") is None:
                missed = True
            reason = str(rec.get("auto_close_reason") or "")
            if rec.get("auto_closed") and "missed checkout" in reason.lower():
                missed = True
        if missed:
            chosen = {"date": day, "check_in": check_in, "sessions": sessions}
            break
    if not chosen:
        return None
    tz = user.get("timezone") or DEFAULT_TZ
    cin_local = D["to_local"](chosen["check_in"], tz).strftime("%H:%M") if chosen.get("check_in") else (user.get("shift_start") or "09:00")
    cout_local = user.get("shift_end") or "18:00"
    timing = await D["timing_for_user"](user, ddate.fromisoformat(chosen["date"]))
    if timing.uses_schedule and timing.working:
        if timing.start:
            # keep actual check-in; suggest scheduled end when we have one
            pass
        if timing.end:
            cout_local = timing.end
    reg = await db().regularizations.find_one(
        {"user_id": user["user_id"], "date": chosen["date"], "status": {"$in": ["pending", "approved", "rejected"]}},
        {"_id": 0},
        sort=[("created_at", -1)],
    )
    status = (reg or {}).get("status")
    show_action = status not in ("pending", "approved")
    return {
        "date": chosen["date"],
        "yesterday": chosen["date"] == yesterday,
        "check_in": cin_local,
        "check_out": cout_local,
        "reason": "Forgot to check out",
        "status": status,
        "request_id": (reg or {}).get("request_id"),
        "manager_note": (reg or {}).get("manager_note"),
        "show_action": show_action,
        "show_banner": status != "approved",
    }


async def leave_snapshot_for(user: dict) -> dict:
    today = D["user_local_today"](user)
    year = int(today[:4])
    types = await db().leave_types.find({"active": True, "code": "LV"}, {"_id": 0}).to_list(5)
    if not types:
        types = await db().leave_types.find({"active": True, "requestable": {"$ne": False}}, {"_id": 0}).to_list(20)
    balances = await D["leave_balances_for"](user["user_id"], year, types, month=today[:7])
    query = {"date": {"$gte": today}}
    if user.get("role") not in ("admin", "sub_admin"):
        query.update(D["holiday_scope"](user.get("site")))
    holidays = await db().holidays.find(query, {"_id": 0}).sort("date", 1).to_list(20)
    nxt = holidays[0] if holidays else None
    return {
        "balances": balances,
        "next_holiday": None if not nxt else {
            "holiday_id": nxt.get("holiday_id"),
            "name": nxt.get("name"),
            "date": nxt.get("date"),
            "branches": nxt.get("branches") or [],
        },
        "upcoming_holidays": [
            {"holiday_id": h.get("holiday_id"), "name": h.get("name"), "date": h.get("date")}
            for h in holidays[:6]
        ],
    }


async def payslip_hub_for(user: dict) -> dict:
    require_own_payslip_access(user)
    docs = await db().payroll_lines.find(
        {"user_id": user["user_id"], "status": "published"},
        {"_id": 0, "enc": 0},
    ).sort([("month", -1), ("version", -1)]).to_list(200)
    payslips = [{
        "line_id": doc.get("line_id"),
        "month": doc.get("month"),
        "version": doc.get("version"),
        "superseded": bool(doc.get("superseded")),
        "imported": bool(doc.get("imported")),
        "status": "published",
    } for doc in docs]
    profile = await db().employee_profiles.find_one({"user_id": user["user_id"]}, {"_id": 0}) or {}
    bank = profile.get("bank") or {}
    pending = await db().bank_change_requests.find_one(
        {"user_id": user["user_id"], "status": "pending"}, {"_id": 0, "account_number": 1, "ifsc": 1, "bank_name": 1, "status": 1},
    )
    number = bank.get("account_number")
    status = "saved" if number else ("pending" if pending else "missing")
    return {
        "payslips": payslips,
        "bank": {
            "status": status,
            "account_masked": mask_bank_account(number) if number else "",
            "account_masked_payroll": mask_account(number) if number else "",
            "bank_name": bank.get("bank_name") or "",
            "ifsc": bank.get("ifsc") or "",
            "pending": bool(pending),
            "pending_masked": mask_bank_account((pending or {}).get("account_number")) if pending else "",
        },
    }


async def notices_for(user: dict, limit: int) -> dict:
    docs = await db().announcements.find({}, {"_id": 0}).to_list(500)
    visible = select_announcements(docs, user, 100)
    ids = [row.get("announcement_id") for row in visible if row.get("announcement_id")]
    read_at = {}
    if ids:
        for rec in await db().notice_reads.find(
            {"user_id": user["user_id"], "notice_id": {"$in": ids}},
            {"_id": 0, "notice_id": 1, "read_at": 1},
        ).to_list(len(ids)):
            read_at[rec["notice_id"]] = rec.get("read_at")
        for rec in await db().announcement_reads.find(
            {"user_id": user["user_id"], "announcement_id": {"$in": ids}},
            {"_id": 0, "announcement_id": 1, "read_at": 1},
        ).to_list(len(ids)):
            read_at.setdefault(rec["announcement_id"], rec.get("read_at"))
    items = []
    for row in visible:
        nid = row.get("announcement_id")
        stamped = read_at.get(nid)
        items.append({
            "notice_id": nid,
            "announcement_id": nid,
            "title": row.get("title"),
            "body": row.get("body"),
            "pinned": bool(row.get("pinned")),
            "author_name": row.get("author_name"),
            "created_at": row.get("created_at"),
            "audience": row.get("audience"),
            "branches": row.get("branches") or [],
            "read_at": stamped,
            "unread": not stamped,
        })
    try:
        cap = int(limit)
    except (TypeError, ValueError):
        cap = 20
    cap = max(1, min(cap, 100))
    unread_items = [n for n in items if n["unread"]]
    unread_items.sort(key=lambda n: n.get("created_at") or "", reverse=True)
    unread_items.sort(key=lambda n: 0 if n.get("pinned") else 1)
    return {
        "notices": items[:cap],
        "unread": unread_items,
        "unread_count": len(unread_items),
    }


async def mark_notice_read(user: dict, notice_id: str) -> dict:
    doc = await db().announcements.find_one({"announcement_id": notice_id}, {"_id": 0})
    if not doc or not announcement_visible(doc, user):
        raise HTTPException(status_code=404, detail="Not found")
    now = now_utc().isoformat()
    try:
        await db().notice_reads.insert_one({
            "notice_id": notice_id,
            "announcement_id": notice_id,
            "user_id": user["user_id"],
            "read_at": now,
        })
        read_at = now
    except DuplicateKeyError:
        existing = await db().notice_reads.find_one(
            {"notice_id": notice_id, "user_id": user["user_id"]},
            {"_id": 0, "read_at": 1},
        )
        read_at = (existing or {}).get("read_at") or now
    try:
        await db().announcement_reads.insert_one({
            "announcement_id": notice_id,
            "user_id": user["user_id"],
            "read_at": read_at,
        })
    except DuplicateKeyError:
        pass
    return {"ok": True, "notice_id": notice_id, "announcement_id": notice_id, "read_at": read_at}


async def visits_for_user(user_id: str, day: str) -> list:
    rows = await db().visit_logs.find(
        {"user_id": user_id, "date": day}, {"_id": 0}
    ).sort("visited_at", 1).to_list(200)
    return [public_visit(row) for row in rows]


async def log_field_visit(user: dict, payload: FieldVisitIn) -> dict:
    note = (payload.note or "").strip()[:NOTE_MAX]
    if len(note) < 2:
        raise HTTPException(status_code=400, detail="Write a one-line client or site note")
    lat, lng = payload.lat, payload.lng
    if (lat is None) ^ (lng is None):
        raise HTTPException(status_code=400, detail="Send both latitude and longitude, or neither")
    if lat is not None and not (-90 <= lat <= 90):
        raise HTTPException(status_code=400, detail="Latitude is out of range")
    if lng is not None and not (-180 <= lng <= 180):
        raise HTTPException(status_code=400, detail="Longitude is out of range")
    active = await db().attendance.find_one(
        {"user_id": user["user_id"], "check_out": None},
        {"_id": 0, "record_id": 1, "date": 1},
        sort=[("check_in", -1)],
    )
    if not active:
        raise HTTPException(status_code=400, detail="Check in before logging a visit")
    photo_path = store_visit_image(user["user_id"], payload.image_b64)
    visited = now_utc()
    day = D["punch_local_date"](user, visited)
    doc = {
        "visit_id": f"vis_{uuid.uuid4().hex[:12]}",
        "user_id": user["user_id"],
        "record_id": active["record_id"],
        "date": day,
        "place_name": note[:120],
        "purpose": "other",
        "purpose_text": "",
        "note": "",
        "lat": lat,
        "lng": lng,
        "accuracy": payload.accuracy,
        "photo_path": photo_path,
        "visited_at": visited.isoformat(),
        "created_at": visited.isoformat(),
        "quick": True,
    }
    await db().visit_logs.insert_one(doc)
    await D["log_activity"](user, "visit_logged", user.get("name") or user["user_id"], note)
    doc.pop("_id", None)
    return {"ok": True, "visit": public_visit(doc)}


async def manager_field_visits(user: dict, date: Optional[str], branch: Optional[str], user_id: Optional[str]) -> dict:
    day = _parse_day(date) if date else D["user_local_today"](user)
    if user_id:
        await D["ensure_in_scope"](user, user_id)
        query = {"user_id": user_id, "date": day}
    else:
        ids = await D["scoped_user_ids"](user)
        query = {"date": day, **D["user_filter"](ids)}
    rows = await db().visit_logs.find(query, {"_id": 0}).sort("visited_at", 1).to_list(2000)
    people = {}
    if rows:
        found = await db().users.find(
            {"user_id": {"$in": list({r["user_id"] for r in rows})}},
            {"_id": 0, "user_id": 1, "name": 1, "email": 1, "site": 1},
        ).to_list(1000)
        people = {p["user_id"]: p for p in found}
    visits = []
    wanted = (branch or "").strip()
    for row in rows:
        person = people.get(row["user_id"], {})
        site = person.get("site") or ""
        if wanted and site != wanted:
            continue
        if user.get("role") == "sub_admin":
            managed = set(user.get("managed_sites") or [])
            if managed and site and site not in managed and row["user_id"] != user["user_id"]:
                # scoped_user_ids already limited the query; keep the extra branch filter honest
                ids = await D["scoped_user_ids"](user)
                if ids is not None and row["user_id"] not in ids:
                    continue
        item = public_visit(row)
        item["name"] = person.get("name") or ""
        item["email"] = person.get("email") or ""
        item["site"] = site
        visits.append(item)
    return {"date": day, "visits": visits, "read_only": True}
