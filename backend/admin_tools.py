"""Admin and sub-admin console tools.

Monthly payroll prep (attendance and LOP, never salary amounts), a unified
pending-approvals inbox, punctuality trends, notice/holiday branch targeting
helpers, notice read receipts, and the incomplete-profile checklist.

Salary figures stay on the existing payroll routes, which refuse sub-admins.
Every route here uses the same session check as the rest of Kelasa.
"""
from __future__ import annotations

import csv
import io
import logging
from datetime import date, datetime, timedelta
from typing import List, Literal, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from csv_safe import csv_safe_row
from payroll_calc import D, days_in_month
from payroll_ndp import days_paid
from punch_photos import insightface_embedding
from staff_rules import announcement_visible, normalize_announcement
from work_timing import late_minutes, resolve_day

logger = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")
STAFF_ROLES = ("employee", "sub_admin")
SALARY_KEYS = {
    "salary", "ctc", "gross", "net", "basic", "hra", "amount", "payroll",
    "payslip", "bank", "account_number", "ifsc", "uan", "esi",
}

_deps = {
    "get_current_user": None,
    "db": None,
    "log_activity": None,
}

router = APIRouter(prefix="/api")


def configure_admin_tools(*, get_current_user, database, log_activity=None):
    _deps.update(get_current_user=get_current_user, db=database, log_activity=log_activity)


def _db():
    try:
        import server
        if getattr(server, "db", None) is not None:
            return server.db
    except Exception:
        pass
    db = _deps.get("db")
    if db is None:
        raise HTTPException(status_code=500, detail="Admin tools storage is not configured")
    return db


async def _current_user(request: Request) -> dict:
    loader = _deps.get("get_current_user")
    if loader is None:
        import server
        loader = server.get_current_user
    user = loader(request)
    if hasattr(user, "__await__"):
        user = await user
    return user


async def require_manager(request: Request) -> dict:
    user = await _current_user(request)
    if user.get("role") not in ("admin", "sub_admin"):
        raise HTTPException(status_code=403, detail="Admin access required")
    return user


async def _log(actor, action, target_name="", details="", **kwargs):
    fn = _deps.get("log_activity")
    if fn is None:
        import server
        fn = server.log_activity
    await fn(actor, action, target_name, details, **kwargs)


def _month_parts(month: str) -> tuple[int, int]:
    try:
        year, mon = (int(part) for part in month.split("-"))
        date(year, mon, 1)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Month must be YYYY-MM") from None
    return year, mon


def _today() -> date:
    return datetime.now(IST).date()


def _num(value) -> float:
    if value is None or value == "":
        return 0.0
    return float(value)


def _hours(minutes) -> float:
    return round(int(minutes or 0) / 60.0, 2)


def _strip_salary(row: dict) -> dict:
    return {key: value for key, value in row.items() if key not in SALARY_KEYS}


async def _scoped_ids(actor: dict):
    import server
    return await server.scoped_user_ids(actor)


def _managed_branches(actor: dict) -> list[str]:
    return [name for name in (actor.get("managed_sites") or []) if name]


async def _branch_choices(actor: dict) -> list[str]:
    if actor.get("role") == "admin":
        docs = await _db().sites.find({}, {"_id": 0, "name": 1}).to_list(500)
        return sorted({doc["name"] for doc in docs if doc.get("name")})
    return sorted(set(_managed_branches(actor)))


async def _assert_branch(actor: dict, branch: Optional[str]) -> Optional[str]:
    chosen = (branch or "").strip()
    if not chosen or chosen.lower() in {"all", "*"}:
        return None
    allowed = await _branch_choices(actor)
    if actor.get("role") != "admin" and chosen not in allowed:
        raise HTTPException(status_code=403, detail="You can only view your own branches")
    if actor.get("role") == "admin" and allowed and chosen not in allowed:
        raise HTTPException(status_code=400, detail=f"Unknown branch: {chosen}")
    return chosen


async def _staff_for(actor: dict, branch: Optional[str]) -> list[dict]:
    ids = await _scoped_ids(actor)
    query: dict = {"pending_invite": {"$ne": True}, "role": {"$in": list(STAFF_ROLES)}}
    if ids is not None:
        query["user_id"] = {"$in": list(ids)}
    people = await _db().users.find(query, {"_id": 0, "password_hash": 0}).to_list(5000)
    if branch:
        people = [person for person in people if person.get("site") == branch]
    people.sort(key=lambda person: ((person.get("site") or "").lower(), (person.get("name") or "").lower()))
    return people


async def _profiles(user_ids: list[str]) -> dict:
    if not user_ids:
        return {}
    rows = await _db().employee_profiles.find(
        {"user_id": {"$in": user_ids}}, {"_id": 0}
    ).to_list(len(user_ids))
    return {row["user_id"]: row for row in rows}


async def _holiday_dates(site: Optional[str], start: date, end: date) -> list[str]:
    import server
    wide_from = (start - timedelta(days=1)).isoformat()
    wide_to = (end + timedelta(days=1)).isoformat()
    holidays = []
    for holiday in await _db().holidays.find(
        {"date": {"$gte": wide_from, "$lte": wide_to}}, {"_id": 0, "date": 1, "branches": 1}
    ).to_list(500):
        if server.holiday_applies(holiday, site):
            holidays.append(holiday["date"])
    return holidays


async def _day_windows(user: dict, first: date, last: date) -> dict:
    sched = await _db().work_schedules.find_one({"user_id": user["user_id"]}, {"_id": 0})
    dates = []
    cur = first
    while cur <= last:
        dates.append(cur.isoformat())
        cur += timedelta(days=1)
    found = await _db().work_schedule_overrides.find(
        {"user_id": user["user_id"], "date": {"$in": dates}}, {"_id": 0}
    ).to_list(len(dates) or 1)
    overrides = {item["date"]: item for item in found}
    windows = {}
    cur = first
    while cur <= last:
        timing = resolve_day(cur, sched, overrides.get(cur.isoformat()), user.get("shift_start"), user.get("shift_end"))
        if timing.uses_schedule:
            windows[cur.isoformat()] = (timing.start, timing.end) if timing.working else (None, None)
        cur += timedelta(days=1)
    return windows


async def _sessions_by_date(user_id: str, first: date, last: date) -> dict:
    records = await _db().attendance.find(
        {"user_id": user_id, "date": {"$gte": first.isoformat(), "$lte": last.isoformat()}},
        {"_id": 0},
    ).to_list(2000)
    by_date: dict = {}
    for rec in records:
        if rec.get("superseded_by"):
            continue
        by_date.setdefault(rec["date"], []).append(rec)
    return by_date


async def _leaves_for(user_id: str, first: date, last: date) -> list:
    leaves = await _db().leave_requests.find(
        {
            "user_id": user_id,
            "status": "approved",
            "start_date": {"$lte": last.isoformat()},
            "end_date": {"$gte": first.isoformat()},
        },
        {"_id": 0},
    ).to_list(500)
    types = {item["type_id"]: item for item in await _db().leave_types.find({}, {"_id": 0}).to_list(200)}
    for leave in leaves:
        kind = types.get(leave.get("type_id")) or {}
        if "paid" not in leave or leave.get("paid") is None:
            leave["paid"] = kind.get("paid", True)
        leave["leave_type"] = leave.get("type_name") or kind.get("name") or leave.get("leave_type")
    return leaves


async def _live_late_for_session(user: dict, rec: dict, resolve) -> int:
    if not rec.get("check_in"):
        return 0
    import server
    day = date.fromisoformat(rec["date"])
    tz = user.get("timezone") or "Asia/Kolkata"
    timing = resolve(user["user_id"], day)
    if timing.uses_schedule:
        value = late_minutes(server.parse_iso(rec["check_in"]), day, timing, tz)
        return int(value or 0)
    value = server.compute_late_minutes(rec["check_in"], user)
    return int(value or 0)


async def _month_pack(user: dict, profile: dict, month: str) -> dict:
    year, mon = _month_parts(month)
    first = date(year, mon, 1)
    last = date(year, mon, days_in_month(year, mon))
    by_date = await _sessions_by_date(user["user_id"], first, last)
    holidays = await _holiday_dates(user.get("site"), first, last)
    leaves = await _leaves_for(user["user_id"], first, last)
    site = None
    if user.get("site"):
        site = await _db().sites.find_one({"name": user["site"]}, {"_id": 0, "leave_sandwich_lop": 1})
    windows = await _day_windows(user, first, last)
    nwd = D(days_in_month(year, mon))
    breakdown = days_paid(
        year=year, month=mon, nwd=nwd, today=_today(),
        joining=profile.get("date_of_joining"),
        exit_date=profile.get("date_of_exit") or user.get("exit_date"),
        weekly_off=user.get("weekly_off") or [6],
        holidays=holidays, sessions_by_date=by_date, leaves=leaves,
        has_shift=bool(user.get("shift_start")), pending_invite=bool(user.get("pending_invite")),
        shift_start=user.get("shift_start"), shift_end=user.get("shift_end"),
        sandwich_enabled=bool(site and site.get("leave_sandwich_lop")),
        day_windows=windows,
    )
    import server
    resolve = await server.load_resolution({user["user_id"]: user}, [day for day in by_date])
    late_count = 0
    late_total = 0
    missed = 0
    checkins = 0
    on_time = 0
    worked = 0
    today = _today()
    for iso, sessions in by_date.items():
        day_late = 0
        day_has_in = False
        for rec in sessions:
            worked += int(rec.get("net_work_minutes") or 0)
            if rec.get("check_in"):
                day_has_in = True
                minutes = await _live_late_for_session(user, rec, resolve)
                day_late = max(day_late, minutes)
            day = date.fromisoformat(iso)
            missed_out = bool(rec.get("check_in")) and (
                (not rec.get("check_out") and day < today)
                or (rec.get("auto_closed") and not rec.get("regularized"))
            )
            if missed_out:
                missed += 1
        if day_has_in:
            checkins += 1
            if day_late > 0:
                late_count += 1
                late_total += day_late
            else:
                on_time += 1
    paid_leave = sum(_num(v) for v in (breakdown.get("paid_leave") or {}).values())
    unpaid_leave = sum(_num(v) for v in (breakdown.get("unpaid_leave") or {}).values())
    present = _num(breakdown.get("present"))
    half_days = _num(breakdown.get("half_days"))
    lop = _num(breakdown.get("lop"))
    return {
        "present_days": present,
        "late_count": late_count,
        "late_minutes": late_total,
        "half_days": half_days,
        "approved_leave_days": round(paid_leave + unpaid_leave, 2),
        "paid_leave_days": round(paid_leave, 2),
        "unpaid_leave_days": round(unpaid_leave, 2),
        "lop_days": lop,
        "unpaid_lop_days": lop,
        "worked_minutes": worked,
        "worked_hours": _hours(worked),
        "missed_checkouts": missed,
        "checkin_days": checkins,
        "on_time_days": on_time,
        "on_time_rate": round((on_time / checkins) * 100, 1) if checkins else None,
        "holidays": _num(breakdown.get("holidays")),
    }


def _csv_response(header: List[str], rows: List[list], filename: str) -> StreamingResponse:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(csv_safe_row(header))
    writer.writerows(csv_safe_row(row) for row in rows)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


async def payroll_prep_rows(actor: dict, month: str, branch: Optional[str]) -> dict:
    _month_parts(month)
    chosen = await _assert_branch(actor, branch)
    people = await _staff_for(actor, chosen)
    profiles = await _profiles([person["user_id"] for person in people])
    rows = []
    for person in people:
        pack = await _month_pack(person, profiles.get(person["user_id"]) or {}, month)
        rows.append(_strip_salary({
            "user_id": person["user_id"],
            "name": person.get("name"),
            "employee_code": person.get("employee_code") or "",
            "site": person.get("site") or "",
            "department": person.get("department") or "",
            **pack,
        }))
    return {
        "month": month,
        "branch": chosen or "All",
        "branches": await _branch_choices(actor),
        "rows": rows,
        "read_only": actor.get("role") != "admin",
    }


@router.get("/admin/payroll-prep")
async def payroll_prep(
    month: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
    branch: Optional[str] = None,
    user: dict = Depends(require_manager),
):
    return await payroll_prep_rows(user, month, branch)


@router.get("/admin/payroll-prep.csv")
async def payroll_prep_csv(
    month: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
    branch: Optional[str] = None,
    user: dict = Depends(require_manager),
):
    data = await payroll_prep_rows(user, month, branch)
    header = [
        "Employee", "Employee code", "Branch", "Department",
        "Present days", "Late count", "Late minutes", "Half-days",
        "Approved leave days", "Unpaid/LOP days", "Worked hours",
    ]
    rows = [[
        row["name"], row["employee_code"], row["site"], row["department"],
        row["present_days"], row["late_count"], row["late_minutes"], row["half_days"],
        row["approved_leave_days"], row["unpaid_lop_days"], row["worked_hours"],
    ] for row in data["rows"]]
    suffix = (data["branch"] or "All").replace(" ", "_")
    return _csv_response(header, rows, f"payroll_prep_{month}_{suffix}.csv")


def _leave_item(req: dict, person: dict) -> dict:
    return {
        "kind": "leave",
        "id": req["leave_id"],
        "user_id": req["user_id"],
        "user_name": person.get("name") or req.get("user_name"),
        "site": person.get("site") or "",
        "summary": f"{req.get('type_name') or 'Leave'} {req.get('start_date')} → {req.get('end_date')}",
        "detail": req.get("reason") or "",
        "created_at": req.get("created_at"),
        "half_day": bool(req.get("half_day")),
        "days": req.get("days"),
        "type_name": req.get("type_name") or "Leave",
        "start_date": req.get("start_date"),
        "end_date": req.get("end_date"),
    }


def _correction_item(req: dict, person: dict) -> dict:
    return {
        "kind": "correction",
        "id": req["request_id"],
        "user_id": req["user_id"],
        "user_name": person.get("name") or req.get("user_id"),
        "site": person.get("site") or "",
        "summary": f"{req.get('date')} {req.get('check_in')}–{req.get('check_out')}",
        "detail": req.get("reason") or "",
        "created_at": req.get("created_at"),
    }


def _bank_item(req: dict) -> dict:
    account = str(req.get("account_number") or "")
    tail = account[-4:] if account else ""
    return {
        "kind": "bank",
        "id": req["request_id"],
        "user_id": req["user_id"],
        "user_name": req.get("user_name"),
        "site": "",
        "summary": f"{req.get('ifsc') or ''} ••{tail}".strip(),
        "detail": req.get("account_holder") or "",
        "created_at": req.get("created_at"),
        "ifsc": req.get("ifsc"),
        "account_tail": tail,
    }


async def approvals_payload(actor: dict) -> dict:
    ids = await _scoped_ids(actor)
    leave_q = {"status": "pending"}
    corr_q = {"status": "pending"}
    if ids is not None:
        leave_q["user_id"] = {"$in": list(ids)}
        corr_q["user_id"] = {"$in": list(ids)}
    leaves = await _db().leave_requests.find(leave_q, {"_id": 0}).sort("created_at", 1).to_list(1000)
    corrections = await _db().regularizations.find(corr_q, {"_id": 0}).sort("created_at", 1).to_list(1000)
    banks = []
    if actor.get("role") == "admin":
        banks = await _db().bank_change_requests.find({"status": "pending"}, {"_id": 0}).sort("created_at", 1).to_list(500)
    user_ids = list({row["user_id"] for row in leaves + corrections + banks})
    people = {}
    if user_ids:
        for person in await _db().users.find(
            {"user_id": {"$in": user_ids}},
            {"_id": 0, "user_id": 1, "name": 1, "site": 1},
        ).to_list(len(user_ids)):
            people[person["user_id"]] = person
    items = []
    for req in leaves:
        if req["user_id"] == actor["user_id"]:
            continue
        items.append(_leave_item(req, people.get(req["user_id"]) or {}))
    for req in corrections:
        if req["user_id"] == actor["user_id"]:
            continue
        items.append(_correction_item(req, people.get(req["user_id"]) or {}))
    for req in banks:
        item = _bank_item(req)
        item["site"] = (people.get(req["user_id"]) or {}).get("site") or ""
        items.append(item)
    items.sort(key=lambda row: row.get("created_at") or "")
    counts = {
        "leave": sum(1 for row in items if row["kind"] == "leave"),
        "correction": sum(1 for row in items if row["kind"] == "correction"),
        "bank": sum(1 for row in items if row["kind"] == "bank"),
    }
    counts["total"] = counts["leave"] + counts["correction"] + counts["bank"]
    return {"pending_count": counts["total"], "counts": counts, "items": items}


@router.get("/admin/approvals")
async def list_approvals(user: dict = Depends(require_manager)):
    return await approvals_payload(user)


class ApprovalDecision(BaseModel):
    decision: Literal["approved", "rejected"]
    note: Optional[str] = ""


@router.post("/admin/approvals/{kind}/{item_id}/decide")
async def decide_approval(kind: str, item_id: str, payload: ApprovalDecision, user: dict = Depends(require_manager)):
    import server
    note = (payload.note or "").strip()
    if kind == "leave":
        await server.admin_decide_leave(item_id, server.LeaveDecision(status=payload.decision, note=note), user)
    elif kind == "correction":
        if user.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Admin access required")
        await server.decide_regularization(
            item_id, server.RegularizationDecision(decision=payload.decision, note=note), user
        )
    elif kind == "bank":
        if user.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Admin access required")
        await server.admin_decide_bank(item_id, server.BankDecision(status=payload.decision, note=note), user)
    else:
        raise HTTPException(status_code=400, detail="Unknown approval type")
    return {"ok": True, "kind": kind, "id": item_id, "decision": payload.decision}


@router.get("/admin/punctuality")
async def punctuality_trends(
    month: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
    branch: Optional[str] = None,
    user: dict = Depends(require_manager),
):
    data = await payroll_prep_rows(user, month, branch)
    rows = data["rows"]
    latecomers = sorted(
        [row for row in rows if row["late_count"] > 0],
        key=lambda row: (-row["late_count"], -row["late_minutes"], (row.get("name") or "").lower()),
    )
    missed = sorted(
        [row for row in rows if row["missed_checkouts"] > 0],
        key=lambda row: (-row["missed_checkouts"], (row.get("name") or "").lower()),
    )
    punctual = sorted(
        [row for row in rows if row["checkin_days"] > 0],
        key=lambda row: (-(row["on_time_rate"] or 0), -row["checkin_days"], (row.get("name") or "").lower()),
    )
    return {
        "month": month,
        "branch": data["branch"],
        "branches": data["branches"],
        "latecomers": [_strip_salary({
            "user_id": row["user_id"], "name": row["name"], "site": row["site"],
            "late_count": row["late_count"], "late_minutes": row["late_minutes"],
        }) for row in latecomers],
        "missed_checkouts": [_strip_salary({
            "user_id": row["user_id"], "name": row["name"], "site": row["site"],
            "missed_checkouts": row["missed_checkouts"],
        }) for row in missed],
        "punctual": [_strip_salary({
            "user_id": row["user_id"], "name": row["name"], "site": row["site"],
            "on_time_rate": row["on_time_rate"], "on_time_days": row["on_time_days"],
            "checkin_days": row["checkin_days"],
        }) for row in punctual],
    }


class HolidayEdit(BaseModel):
    date: Optional[str] = None
    name: Optional[str] = None
    branches: Optional[List[str]] = None


class NoticeEdit(BaseModel):
    title: Optional[str] = None
    body: Optional[str] = None
    pinned: Optional[bool] = None
    audience: Optional[Literal["all", "branches"]] = None
    branches: Optional[List[str]] = None


async def _known_branches() -> set:
    return {doc["name"] for doc in await _db().sites.find({}, {"_id": 0, "name": 1}).to_list(500)}


def _clean_branches(raw) -> list[str]:
    return sorted({b.strip() for b in (raw or []) if isinstance(b, str) and b.strip()})


@router.patch("/admin/holidays/{holiday_id}")
async def edit_holiday(holiday_id: str, payload: HolidayEdit, user: dict = Depends(require_manager)):
    import server
    doc = await _db().holidays.find_one({"holiday_id": holiday_id}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Not found")
    if not server.can_edit_holiday(user, doc):
        raise HTTPException(status_code=403, detail="You can only edit holidays for your own branches")
    updates = {}
    if payload.date is not None:
        try:
            date.fromisoformat(payload.date)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid date") from None
        updates["date"] = payload.date
    if payload.name is not None:
        name = payload.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="Give the holiday a name")
        updates["name"] = name
    if payload.branches is not None:
        branches = _clean_branches(payload.branches)
        known = await _known_branches()
        unknown = set(branches) - known
        if unknown:
            raise HTTPException(status_code=400, detail=f"Unknown branch: {', '.join(sorted(unknown))}")
        if user.get("role") != "admin":
            mine = set(_managed_branches(user))
            if not branches:
                raise HTTPException(status_code=400, detail="Pick at least one of your branches")
            if set(branches) - mine:
                raise HTTPException(status_code=403, detail="You can only mark holidays for your own branches")
        updates["branches"] = branches
    if not updates:
        return {"ok": True, "holiday": {**doc, "branches": doc.get("branches") or []}}
    next_date = updates.get("date", doc["date"])
    next_branches = updates.get("branches", doc.get("branches") or [])
    clash_q = {"date": next_date, "holiday_id": {"$ne": holiday_id}}
    if next_branches:
        clash_q["$or"] = [{"branches": {"$in": [None, []]}}, {"branches": {"$in": next_branches}}]
    clash = await _db().holidays.find_one(clash_q, {"_id": 0})
    if clash:
        where = ", ".join(clash.get("branches") or []) or "the whole company"
        raise HTTPException(status_code=400, detail=f"{clash['name']} is already a holiday on this date for {where}")
    await _db().holidays.update_one({"holiday_id": holiday_id}, {"$set": updates})
    saved = {**doc, **updates, "branches": next_branches}
    await _log(user, "holiday_updated", saved.get("name") or doc["name"],
               f"{saved['date']} · {', '.join(next_branches) or 'whole company'}")
    return {"ok": True, "holiday": saved}


@router.patch("/admin/announcements/{announcement_id}")
async def edit_announcement(announcement_id: str, payload: NoticeEdit, user: dict = Depends(require_manager)):
    import server
    doc = await _db().announcements.find_one({"announcement_id": announcement_id}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Not found")
    if user.get("role") != "admin" and doc.get("author_id") != user["user_id"]:
        raise HTTPException(status_code=403, detail="You can only edit your own notices")
    updates = {}
    if payload.title is not None:
        title = payload.title.strip()
        if not title:
            raise HTTPException(status_code=400, detail="Title required")
        updates["title"] = title
    if payload.body is not None:
        updates["body"] = payload.body.strip()
    if payload.pinned is not None:
        updates["pinned"] = bool(payload.pinned)
    audience = payload.audience
    branches = payload.branches
    if audience is not None or branches is not None:
        fake = server.AnnouncementIn(
            title=updates.get("title") or doc.get("title") or "Notice",
            body=updates.get("body") if "body" in updates else (doc.get("body") or ""),
            audience=audience or doc.get("audience") or "all",
            branches=branches if branches is not None else (doc.get("branches") or []),
        )
        next_audience, next_branches = server._announcement_target(user, fake)
        if next_branches:
            unknown = set(next_branches) - await _known_branches()
            if unknown:
                raise HTTPException(status_code=400, detail=f"Unknown branch: {', '.join(sorted(unknown))}")
        updates["audience"] = next_audience
        updates["branches"] = next_branches
    if updates:
        await _db().announcements.update_one({"announcement_id": announcement_id}, {"$set": updates})
        await _log(user, "announcement_updated", updates.get("title") or doc.get("title") or announcement_id)
    saved = normalize_announcement({**doc, **updates})
    return {"ok": True, "announcement": saved}


async def _record_notice_read(notice_id: str, user: dict) -> dict:
    doc = await _db().announcements.find_one({"announcement_id": notice_id}, {"_id": 0})
    if not doc or not announcement_visible(doc, user):
        raise HTTPException(status_code=404, detail="Not found")
    now = datetime.now(ZoneInfo("UTC")).isoformat()
    existing = await _db().announcement_reads.find_one(
        {"announcement_id": notice_id, "user_id": user["user_id"]}, {"_id": 0, "read_at": 1}
    )
    read_at = (existing or {}).get("read_at") or now
    if not existing:
        try:
            await _db().announcement_reads.insert_one({
                "announcement_id": notice_id, "user_id": user["user_id"], "read_at": now,
            })
            read_at = now
        except Exception:
            existing = await _db().announcement_reads.find_one(
                {"announcement_id": notice_id, "user_id": user["user_id"]}, {"_id": 0, "read_at": 1}
            )
            read_at = (existing or {}).get("read_at") or now
    try:
        await _db().notice_reads.update_one(
            {"notice_id": notice_id, "user_id": user["user_id"]},
            {"$setOnInsert": {"notice_id": notice_id, "announcement_id": notice_id,
                              "user_id": user["user_id"], "read_at": read_at}},
            upsert=True,
        )
    except Exception:
        logger.info("Could not write notice_reads for %s", notice_id)
    return {"ok": True, "notice_id": notice_id, "announcement_id": notice_id, "read_at": read_at}


@router.post("/notices/{notice_id}/read")
async def mark_notice_read(notice_id: str, request: Request):
    user = await _current_user(request)
    return await _record_notice_read(notice_id, user)


@router.get("/admin/notices/{notice_id}/receipts")
async def notice_receipts(notice_id: str, user: dict = Depends(require_manager)):
    import server
    return await server.announcement_receipts(notice_id, user)


def _face_enrolled(person: dict) -> bool:
    return insightface_embedding(person.get("face_descriptor")) is not None


async def incomplete_profile_rows(actor: dict, branch: Optional[str]) -> dict:
    import server
    chosen = await _assert_branch(actor, branch)
    people = await _staff_for(actor, chosen)
    if actor.get("role") == "admin" and not chosen:
        admins = await _db().users.find(
            {"pending_invite": {"$ne": True}, "role": "admin"},
            {"_id": 0, "password_hash": 0},
        ).to_list(100)
        seen = {person["user_id"] for person in people}
        people.extend(admin for admin in admins if admin["user_id"] not in seen)
        people.sort(key=lambda person: ((person.get("site") or "").lower(), (person.get("name") or "").lower()))
    elif actor.get("role") == "admin" and chosen:
        admins = await _db().users.find(
            {"pending_invite": {"$ne": True}, "role": "admin", "site": chosen},
            {"_id": 0, "password_hash": 0},
        ).to_list(100)
        seen = {person["user_id"] for person in people}
        people.extend(admin for admin in admins if admin["user_id"] not in seen)
    profiles = await _profiles([person["user_id"] for person in people])
    requirements = await server.load_document_requirements()
    docs = []
    ids = [person["user_id"] for person in people]
    if ids:
        docs = await _db().employee_documents.find(
            {"user_id": {"$in": ids}}, {"_id": 0, "user_id": 1, "doc_type": 1}
        ).to_list(20000)
    by_user: dict = {}
    for row in docs:
        by_user.setdefault(row["user_id"], set()).add(row.get("doc_type"))
    rows = []
    for person in people:
        profile = profiles.get(person["user_id"]) or {}
        missing = []
        face_ok = person.get("role") == "admin" or _face_enrolled(person)
        if not face_ok:
            missing.append("face")
        bank_ok = bool(profile.get("bank"))
        if not bank_ok:
            missing.append("bank")
        needed = [req["key"] for req in requirements if req.get("key") and server.requirement_applies(req, person)]
        have = by_user.get(person["user_id"], set())
        docs_ok = all(key in have for key in needed) if needed else True
        if not docs_ok:
            missing.append("documents")
        assignment_ok = bool(person.get("site")) and bool(person.get("shift_start")) and bool(person.get("shift_end"))
        if not assignment_ok:
            missing.append("assignment")
        if not missing:
            continue
        rows.append({
            "user_id": person["user_id"],
            "name": person.get("name"),
            "site": person.get("site") or "",
            "role": person.get("role"),
            "face": face_ok,
            "bank": bank_ok,
            "documents": docs_ok,
            "assignment": assignment_ok,
            "missing": missing,
        })
    return {
        "branch": chosen or "All",
        "branches": await _branch_choices(actor),
        "count": len(rows),
        "rows": rows,
    }


@router.get("/admin/incomplete-profiles")
async def incomplete_profiles(branch: Optional[str] = None, user: dict = Depends(require_manager)):
    return await incomplete_profile_rows(user, branch)


async def ensure_admin_tool_indexes(database=None):
    db = database if database is not None else _db()
    await db.notice_reads.create_index([("notice_id", 1), ("user_id", 1)], unique=True)
    await db.notice_reads.create_index("user_id")
