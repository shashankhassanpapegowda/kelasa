from fastapi import FastAPI, APIRouter, HTTPException, Request, Response, Depends, Query, BackgroundTasks
from fastapi.responses import JSONResponse, StreamingResponse
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
import uuid
import math
import base64
import binascii
import hashlib
import io
import csv
import httpx
import bcrypt
import secrets as pysecrets
import hmac
from pymongo.errors import DuplicateKeyError
import re
import ipaddress
from html import escape
from html.parser import HTMLParser
from urllib.parse import urlparse
from pathlib import Path
from pydantic import BaseModel, Field, ConfigDict
from typing import List, Literal, Optional
from datetime import datetime, timezone, timedelta, time as dtime, date as ddate
from zoneinfo import ZoneInfo
import json
import asyncio
from pywebpush import webpush, WebPushException
import export_job
import face_engine
import punch_photos
import selfie_retention
import flagged_retention
import photo_access
import anomalies
import audit_log
import proxy_attendance
import employee_hub
from fastapi.responses import FileResponse
from attendance_calc import shift_minutes, compute_session, session_cap, day_status, DEFAULT_WEEKLY_OFF
from work_timing import (
    DayTiming, cap_shift, early_minutes, late_minutes, manager_may_edit,
    resolve_day, split_editable, summarize_override, summarize_week,
    validate_override, validate_week,
)
from track_quality import ACCURACY_HARD_DROP_M, clean_track, ingest_decision
from staff_rules import (
    PAID_LEAVE_CODE, PAID_LEAVE_NAME, announcement_push_user_ids, select_announcements,
    announcement_visible,
    classify_leave_days, correction_window_error, empty_span_message, leave_warning_dates,
    absent_people_for, late_people_for, project_month_summary,
    DIRECTORY_LIMIT, can_see_person, celebration_kinds_on, celebrations_for_viewer,
    directory_card, directory_matches, managed_branch_names, morning_celebration_notices,
    occurrence_in_year, visible_branch_names,
)
from push_delivery import (
    PUSH_URL, delivery_for, log_snippet, preference_flags, preference_for_user_push,
    public_payload, push_exception_body, subscription_is_dead,
)
from csv_safe import csv_safe_cell, csv_safe_row
from decimal import Decimal

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

app = FastAPI()
api_router = APIRouter(prefix="/api")

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

DEFAULT_TZ = "Asia/Kolkata"


# ---------- Object storage (local disk) ----------
from pathlib import Path as _StoragePath

LOCAL_STORAGE_DIR = _StoragePath(os.environ.get("LOCAL_STORAGE_DIR", "/data/uploads")).resolve()
APP_NAME = "gtg-attendance"


def _safe_storage_path(path: str) -> _StoragePath:
    rel = _StoragePath(path)
    if rel.is_absolute() or ".." in rel.parts:
        raise HTTPException(status_code=400, detail="Invalid path")
    full = (LOCAL_STORAGE_DIR / rel).resolve()
    if full != LOCAL_STORAGE_DIR and LOCAL_STORAGE_DIR not in full.parents:
        raise HTTPException(status_code=400, detail="Invalid path")
    return full


def init_storage():
    LOCAL_STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    return str(LOCAL_STORAGE_DIR)


def put_object(path: str, data: bytes, content_type: str):
    dest = _safe_storage_path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return {"path": path, "content_type": content_type}


def get_object(path: str):
    dest = _safe_storage_path(path)
    if not dest.is_file():
        raise FileNotFoundError(path)
    data = dest.read_bytes()
    suffix = dest.suffix.lower()
    content_type = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
        ".pdf": "application/pdf",
    }.get(suffix, "application/octet-stream")
    return data, content_type

# ---------- Models ----------
class FaceCheck(BaseModel):
    """Face-check result that travels with a punch. The server decides if the JPEG is kept."""
    match_score: Optional[float] = None
    confidence: Optional[float] = None
    liveness_passed: Optional[bool] = None
    liveness: Optional[object] = None
    low_light: bool = False
    flagged: bool = False
    needs_review: bool = False
    reason: Optional[str] = None

class CheckRequest(BaseModel):
    lat: float
    lng: float
    accuracy: Optional[float] = None
    image_b64: Optional[str] = None
    face: Optional[FaceCheck] = None
    # Optional. Online punches omit these and behave exactly as before.
    client_punch_id: Optional[str] = None
    client_timestamp: Optional[str] = None
    offline_sync: bool = False
    # Stable phone/browser id from localStorage. Older clients omit it.
    device_id: Optional[str] = None

class RegularizationIn(BaseModel):
    date: str
    check_in: str
    check_out: str
    reason: str

class RegularizationDecision(BaseModel):
    decision: Literal["approved", "rejected"]
    note: Optional[str] = None

class ProxyAttendanceIn(BaseModel):
    user_id: str
    date: Optional[str] = None
    action: Literal["check_in", "check_out", "both"]
    check_in: Optional[str] = None
    check_out: Optional[str] = None
    reason: Literal["forgot_phone", "no_smartphone", "other"]
    note: Optional[str] = None

class ProxyAttendancePermission(BaseModel):
    can_mark_proxy_attendance: bool
    proxy_attendance_all_branches: bool = False

class LocationPing(BaseModel):
    lat: float
    lng: float
    accuracy: Optional[float] = None

class BreakRequest(BaseModel):
    lat: Optional[float] = None
    lng: Optional[float] = None
    accuracy: Optional[float] = None
    image_b64: Optional[str] = None
    face: Optional[FaceCheck] = None
    client_punch_id: Optional[str] = None
    client_timestamp: Optional[str] = None
    offline_sync: bool = False
    device_id: Optional[str] = None

VISIT_PURPOSES = ("school_visit", "client_meeting", "document_delivery", "bank_errand", "other")
VISIT_PURPOSE_LABELS = {
    "school_visit": "School/College Visit",
    "client_meeting": "Client/Vendor Meeting",
    "document_delivery": "Document Delivery",
    "bank_errand": "Bank/Office Errand",
    "other": "Other",
}

class VisitIn(BaseModel):
    place_name: str
    purpose: Literal["school_visit", "client_meeting", "document_delivery", "bank_errand", "other"]
    purpose_text: Optional[str] = None
    note: Optional[str] = None
    lat: float
    lng: float
    accuracy: Optional[float] = None
    image_b64: Optional[str] = None

class RoleUpdate(BaseModel):
    role: str

class ShiftUpdate(BaseModel):
    weekly_off: Optional[List[int]] = None
    shift_start: Optional[str] = None  # "HH:MM"
    shift_end: Optional[str] = None    # "HH:MM"
    break_max_minutes: Optional[int] = None
    timezone: Optional[str] = None

class WorkTimingIn(BaseModel):
    grace_minutes: Optional[int] = 0
    week: dict

class WorkTimingOverrideIn(BaseModel):
    working: bool
    start: Optional[str] = None
    end: Optional[str] = None
    break_minutes: Optional[int] = None

class WorkTimingCopyIn(BaseModel):
    from_user_id: str
    to_user_ids: List[str]

class WorkTimingApplyIn(BaseModel):
    grace_minutes: Optional[int] = 0
    week: dict
    user_ids: Optional[List[str]] = None
    site: Optional[str] = None
    department: Optional[str] = None

class TrackingModeUpdate(BaseModel):
    tracking_mode: str  # "duty_only" | "always_on"

class PasswordLogin(BaseModel):
    email: str
    password: str

class PasswordChange(BaseModel):
    current_password: str = ""
    new_password: str

class ForgotPassword(BaseModel):
    email: str

class ResetPassword(BaseModel):
    token: str
    new_password: str

class SetEmployeePassword(BaseModel):
    password: str

class EmployeeCreate(BaseModel):
    name: str
    email: str
    department: Optional[str] = None
    site: Optional[str] = None
    manager_id: Optional[str] = None
    designation: Optional[str] = None
    phone: Optional[str] = None
    employee_code: Optional[str] = None
    role: str = "employee"
    password: Optional[str] = None
    shift_start: Optional[str] = None
    shift_end: Optional[str] = None
    break_max_minutes: Optional[int] = 60
    # Captured with the employee, not afterwards.
    uan: Optional[str] = None
    epf_not_applicable: bool = False
    esi: Optional[str] = None
    esi_not_applicable: bool = False
    account_holder: Optional[str] = None
    account_number: Optional[str] = None
    ifsc: Optional[str] = None
    bank_name: Optional[str] = None

class AssignmentUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    department: Optional[str] = None
    site: Optional[str] = None
    manager_id: Optional[str] = None
    designation: Optional[str] = None
    phone: Optional[str] = None
    employee_code: Optional[str] = None

class ScopeUpdate(BaseModel):
    managed_departments: List[str] = []
    managed_sites: List[str] = []

class OrgUnitIn(BaseModel):
    name: str

class BranchUpdate(BaseModel):
    name: Optional[str] = None
    address: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    radius_m: Optional[int] = None
    clear_geofence: bool = False
    # Admin only. Missing on older branches means off.
    leave_sandwich_lop: Optional[bool] = None

class PushKeys(BaseModel):
    p256dh: str
    auth: str

class PushSubscriptionIn(BaseModel):
    endpoint: str
    keys: PushKeys

class PushDeviceSettings(BaseModel):
    endpoint: str
    silent: Optional[bool] = None
    leave_updates: Optional[bool] = None
    announcements: Optional[bool] = None
    celebrations: Optional[bool] = None
    reminders: Optional[bool] = None
    payslips: Optional[bool] = None
    bank_updates: Optional[bool] = None
    attendance_corrections: Optional[bool] = None
    messages: Optional[bool] = None

class WishIn(BaseModel):
    to_user_id: str
    kind: Literal["birthday", "wedding_anniversary", "work_anniversary"]
    message: str = ""
    image_b64: Optional[str] = None

class WishReply(BaseModel):
    message: str = ""
    image_b64: Optional[str] = None

class ChatOpenIn(BaseModel):
    user_id: str

class ChatMessageIn(BaseModel):
    body: str = ""
    image_b64: Optional[str] = None

class ChatBlockIn(BaseModel):
    user_id: str

class ChatReportIn(BaseModel):
    thread_id: str
    reason: str
    message_ids: Optional[List[str]] = None

class ChatUserToggle(BaseModel):
    chat_disabled: bool

class ChatCompanyToggle(BaseModel):
    chat_enabled: bool

class ChatReportDecision(BaseModel):
    status: Literal["handled", "open"] = "handled"

class ProfileUpdate(BaseModel):
    esi_not_applicable: Optional[bool] = None
    epf_not_applicable: Optional[bool] = None
    dob: Optional[str] = None
    wedding_anniversary: Optional[str] = None
    date_of_joining: Optional[str] = None
    uan: Optional[str] = None
    esi: Optional[str] = None

class BankDetailsIn(BaseModel):
    account_holder: str
    account_number: str
    ifsc: str
    bank_name: Optional[str] = None

class AvatarUpload(BaseModel):
    image_b64: str

class BankDecision(BaseModel):
    status: str
    note: Optional[str] = None

class GeofenceSettings(BaseModel):
    escalate_minutes: int

class FieldStaffUpdate(BaseModel):
    field_staff: bool

class LeaveTypeIn(BaseModel):
    name: str
    code: str
    policy: str = "yearly"  # yearly | monthly | none
    annual_quota: float = 0
    monthly_accrual: float = 0
    paid: bool = True
    color: Optional[str] = "#0047FF"

class LeaveRequestIn(BaseModel):
    type_id: str
    start_date: str
    end_date: str
    half_day: bool = False
    reason: Optional[str] = ""

class LeaveDecision(BaseModel):
    status: str  # approved | rejected
    note: Optional[str] = ""

class HolidayIn(BaseModel):
    date: str
    name: str
    branches: List[str] = []

class AnnouncementIn(BaseModel):
    title: str
    body: str
    pinned: bool = False
    notify_phones: bool = True
    audience: Literal["all", "branches"] = "all"
    branches: List[str] = []

class DocumentIn(BaseModel):
    doc_type: str = Field(min_length=1, max_length=48)
    file_b64: str
    filename: Optional[str] = None
    content_type: Optional[str] = None

class DocumentRequirementIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    roles: List[str] = []
    branches: List[str] = []

class DocumentRequirementPatch(BaseModel):
    name: Optional[str] = None
    roles: Optional[List[str]] = None
    branches: Optional[List[str]] = None

class DirectoryOptIn(BaseModel):
    directory_show_phone: Optional[bool] = None
    directory_show_email: Optional[bool] = None

class VisibilityGroupIn(BaseModel):
    name: str
    branches: List[str] = []

class VisibilityGroupPatch(BaseModel):
    name: Optional[str] = None
    branches: Optional[List[str]] = None

# ---------- Helpers ----------
def now_utc() -> datetime:
    return datetime.now(timezone.utc)

def parse_hhmm(s: str) -> Optional[dtime]:
    if not s or ":" not in s:
        return None
    try:
        h, m = s.split(":", 1)
        return dtime(hour=int(h), minute=int(m))
    except Exception:
        return None

def user_local_now(user: dict) -> datetime:
    tz = ZoneInfo(user.get("timezone") or DEFAULT_TZ)
    return now_utc().astimezone(tz)

def user_local_today(user: dict) -> str:
    return user_local_now(user).date().isoformat()

def parse_iso(dt_str: str) -> datetime:
    raw = (dt_str or "").strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

def to_local(dt_str: str, tz_name: str) -> datetime:
    dt = datetime.fromisoformat(dt_str)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(ZoneInfo(tz_name or DEFAULT_TZ))

def compute_late_minutes(check_in_iso: str, user: dict) -> Optional[int]:
    """Minutes late vs shift_start. None if no shift configured. Any check-in after start is late."""
    shift_start_str = user.get("shift_start")
    if not shift_start_str:
        return None
    shift_t = parse_hhmm(shift_start_str)
    if not shift_t:
        return None
    tz_name = user.get("timezone") or DEFAULT_TZ
    local_in = to_local(check_in_iso, tz_name)
    shift_dt = local_in.replace(hour=shift_t.hour, minute=shift_t.minute, second=0, microsecond=0)
    diff = (local_in - shift_dt).total_seconds() / 60.0
    minutes = int(diff)
    return max(minutes, 0)

def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))

GEOFENCE_ACCURACY_TOLERANCE_M = 50

async def geofenced_branches() -> List[dict]:
    return await db.sites.find({"lat": {"$ne": None}, "lng": {"$ne": None}, "radius_m": {"$gt": 0}}, {"_id": 0}).to_list(500)

async def enforce_geofence(user: dict, lat: float, lng: float, accuracy: Optional[float], action: str) -> Optional[str]:
    """Returns the matched branch name, or raises 403 when outside every branch circle."""
    branches = await geofenced_branches()
    if not branches:
        return None
    inside, nearest, nearest_gap = nearest_branch(branches, lat, lng, accuracy)
    if inside or user.get("field_staff"):
        return inside
    raise HTTPException(status_code=403, detail=(
        f"You are {int(nearest_gap)} m outside {nearest['name']}. "
        f"Move inside a branch area to punch {action}."
    ))

def nearest_branch(branches: List[dict], lat: float, lng: float, accuracy: Optional[float]):
    """(inside_name, nearest_branch, gap_m) — inside_name is None when outside every circle."""
    slack = min(accuracy or 0, GEOFENCE_ACCURACY_TOLERANCE_M)
    nearest, nearest_gap = None, None
    for b in branches:
        gap = haversine_m(lat, lng, b["lat"], b["lng"]) - b["radius_m"]
        if gap <= slack:
            return b["name"], b, gap
        if nearest_gap is None or gap < nearest_gap:
            nearest, nearest_gap = b, gap
    return None, nearest, nearest_gap

async def track_zone(user: dict, record: dict, lat: float, lng: float, accuracy: Optional[float]):
    if user.get("field_staff"):
        return
    branches = await geofenced_branches()
    if not branches:
        return
    inside, nearest, gap = nearest_branch(branches, lat, lng, accuracy)
    open_alert = await db.geofence_alerts.find_one({"record_id": record["record_id"], "resolved_at": None}, {"_id": 0})
    now_iso = now_utc().isoformat()
    if inside and open_alert:
        await resolve_alerts({"alert_id": open_alert["alert_id"]}, now_iso, f"back inside {inside}")
    elif not inside and open_alert:
        updates = {
            "lat": lat, "lng": lng, "accuracy": accuracy, "distance_m": int(gap),
            "nearest_branch": nearest["name"], "last_seen_at": now_iso,
            **branch_snapshot(nearest),
        }
        if not open_alert.get("photo_path") and not open_alert.get("photo_expired"):
            snap = snapshot_ooo_photo(user["user_id"], open_alert["alert_id"], record)
            updates.update(snap)
        # One open alert per shift. A later or delayed outside ping updates that
        # row; it must not start a second breach or undo an acknowledgement.
        if not open_alert.get("acknowledged_at"):
            every = await escalate_minutes()
            minutes = int((now_utc() - parse_iso(open_alert["created_at"])).total_seconds() // 60)
            level = minutes // every
            if level > (open_alert.get("pushed_level") or 0):
                updates["pushed_level"] = level
                spawn_push(user["user_id"], {
                    "title": f"{user.get('name')} still outside · {minutes} min",
                    "body": f"{int(gap)} m outside {nearest['name']}",
                    "tag": open_alert["alert_id"], "url": PUSH_URL["geofence_alerts"],
                })
        await db.geofence_alerts.update_one({"alert_id": open_alert["alert_id"]}, {"$set": updates})
    elif not inside:
        alert_id = f"gfa_{uuid.uuid4().hex[:12]}"
        spawn_push(user["user_id"], {
            "title": f"{user.get('name')} left the branch area",
            "body": f"{int(gap)} m outside {nearest['name']}",
            "tag": alert_id, "url": PUSH_URL["geofence_live"],
        })
        await db.geofence_alerts.insert_one({
            "alert_id": alert_id,
            "user_id": user["user_id"], "name": user.get("name"), "record_id": record["record_id"],
            "date": record["date"], "lat": lat, "lng": lng, "accuracy": accuracy,
            "distance_m": int(gap), "nearest_branch": nearest["name"],
            **branch_snapshot(nearest),
            **snapshot_ooo_photo(user["user_id"], alert_id, record),
            "created_at": now_iso, "last_seen_at": now_iso, "resolved_at": None,
            "acknowledged_by": None, "acknowledged_at": None,
        })

# ---------- Web push ----------
VAPID_PUBLIC_KEY = os.environ["VAPID_PUBLIC_KEY"]
VAPID_PRIVATE_KEY = os.environ["VAPID_PRIVATE_KEY"]
VAPID_SUBJECT = os.environ["VAPID_SUBJECT"]
_push_tasks: set = set()

def _send_webpush(sub: dict, body: str, ttl: int, urgency: str):
    webpush(
        subscription_info={"endpoint": sub["endpoint"], "keys": sub["keys"]},
        data=body, vapid_private_key=VAPID_PRIVATE_KEY,
        vapid_claims={"sub": VAPID_SUBJECT}, ttl=ttl,
        headers={"Urgency": urgency},
    )

async def push_to_subscriptions(subs: List[dict], payload: dict) -> int:
    sent, dead = 0, []
    ttl, urgency = delivery_for(payload)
    for sub in subs:
        body = json.dumps(public_payload(payload, sub.get("silent")), separators=(",", ":"))
        try:
            await asyncio.to_thread(_send_webpush, sub, body, ttl, urgency)
            sent += 1
        except WebPushException as exc:
            code = getattr(exc, "status_code", None)
            if code is None:
                code = getattr(getattr(exc, "response", None), "status_code", None)
            text = push_exception_body(exc)
            logger.warning(f"Push failed ({code}) for {sub.get('user_id')}")
            if subscription_is_dead(sub.get("endpoint") or "", code, text):
                dead.append(sub["endpoint"])
                logger.info(
                    "Pruning dead push subscription for %s after HTTP %s: %s",
                    sub.get("user_id"), code, log_snippet(text),
                )
            else:
                logger.warning(
                    "Keeping push subscription for %s after HTTP %s (not a dead token): %s",
                    sub.get("user_id"), code, log_snippet(text),
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Push error: {exc}")
    if dead:
        await db.push_subscriptions.delete_many({"endpoint": {"$in": dead}})
        logger.info("Pruned %d dead push subscription(s)", len(dead))
    return sent

async def push_to_managers_of(employee_id: str, payload: dict):
    subs = await db.push_subscriptions.find({}, {"_id": 0}).to_list(2000)
    if not subs:
        return
    managers = await db.users.find(
        {"user_id": {"$in": list({x["user_id"] for x in subs})}, "role": {"$in": ["admin", "sub_admin"]}}, {"_id": 0}
    ).to_list(500)
    allowed = set()
    for m in managers:
        if m["role"] == "admin":
            allowed.add(m["user_id"])
        else:
            ids = await scoped_user_ids(m)
            if ids is None or employee_id in ids:
                allowed.add(m["user_id"])
    await push_to_subscriptions([x for x in subs if x["user_id"] in allowed], payload)

def _fmt_day(d: str) -> str:
    return ddate.fromisoformat(d).strftime("%d %b")

def leave_push_payload(req: dict, status: str, note: str, by: Optional[str]) -> dict:
    dates = _fmt_day(req["start_date"]) if req["start_date"] == req["end_date"] else f"{_fmt_day(req['start_date'])} – {_fmt_day(req['end_date'])}"
    body = f"{req['type_name']} · {dates}"
    if note:
        body += f"\nNote: {note}"
    elif by:
        body += f" · by {by}"
    return {"title": f"Leave {status}", "body": body, "tag": f"leave_{req['leave_id']}", "url": PUSH_URL["leave_decision"]}

async def push_to_user(user_id: str, payload: dict):
    # Missing preference fields stay included ($ne False), so older subscription
    # documents keep receiving payslip, bank and correction decisions.
    preference = preference_for_user_push(payload)
    subs = await db.push_subscriptions.find(
        {"user_id": user_id, preference: {"$ne": False}}, {"_id": 0}
    ).to_list(50)
    if subs:
        await push_to_subscriptions(subs, payload)

def _track(task):
    _push_tasks.add(task)
    task.add_done_callback(_push_tasks.discard)

def spawn_user_push(user_id: str, payload: dict):
    _track(asyncio.create_task(push_to_user(user_id, payload)))

async def push_announcement(doc: dict):
    subs = await db.push_subscriptions.find(
        {"announcements": {"$ne": False}, "user_id": {"$ne": doc["author_id"]}}, {"_id": 0}
    ).to_list(5000)
    if subs and (doc.get("audience") == "branches" and doc.get("branches")):
        users = await db.users.find(
            {"user_id": {"$in": list({s["user_id"] for s in subs})}},
            {"_id": 0, "user_id": 1, "role": 1, "site": 1, "managed_sites": 1},
        ).to_list(5000)
        allowed = announcement_push_user_ids(doc, users, doc.get("author_id"))
        subs = [s for s in subs if s["user_id"] in allowed]
    body = doc["body"] if len(doc["body"]) <= 180 else doc["body"][:177] + "…"
    sent = await push_to_subscriptions(subs, {
        "title": f"Notice: {doc['title']}", "body": body or f"New notice from {doc.get('author_name') or 'admin'}",
        "tag": doc["announcement_id"], "url": PUSH_URL["announcement"],
    })
    await db.announcements.update_one({"announcement_id": doc["announcement_id"]}, {"$set": {"pushed_devices": sent}})


async def push_leave_filed(employee: dict, req: dict):
    """Tell the admins and this employee's managers that leave was requested."""
    subs = await db.push_subscriptions.find({"leave_updates": {"$ne": False}}, {"_id": 0}).to_list(2000)
    if not subs:
        return
    managers = await db.users.find(
        {"user_id": {"$in": list({x["user_id"] for x in subs})}, "role": {"$in": ["admin", "sub_admin"]}},
        {"_id": 0},
    ).to_list(500)
    allowed = set()
    for manager in managers:
        if manager["user_id"] == employee["user_id"]:
            continue
        if manager["role"] == "admin":
            allowed.add(manager["user_id"])
            continue
        ids = await scoped_user_ids(manager)
        if ids is None or employee["user_id"] in ids:
            allowed.add(manager["user_id"])
    dates = _fmt_day(req["start_date"]) if req["start_date"] == req["end_date"] else f"{_fmt_day(req['start_date'])} – {_fmt_day(req['end_date'])}"
    await push_to_subscriptions([x for x in subs if x["user_id"] in allowed], {
        "title": "Leave request",
        "body": f"{employee.get('name') or 'An employee'} · {req['type_name']} · {dates}",
        "tag": f"leave_req_{req['leave_id']}",
        "url": PUSH_URL["leave_filed"],
    })


async def push_correction_filed(employee: dict, reg: dict):
    """Notify admins and the sub-admins who cover this employee. The requester is skipped."""
    subs = await db.push_subscriptions.find({"attendance_corrections": {"$ne": False}}, {"_id": 0}).to_list(2000)
    if not subs:
        return
    managers = await db.users.find(
        {"user_id": {"$in": list({x["user_id"] for x in subs})}, "role": {"$in": ["admin", "sub_admin"]}},
        {"_id": 0},
    ).to_list(500)
    allowed = set()
    for manager in managers:
        if manager["user_id"] == employee["user_id"]:
            continue
        if manager.get("role") == "admin":
            allowed.add(manager["user_id"])
            continue
        ids = await scoped_user_ids(manager)
        if employee["user_id"] in (ids or set()):
            allowed.add(manager["user_id"])
    nice = ddate.fromisoformat(reg["date"]).strftime("%d %b")
    await push_to_subscriptions([x for x in subs if x["user_id"] in allowed], {
        "title": "Attendance correction",
        "body": f"{employee.get('name') or 'An employee'} asked to correct {nice}",
        "tag": f"reg_req_{reg['request_id']}",
        "url": PUSH_URL["correction_filed"],
    })

def spawn_push(employee_id: str, payload: dict):
    task = asyncio.create_task(push_to_managers_of(employee_id, payload))
    _push_tasks.add(task)
    task.add_done_callback(_push_tasks.discard)

PASSWORD_CHANGE_ALLOWED_PATHS = (
    "/api/auth/me", "/api/auth/change-password", "/api/auth/logout",
)
SESSION_COOKIE_NAME = "session_token"
SESSION_MAX_AGE = 7 * 24 * 60 * 60
DEFAULT_APP_ORIGIN = "https://kelasa.gtgroups.in"
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def hash_secret_token(token: str) -> str:
    """SHA-256 hex digest used for stored session and password-reset tokens."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def allowed_cors_origins() -> list:
    raw = os.environ.get("CORS_ORIGINS")
    if raw is None or not str(raw).strip():
        return [DEFAULT_APP_ORIGIN]
    return [part.strip() for part in str(raw).split(",") if part.strip()]


def origin_is_allowed(origin: str) -> bool:
    allowed = allowed_cors_origins()
    if "*" in allowed:
        return True
    normalized = (origin or "").rstrip("/")
    return any(normalized == item.rstrip("/") for item in allowed)


def parse_session_expiry(value) -> Optional[datetime]:
    """Accept BSON dates and the ISO strings already stored on user_sessions."""
    if value is None:
        return None
    if isinstance(value, datetime):
        expires_at = value
    elif isinstance(value, str):
        try:
            expires_at = datetime.fromisoformat(value)
        except ValueError:
            return None
    else:
        return None
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return expires_at


def session_token_from_request(request: Optional[Request]) -> Optional[str]:
    token = request.cookies.get(SESSION_COOKIE_NAME) if request else None
    if not token and request:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:]
    return token or None


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME, value=token,
        max_age=SESSION_MAX_AGE, httponly=True, secure=True, samesite="lax", path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(
        SESSION_COOKIE_NAME, path="/", secure=True, httponly=True, samesite="lax",
    )


async def find_stored_session(token: str) -> Optional[dict]:
    """Look up a session by SHA-256 hash, then by a legacy plaintext token."""
    hashed = hash_secret_token(token)
    session = await db.user_sessions.find_one({"session_token": hashed}, {"_id": 0})
    if session:
        return session
    session = await db.user_sessions.find_one({"session_token_hash": hashed}, {"_id": 0})
    if session:
        return session
    return await db.user_sessions.find_one({"session_token": token}, {"_id": 0})


async def delete_stored_session(token: str) -> None:
    hashed = hash_secret_token(token)
    result = await db.user_sessions.delete_one({"session_token": hashed})
    if result.deleted_count:
        return
    result = await db.user_sessions.delete_one({"session_token_hash": hashed})
    if result.deleted_count:
        return
    await db.user_sessions.delete_one({"session_token": token})


async def get_session_user(request: Request) -> dict:
    """Validate cookie or Bearer the same way on every endpoint."""
    token = session_token_from_request(request)
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")

    session = await find_stored_session(token)
    if not session:
        raise HTTPException(status_code=401, detail="Invalid session")

    expires_at = parse_session_expiry(session.get("expires_at_dt") or session.get("expires_at"))
    if expires_at is None or expires_at < now_utc():
        await delete_stored_session(token)
        raise HTTPException(status_code=401, detail="Session expired")

    user = await db.users.find_one({"user_id": session["user_id"]}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    user.pop("password_hash", None)
    if user.get("must_change_password") and request.url.path not in PASSWORD_CHANGE_ALLOWED_PATHS:
        raise HTTPException(status_code=403, detail="Set your own password before continuing")
    return user


async def get_current_user(request: Request) -> dict:
    return await get_session_user(request)

async def require_admin(user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return user

async def require_manager(user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") not in ("admin", "sub_admin"):
        raise HTTPException(status_code=403, detail="Admin access required")
    return user

async def require_proxy_marker(user: dict = Depends(get_current_user)) -> dict:
    if not proxy_attendance.actor_can_use_proxy(user):
        raise HTTPException(status_code=403, detail="You cannot mark attendance for someone else")
    return user

async def scoped_user_ids(actor: dict):
    """None = unrestricted (full admin). Otherwise the set of user_ids this sub-admin manages."""
    if actor.get("role") == "admin":
        return None
    conds = [{"manager_id": actor["user_id"]}]
    depts = actor.get("managed_departments") or []
    sites = actor.get("managed_sites") or []
    if depts:
        conds.append({"department": {"$in": depts}})
    if sites:
        conds.append({"site": {"$in": sites}})
    docs = await db.users.find({"$or": conds}, {"_id": 0, "user_id": 1}).to_list(5000)
    ids = {d["user_id"] for d in docs}
    ids.add(actor["user_id"])
    return ids

def user_filter(ids):
    return {} if ids is None else {"user_id": {"$in": list(ids)}}

async def ensure_in_scope(actor: dict, target_user_id: str):
    ids = await scoped_user_ids(actor)
    if ids is not None and target_user_id not in ids:
        raise HTTPException(status_code=403, detail="This employee is not in your team")

async def ensure_manages_other(actor: dict, target_user_id: str):
    """Scope check that also stops a sub-admin editing their own record or another manager."""
    if actor.get("role") != "admin":
        if target_user_id == actor["user_id"]:
            raise HTTPException(status_code=403, detail="Only an admin can change your own settings")
        target = await db.users.find_one({"user_id": target_user_id}, {"_id": 0, "role": 1})
        if target and target.get("role") in ("admin", "sub_admin"):
            raise HTTPException(status_code=403, detail="Only an admin can manage another admin")
    await ensure_in_scope(actor, target_user_id)

async def log_activity(actor: dict, action: str, target_name: str = "", details: str = "",
                       *, entity_type: str = "", entity_id: str = "",
                       target_user_id: str = "", changes: Optional[dict] = None):
    created_at = now_utc().isoformat()
    await db.activity_log.insert_one({
        "log_id": f"log_{uuid.uuid4().hex[:12]}",
        "actor_id": actor["user_id"],
        "actor_name": actor.get("name"),
        "actor_role": actor.get("role"),
        "action": action,
        "target_name": target_name,
        "details": details,
        "created_at": created_at,
    })
    if audit_log.should_audit(actor, action):
        entry = audit_log.build_entry(
            actor, action,
            entity_type=entity_type,
            entity_id=entity_id,
            target_user_id=target_user_id,
            target_user_name=target_name,
            summary=(details or f"{action.replace('_', ' ')} {target_name}").strip(),
            changes=changes if changes is not None else ({"details": details} if details else {}),
            timestamp=created_at,
        )
        await db.audit_log.insert_one(entry)


async def note_punch_anomalies(user: dict, record_id: str):
    record = await db.attendance.find_one({"record_id": record_id}, {"_id": 0})
    if record:
        await anomalies.evaluate_record(db, user, record)
        await attach_ooo_anomaly_photos(user, record)


async def attach_ooo_anomaly_photos(user: dict, record: dict):
    """Give an out-of-branch anomaly its own 45-day copy of the punch photo."""
    alerts = await db.anomaly_alerts.find(
        {"type": "out_of_branch", "user_id": user["user_id"], "photo_expired": {"$ne": True}},
        {"_id": 0},
    ).to_list(50)
    for alert in alerts:
        details = alert.get("details") or {}
        if details.get("record_id") != record.get("record_id"):
            continue
        current = alert.get("photo_path") or ""
        if photo_access.kind_of(current) == "ooo":
            continue
        snap = snapshot_ooo_photo(user["user_id"], alert["alert_id"], record)
        if not snap.get("photo_path"):
            if alert.get("photo_path"):
                continue
            await db.anomaly_alerts.update_one({"alert_id": alert["alert_id"]}, {"$set": {
                "photo_missing": True, "photo_expired": False,
            }})
            continue
        merged = dict(details)
        merged["photo_path"] = snap["photo_path"]
        merged["photo_expired"] = False
        await db.anomaly_alerts.update_one({"alert_id": alert["alert_id"]}, {"$set": {
            **snap, "details": merged,
        }})

def branch_snapshot(branch: Optional[dict]) -> dict:
    branch = branch or {}
    return {
        "branch_lat": branch.get("lat"),
        "branch_lng": branch.get("lng"),
        "branch_radius_m": branch.get("radius_m"),
        "branch_address": branch.get("address"),
        "branch_unit_id": branch.get("unit_id"),
    }


def punch_photo_on_record(record: Optional[dict]) -> Optional[str]:
    """Latest stored punch selfie on this shift, if one was kept."""
    if not record:
        return None
    found = None
    if record.get("check_in_photo_path"):
        found = record["check_in_photo_path"]
    for brk in record.get("breaks") or []:
        if not isinstance(brk, dict):
            continue
        if brk.get("start_photo_path"):
            found = brk["start_photo_path"]
        if brk.get("end_photo_path"):
            found = brk["end_photo_path"]
    if record.get("check_out_photo_path"):
        found = record["check_out_photo_path"]
    return found


def snapshot_ooo_photo(user_id: str, alert_id: str, record: Optional[dict]) -> dict:
    """Copy the shift's punch photo into ooo/ so it can be kept for 45 days.

    A clean face match never wrote a JPEG, so the alert then has no photo.
    The copy is the only file the 45-day job deletes for this alert.
    """
    source = punch_photo_on_record(record)
    if not source:
        return {"photo_path": None, "photo_expired": False, "photo_missing": True, "photo_captured_at": None}
    try:
        data, _content_type = get_object(source)
    except Exception:
        logger.info("Out-of-office alert %s has no readable punch photo at %s", alert_id, source)
        return {"photo_path": None, "photo_expired": False, "photo_missing": True, "photo_captured_at": None}
    path = f"{APP_NAME}/ooo/{user_id}/{alert_id}.jpg"
    put_object(path, data, "image/jpeg")
    return {
        "photo_path": path,
        "photo_expired": False,
        "photo_missing": False,
        "photo_captured_at": now_utc().isoformat(),
    }


def scrub_object(path: str):
    try:
        dest = _safe_storage_path(path)
        dest.unlink(missing_ok=True)
    except HTTPException:
        raise
    except Exception as e:
        logger.warning(f"Could not scrub {path}: {e}")


def delete_photo_file(path: str) -> int:
    """Delete one stored photo and return the bytes removed. Missing files count as zero."""
    try:
        dest = _safe_storage_path(path)
    except HTTPException:
        logger.warning("Refusing to delete unsafe photo path %s", path)
        return 0
    try:
        size = dest.stat().st_size if dest.is_file() else 0
        dest.unlink(missing_ok=True)
        return size
    except Exception as exc:
        logger.warning("Could not delete photo %s: %s", path, exc)
        return 0


def upload_face_image(user_id: str, image_b64: str, kind: str) -> str:
    if image_b64.startswith("data:"):
        image_b64 = image_b64.split(",", 1)[1]
    data = base64.b64decode(image_b64)
    path = f"{APP_NAME}/{kind}/{user_id}/{uuid.uuid4().hex}.jpg"
    result = put_object(path, data, "image/jpeg")
    return result["path"]

# ---------- Auth Routes ----------
@api_router.get("/auth/me")
async def get_me(user: dict = Depends(get_current_user)):
    u = publish_user(dict(user))
    u["leave_sandwich_lop"] = await branch_sandwich_lop(user.get("site"))
    return u

@api_router.post("/auth/logout")
async def logout(request: Request, response: Response):
    token = session_token_from_request(request)
    if token:
        await delete_stored_session(token)
    clear_session_cookie(response)
    return {"ok": True}

# ---------- Email (SMTP) ----------
EMAIL_FROM_NAME = os.environ.get("EMAIL_FROM_NAME", "Kelasa")
EMAIL_REPLY_TO = os.environ.get("EMAIL_REPLY_TO")
APP_PUBLIC_URL = os.environ.get("APP_PUBLIC_URL", "").rstrip("/")

_SHORTENERS = ("bit.ly", "tinyurl.com", "t.co", "is.gd", "cutt.ly", "goo.gl", "rebrand.ly")
_CRED_ASK = ("reply with your password", "reply with the code", "send your password", "cvv",
             "send us your password", "enter your password below", "confirm your card number",
             "your full card number", "seed phrase", "recovery phrase", "verify your card",
             "social security number", "confirm your bank details")
_HOSTISH = re.compile(r"\b(?:https?://)?((?:[a-z0-9-]+\.)+[a-z]{2,})", re.I)

def _host_ok(host: str) -> bool:
    if not host or "xn--" in host:
        return False
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        pass
    return not any(host == s or host.endswith("." + s) for s in _SHORTENERS)

def _same_site(shown: str, real: str) -> bool:
    return shown == real or real.endswith("." + shown) or shown.endswith("." + real)

class _EmailScan(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags, self.urls, self.anchors = set(), [], []
        self._href, self._text = None, []
    def handle_starttag(self, tag, attrs):
        self.tags.add(tag.lower())
        self.urls += [v for k, v in attrs if k.lower() in ("href", "src") and v]
        if tag.lower() == "a":
            self._href = dict((k.lower(), v) for k, v in attrs).get("href")
            self._text = []
    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)
    def handle_endtag(self, tag):
        if tag.lower() == "a" and self._href is not None:
            self.anchors.append((self._href, "".join(self._text)))
            self._href, self._text = None, []

def _assert_safe_email(subject: str, html: str) -> None:
    scan = _EmailScan(); scan.feed(html)
    if scan.tags & {"form", "input", "textarea", "select"}:
        raise ValueError("No forms or input fields in email (G2)")
    body = f"{subject}\n{html}".lower()
    for p in _CRED_ASK:
        if p in body:
            raise ValueError(f"Email asks the recipient for credentials: {p!r} (G2)")
    for url in scan.urls:
        low = url.strip().lower()
        if low.startswith(("mailto:", "tel:", "cid:", "#")):
            continue
        if not low.startswith("https://"):
            raise ValueError(f"Email links/assets must be absolute https: {url!r} (G3)")
        host = urlparse(low).hostname or ""
        if not _host_ok(host) or urlparse(low).username is not None:
            raise ValueError(f"Shortened, numeric-host or credential-bearing URL: {url!r} (G3)")
    for href, text in scan.anchors:
        real = urlparse(href.strip().lower()).hostname or ""
        if not real:
            continue
        for m in _HOSTISH.finditer(text):
            if not _same_site(m.group(1).lower(), real):
                raise ValueError(f"Anchor text {m.group(1)!r} != real link host {real!r} (G3)")

async def send_email(*, to: str, subject: str, html: str, reply_to: Optional[str] = None) -> Optional[str]:
    _assert_safe_email(subject, html)
    host = (os.environ.get("SMTP_HOST") or "").strip()
    if not host:
        logger.error("SMTP_HOST is not configured; cannot send email")
        raise HTTPException(status_code=503, detail="Email is temporarily unavailable")
    import smtplib
    import ssl
    from email.message import EmailMessage
    port = int(os.environ.get("SMTP_PORT", "587"))
    user = os.environ.get("SMTP_USER", "")
    password = os.environ.get("SMTP_PASSWORD", "")
    from_addr = os.environ.get("SMTP_FROM") or os.environ.get("EMAIL_REPLY_TO") or user
    starttls = os.environ.get("SMTP_STARTTLS", "true").lower() in ("1", "true", "yes")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = from_addr
    msg["To"] = to
    chosen_reply = reply_to or os.environ.get("EMAIL_REPLY_TO")
    if chosen_reply:
        msg["Reply-To"] = chosen_reply
    msg.set_content("This message is HTML. Open it in an email app that supports HTML.")
    msg.add_alternative(html, subtype="html")
    try:
        if starttls:
            with smtplib.SMTP(host, port, timeout=30) as smtp:
                smtp.ehlo()
                smtp.starttls(context=ssl.create_default_context())
                if user:
                    smtp.login(user, password)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP_SSL(host, port, timeout=30, context=ssl.create_default_context()) as smtp:
                if user:
                    smtp.login(user, password)
                smtp.send_message(msg)
    except Exception as e:
        logger.error("Email send error: %s", e)
        raise HTTPException(status_code=500, detail="Failed to send email") from None
    return None


# ---------- Password authentication ----------
MIN_PASSWORD_LENGTH = 8
MAX_LOGIN_ATTEMPTS = 5
MAX_ACCOUNT_ATTEMPTS = 10
MAX_FORGOT_PER_EMAIL = 5
MAX_FORGOT_PER_IP = 10
LOCKOUT_MINUTES = 15

def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False

def validate_password(password: str) -> str:
    pw = password or ""
    if len(pw) < MIN_PASSWORD_LENGTH:
        raise HTTPException(status_code=400, detail=f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
    return pw

async def issue_session(user_id: str, response: Response) -> str:
    token = pysecrets.token_urlsafe(32)
    hashed = hash_secret_token(token)
    expires = now_utc() + timedelta(days=7)
    await db.user_sessions.insert_one({
        "user_id": user_id,
        "session_token": hashed,
        "session_token_hash": hashed,
        # Keep the ISO string so existing readers stay compatible. The BSON
        # date is what the TTL index uses; Mongo TTL ignores string fields.
        "expires_at": expires.isoformat(),
        "expires_at_dt": expires,
        "created_at": now_utc().isoformat(),
    })
    set_session_cookie(response, token)
    return token

async def check_lockout(identifier: str):
    doc = await db.login_attempts.find_one({"identifier": identifier}, {"_id": 0})
    if not doc:
        return
    locked_until = doc.get("locked_until")
    if locked_until:
        lu = datetime.fromisoformat(locked_until)
        if lu > now_utc():
            mins = max(1, int((lu - now_utc()).total_seconds() // 60) + 1)
            raise HTTPException(status_code=429, detail=f"Too many failed attempts. Try again in {mins} minute(s).")

async def register_failed_attempt(identifier: str, limit: int = MAX_LOGIN_ATTEMPTS):
    doc = await db.login_attempts.find_one({"identifier": identifier}, {"_id": 0})
    attempts = (doc or {}).get("attempts", 0) + 1
    update = {"identifier": identifier, "attempts": attempts, "updated_at": now_utc().isoformat()}
    if attempts >= limit:
        update["locked_until"] = (now_utc() + timedelta(minutes=LOCKOUT_MINUTES)).isoformat()
        update["attempts"] = 0
    await db.login_attempts.update_one({"identifier": identifier}, {"$set": update}, upsert=True)

def client_ip(request: Request) -> str:
    """Last X-Forwarded-For hop is the one added by our own proxy, so it can't be spoofed."""
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        parts = [p.strip() for p in fwd.split(",") if p.strip()]
        if parts:
            return parts[-1]
    return request.client.host if request.client else "unknown"

@api_router.post("/auth/login")
async def password_login(payload: PasswordLogin, request: Request, response: Response):
    email = payload.email.strip().lower()
    ip = client_ip(request)
    identifier = f"{ip}:{email}"
    await check_lockout(identifier)
    await check_lockout(email)

    user = await db.users.find_one({"email": email}, {"_id": 0})
    if not user or not user.get("password_hash") or not verify_password(payload.password, user["password_hash"]):
        await register_failed_attempt(identifier)
        await register_failed_attempt(email, limit=MAX_ACCOUNT_ATTEMPTS)
        raise HTTPException(status_code=401, detail="Incorrect email or password")

    await db.login_attempts.delete_many({"identifier": {"$in": [identifier, email]}})
    await issue_session(user["user_id"], response)
    await db.users.update_one({"user_id": user["user_id"]}, {"$set": {"last_login_at": now_utc().isoformat(), "pending_invite": False}})
    user_doc = await db.users.find_one({"user_id": user["user_id"]}, {"_id": 0, "password_hash": 0})
    return {"user": publish_user(user_doc)}

@api_router.post("/auth/change-password")
async def change_password(payload: PasswordChange, request: Request, user: dict = Depends(get_current_user)):
    record = await db.users.find_one({"user_id": user["user_id"]}, {"_id": 0, "password_hash": 1})
    current_hash = (record or {}).get("password_hash")
    if current_hash and not verify_password(payload.current_password, current_hash):
        raise HTTPException(status_code=400, detail="Your current password is incorrect")
    new_pw = validate_password(payload.new_password)
    if current_hash and verify_password(new_pw, current_hash):
        raise HTTPException(status_code=400, detail="Pick a password you haven't used here before")
    await db.users.update_one({"user_id": user["user_id"]}, {"$set": {
        "password_hash": hash_password(new_pw),
        "must_change_password": False,
        "password_set_at": now_utc().isoformat(),
    }})
    current_token = session_token_from_request(request)
    keep = []
    if current_token:
        keep.extend([hash_secret_token(current_token), current_token])
    query = {"user_id": user["user_id"]}
    if keep:
        query["$nor"] = [
            {"session_token": {"$in": keep}},
            {"session_token_hash": {"$in": keep}},
        ]
    await db.user_sessions.delete_many(query)
    return {"ok": True}

@api_router.post("/auth/forgot-password")
async def forgot_password(payload: ForgotPassword, request: Request, background: BackgroundTasks):
    email = payload.email.strip().lower()
    ip = client_ip(request)
    ip_id = f"forgot-ip:{ip}"
    email_id = f"forgot-email:{email}"
    await check_lockout(ip_id)
    await check_lockout(email_id)
    await register_failed_attempt(ip_id, limit=MAX_FORGOT_PER_IP)
    await register_failed_attempt(email_id, limit=MAX_FORGOT_PER_EMAIL)
    user = await db.users.find_one({"email": email}, {"_id": 0, "user_id": 1, "name": 1, "email": 1})
    if user:
        await db.password_reset_tokens.delete_many({"user_id": user["user_id"], "used": False})
        token = pysecrets.token_urlsafe(32)
        hashed = hash_secret_token(token)
        await db.password_reset_tokens.insert_one({
            "token": hashed,
            "token_hash": hashed,
            "user_id": user["user_id"],
            "used": False,
            "created_at": now_utc(),
            "expires_at": now_utc() + timedelta(hours=1),
        })
        link = f"{APP_PUBLIC_URL}/reset-password?token={token}"
        html = (
            '<table role="presentation" width="100%"><tr><td style="padding:24px;font-family:Arial,sans-serif;color:#111">'
            f'<p style="font-size:15px">Hi {escape(user.get("name") or "there")},</p>'
            f'<p style="font-size:15px">We received a request to reset your {escape(EMAIL_FROM_NAME)} password. '
            'Use the button below within the next hour.</p>'
            f'<p><a href="{escape(link)}" style="display:inline-block;background:#111;color:#fff;'
            'padding:12px 20px;text-decoration:none;font-weight:bold">Reset your password</a></p>'
            '<p style="font-size:13px;color:#555">If you did not ask for this, you can ignore this email — '
            'your current password keeps working.</p>'
            f'<p style="font-size:12px;color:#888">Sent by {escape(EMAIL_FROM_NAME)}. '
            'We never ask for your password or card details by email.</p>'
            '</td></tr></table>'
        )
        async def deliver():
            try:
                await send_email(to=user["email"], subject=f"Reset your {EMAIL_FROM_NAME} password", html=html)
            except HTTPException as e:
                logger.error(f"Password reset email failed for {email}: {e.detail}")
        background.add_task(deliver)
    return {"ok": True, "message": "If that email is registered, a reset link is on its way."}

@api_router.post("/auth/reset-password")
async def reset_password(payload: ResetPassword):
    hashed = hash_secret_token(payload.token)
    doc = await db.password_reset_tokens.find_one({"token": hashed}, {"_id": 0})
    if not doc:
        doc = await db.password_reset_tokens.find_one({"token_hash": hashed}, {"_id": 0})
    if not doc:
        doc = await db.password_reset_tokens.find_one({"token": payload.token}, {"_id": 0})
    if not doc or doc.get("used"):
        raise HTTPException(status_code=400, detail="This reset link is no longer valid. Request a new one.")
    expires_at = doc["expires_at"]
    if isinstance(expires_at, str):
        expires_at = datetime.fromisoformat(expires_at)
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < now_utc():
        raise HTTPException(status_code=400, detail="This reset link has expired. Request a new one.")
    new_pw = validate_password(payload.new_password)
    await db.users.update_one({"user_id": doc["user_id"]}, {"$set": {
        "password_hash": hash_password(new_pw),
        "must_change_password": False,
        "password_set_at": now_utc().isoformat(),
    }})
    stored = doc.get("token") or hashed
    await db.password_reset_tokens.update_one({"token": stored}, {"$set": {"used": True}})
    if doc.get("token_hash"):
        await db.password_reset_tokens.update_one({"token_hash": doc["token_hash"]}, {"$set": {"used": True}})
    await db.user_sessions.delete_many({"user_id": doc["user_id"]})
    return {"ok": True}

async def seed_admin_password():
    admin_email = (os.environ.get("ADMIN_EMAIL") or "").strip().lower()
    admin_password = os.environ.get("ADMIN_PASSWORD")
    if not admin_email or not admin_password:
        return
    user = await db.users.find_one({"email": admin_email}, {"_id": 0, "user_id": 1, "password_hash": 1})
    if not user:
        user_id = f"user_{uuid.uuid4().hex[:12]}"
        await db.users.insert_one({
            "user_id": user_id, "email": admin_email, "name": "Administrator", "picture": None,
            "role": "admin", "face_enrolled": False, "face_descriptor": None, "face_photo_path": None,
            "shift_start": None, "shift_end": None, "break_max_minutes": 60, "timezone": DEFAULT_TZ,
            "tracking_mode": "duty_only", "password_hash": hash_password(admin_password),
            "must_change_password": False, "pending_invite": False, "created_at": now_utc().isoformat(),
        })
        logger.info(f"Seeded admin account {admin_email}")
    elif not user.get("password_hash"):
        await db.users.update_one({"email": admin_email}, {"$set": {
            "password_hash": hash_password(admin_password),
            "must_change_password": False,
            "role": "admin",
        }})
        logger.info(f"Set initial password for existing admin {admin_email}")

async def ensure_indexes():
    await db.users.create_index("email", unique=True)
    await db.employee_profiles.create_index("user_id", unique=True)
    await db.cron_runs.create_index("key", unique=True)
    await db.wishes.create_index([("to_user_id", 1), ("occasion_date", 1)])
    await db.password_reset_tokens.create_index("expires_at", expireAfterSeconds=0)
    await db.password_reset_tokens.create_index("token", unique=True)
    await db.login_attempts.create_index("identifier", unique=True)
    await db.user_sessions.create_index("session_token", unique=True)
    # TTL only deletes documents whose indexed field is a BSON date. Existing
    # sessions keep ISO-string expires_at; expires_at_dt is backfilled below.
    await db.user_sessions.create_index("expires_at_dt", expireAfterSeconds=0, name="user_sessions_ttl")
    await db.work_schedules.create_index("user_id", unique=True)
    await db.work_schedule_overrides.create_index([("user_id", 1), ("date", 1)], unique=True)
    await db.work_timing_audit.create_index([("user_id", 1), ("created_at", -1)])
    await db.branch_visibility_groups.create_index("group_id", unique=True)
    await db.chat_conversations.create_index("conversation_id", unique=True)
    await db.chat_conversations.create_index("pair_key", unique=True)
    await db.chat_conversations.create_index("participant_ids")
    await db.chat_conversations.create_index([("updated_at", -1)])
    await db.chat_messages.create_index("message_id", unique=True)
    await db.chat_messages.create_index([("conversation_id", 1), ("created_at", 1)])
    # TTL is a backstop for the message documents. It does not delete files or
    # embedded wish messages, and it only fires when created_at is a BSON date.
    # The chat-purge cron is what actually removes both.
    await db.chat_messages.create_index("created_at", expireAfterSeconds=7 * 24 * 60 * 60, name="chat_messages_ttl")
    await db.chat_blocks.create_index([("blocker_id", 1), ("blocked_id", 1)], unique=True)
    await db.chat_blocks.create_index("blocked_id")
    await db.chat_reports.create_index("report_id", unique=True)
    await db.chat_reports.create_index([("status", 1), ("created_at", -1)])
    await db.chat_rate_events.create_index([("user_id", 1), ("kind", 1), ("created_at", 1)])
    await db.visit_logs.create_index("visit_id", unique=True)
    await db.visit_logs.create_index([("user_id", 1), ("date", 1), ("visited_at", 1)])
    await db.visit_logs.create_index("date")
    await db.punch_receipts.create_index("client_punch_id", unique=True)
    await db.attendance.create_index("check_in_client_punch_id", unique=True, sparse=True)
    await db.attendance.create_index("check_out_client_punch_id", unique=True, sparse=True)
    await db.employee_documents.create_index("document_id", unique=True)
    await db.employee_documents.create_index([("user_id", 1), ("created_at", -1)])
    await db.document_requirements.create_index("requirement_id", unique=True)
    await db.document_requirements.create_index("key", unique=True)
    await db.announcement_reads.create_index([("announcement_id", 1), ("user_id", 1)], unique=True)
    await db.announcement_reads.create_index("user_id")
    await db.anomaly_alerts.create_index("alert_id", unique=True)
    await db.anomaly_alerts.create_index("incident_key", unique=True)
    await db.anomaly_alerts.create_index([("status", 1), ("date", -1)])
    await db.anomaly_alerts.create_index("user_id")
    await db.audit_log.create_index("audit_id", unique=True)
    await db.audit_log.create_index([("timestamp", -1)])
    await db.audit_log.create_index("actor_id")
    await db.audit_log.create_index("action")
    await db.attendance.create_index("check_in_device_id")
    await db.attendance.create_index("check_out_device_id")

# ---------- File Serving ----------
@api_router.get("/files/{path:path}")
async def download_file(path: str, request: Request):
    viewer = await get_session_user(request)
    parts = path.split("/")
    if len(parts) < 3 or parts[0] != APP_NAME:
        raise HTTPException(status_code=404, detail="File not found")
    if photo_access.is_restricted_photo_path(path):
        # Profile pictures and punch photos are super-admin only, including
        # the person's own avatar, enrolment, selfie, visit, and alert photo.
        if viewer.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Not allowed")
    elif parts[1] == "chat":
        # Stricter than other photos: the two people in the thread, and an admin.
        # A sub-admin who is not one of those two is refused, even if they manage them.
        await authorize_chat_photo(viewer["user_id"], parts[2])
    elif parts[1] != "avatars" and parts[2] != viewer["user_id"]:
        if viewer.get("role") not in ("admin", "sub_admin"):
            raise HTTPException(status_code=403, detail="Not allowed")
        if viewer["role"] == "sub_admin":
            await ensure_in_scope(viewer, parts[2])
    try:
        data, content_type = get_object(path)
    except Exception:
        raise HTTPException(status_code=404, detail="File not found") from None
    return Response(content=data, media_type=content_type)

# ---------- Work timings ----------
def _checked(fn, *args):
    try:
        return fn(*args)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None

def _parse_day(value: str) -> ddate:
    try:
        return ddate.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=400, detail="Use a YYYY-MM-DD date") from None

async def load_resolution(users: dict, dates: list):
    """user_id -> (day -> DayTiming). One schedule read and one override read."""
    ids = [uid for uid in users if uid]
    if not ids:
        def empty(uid, day: ddate) -> DayTiming:
            u = users.get(uid) or {}
            return resolve_day(day, None, None, u.get("shift_start"), u.get("shift_end"))
        return empty
    scheds = {s["user_id"]: s for s in await db.work_schedules.find(
        {"user_id": {"$in": ids}}, {"_id": 0}).to_list(len(ids))}
    ovs = {}
    unique_dates = list({d for d in dates if d})
    if unique_dates:
        found = await db.work_schedule_overrides.find(
            {"user_id": {"$in": ids}, "date": {"$in": unique_dates}}, {"_id": 0}
        ).to_list(max(len(ids) * len(unique_dates), 1))
        ovs = {(o["user_id"], o["date"]): o for o in found}

    def resolve(uid, day: ddate) -> DayTiming:
        u = users.get(uid) or {}
        return resolve_day(
            day, scheds.get(uid), ovs.get((uid, day.isoformat())),
            u.get("shift_start"), u.get("shift_end"),
        )
    return resolve

async def timing_for_user(user: dict, day: ddate) -> DayTiming:
    resolve = await load_resolution({user["user_id"]: user}, [day.isoformat()])
    return resolve(user["user_id"], day)

def timing_public(timing: DayTiming):
    return timing.public() if timing.uses_schedule else None

def timing_csv(timing: Optional[dict]) -> str:
    if not timing:
        return ""
    if timing.get("off") or not timing.get("working"):
        return "Off"
    br = f" break {timing['break_minutes']}m" if timing.get("break_minutes") is not None else ""
    return f"{timing.get('start')}-{timing.get('end')}{br}"

async def ensure_can_edit_timing(actor: dict, target_id: str) -> dict:
    target = await db.users.find_one(
        {"user_id": target_id}, {"_id": 0, "face_descriptor": 0, "password_hash": 0}
    )
    if not target:
        raise HTTPException(status_code=404, detail="Employee not found")
    scope = await scoped_user_ids(actor)
    reason = manager_may_edit(actor, target, scope is None or target_id in scope)
    if reason:
        raise HTTPException(status_code=403, detail=reason)
    return target

async def record_timing_change(actor: dict, target: dict, action: str, summary: str):
    await db.work_timing_audit.insert_one({
        "audit_id": f"wta_{uuid.uuid4().hex[:12]}",
        "actor_id": actor["user_id"],
        "actor_name": actor.get("name"),
        "actor_role": actor.get("role"),
        "user_id": target["user_id"],
        "target_name": target.get("name") or target.get("email") or target["user_id"],
        "action": action,
        "summary": summary,
        "created_at": now_utc().isoformat(),
    })
    await log_activity(actor, action, target.get("name") or target["user_id"], summary,
                       entity_type="work_timing", entity_id=target["user_id"],
                       target_user_id=target["user_id"], changes={"summary": summary})

async def save_week(actor: dict, target: dict, grace: int, week: dict, action: str, summary: str):
    await db.work_schedules.update_one(
        {"user_id": target["user_id"]},
        {"$set": {
            "user_id": target["user_id"],
            "grace_minutes": 0,
            "week": week,
            "updated_at": now_utc().isoformat(),
            "updated_by": actor["user_id"],
        }},
        upsert=True,
    )
    await record_timing_change(actor, target, action, summary)

async def timing_targets(actor: dict, user_ids: Optional[List[str]], site: Optional[str], department: Optional[str]):
    clauses = []
    ids = [uid for uid in (user_ids or []) if uid]
    site = (site or "").strip()
    department = (department or "").strip()
    if ids:
        clauses.append({"user_id": {"$in": ids}})
    if site or department:
        match = {}
        if site:
            match["site"] = site
        if department:
            match["department"] = department
        clauses.append(match)
    if not clauses:
        raise HTTPException(status_code=400, detail="Choose employees, a branch, or a department")
    query = clauses[0] if len(clauses) == 1 else {"$or": clauses}
    found = await db.users.find(
        query, {"_id": 0, "user_id": 1, "name": 1, "role": 1, "email": 1}
    ).to_list(5000)
    uniq = {u["user_id"]: u for u in found}
    if not uniq:
        raise HTTPException(status_code=400, detail="No employees matched")
    scope = await scoped_user_ids(actor)
    allowed, skipped = split_editable(actor, uniq.values(), scope)
    if not allowed:
        detail = skipped[0]["reason"] if len(skipped) == 1 else "None of those employees are in your team"
        raise HTTPException(status_code=403, detail=detail)
    return allowed, skipped

async def work_timing_view(target: dict) -> dict:
    sched = await db.work_schedules.find_one({"user_id": target["user_id"]}, {"_id": 0})
    overrides = await db.work_schedule_overrides.find(
        {"user_id": target["user_id"]}, {"_id": 0}
    ).sort("date", -1).to_list(500)
    audit = await db.work_timing_audit.find(
        {"user_id": target["user_id"]}, {"_id": 0}
    ).sort("created_at", -1).to_list(12)
    schedule = None
    if sched and sched.get("week"):
        schedule = {
            "week": sched.get("week") or {},
            "updated_at": sched.get("updated_at"),
            "updated_by": sched.get("updated_by"),
        }
    return {
        "user_id": target["user_id"],
        "name": target.get("name"),
        "legacy_shift": {"start": target.get("shift_start"), "end": target.get("shift_end")},
        "schedule": schedule,
        "overrides": [{
            "date": o.get("date"), "working": bool(o.get("working")),
            "start": o.get("start"), "end": o.get("end"), "break_minutes": o.get("break_minutes"),
            "updated_at": o.get("updated_at"), "updated_by": o.get("updated_by"),
        } for o in overrides],
        "audit": audit,
    }

# ---------- Offline punch idempotency ----------
PUNCH_ID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
OFFLINE_MAX_FUTURE = timedelta(minutes=2)
OFFLINE_MAX_AGE = timedelta(days=7)

def normalize_punch_id(raw: Optional[str]) -> Optional[str]:
    if raw is None:
        return None
    value = str(raw).strip()
    if not value:
        return None
    if not PUNCH_ID_RE.match(value):
        raise HTTPException(status_code=400, detail="client_punch_id must be a UUID")
    return value.lower()

def resolve_offline_time(client_timestamp: Optional[str], offline_sync: bool) -> tuple:
    """(punch_time_utc, offline_synced). Online punches keep server time."""
    server = now_utc()
    if not offline_sync:
        return server, False
    raw = (client_timestamp or "").strip()
    if not raw:
        raise HTTPException(status_code=400, detail="client_timestamp is required for an offline punch")
    try:
        captured = parse_iso(raw)
    except Exception:
        raise HTTPException(status_code=400, detail="client_timestamp must be an ISO-8601 date-time") from None
    if captured > server + OFFLINE_MAX_FUTURE:
        raise HTTPException(status_code=400, detail="Punch time is too far in the future")
    if captured < server - OFFLINE_MAX_AGE:
        raise HTTPException(status_code=400, detail="Punch time is too old to sync")
    # A phone clock a few seconds ahead must not block the later check-out.
    if captured > server:
        captured = server
    return captured, True

def punch_local_date(user: dict, punched: datetime) -> str:
    tz = ZoneInfo(user.get("timezone") or DEFAULT_TZ)
    return punched.astimezone(tz).date().isoformat()

def offline_fields(offline: bool, punched: datetime, synced_at: str) -> dict:
    if not offline:
        return {}
    return {
        "offline_synced": True,
        "client_timestamp": punched.isoformat(),
        "synced_at": synced_at,
    }

async def load_punch_receipt(user: dict, punch_id: Optional[str], kind: str):
    if not punch_id:
        return None
    existing = await db.punch_receipts.find_one({"client_punch_id": punch_id}, {"_id": 0})
    if not existing:
        return None
    if existing.get("user_id") != user["user_id"] or existing.get("kind") != kind:
        raise HTTPException(status_code=409, detail="This punch id was already used")
    if existing.get("result"):
        return {**existing["result"], "replayed": True}
    return None

async def save_punch_receipt(user: dict, punch_id: Optional[str], kind: str, result: dict):
    if not punch_id:
        return
    try:
        await db.punch_receipts.insert_one({
            "client_punch_id": punch_id,
            "user_id": user["user_id"],
            "kind": kind,
            "result": result,
            "created_at": now_utc().isoformat(),
        })
    except DuplicateKeyError:
        pass

async def find_attendance_by_punch(user_id: str, field: str, punch_id: str):
    return await db.attendance.find_one({"user_id": user_id, field: punch_id}, {"_id": 0})

def checkin_result(rec: dict) -> dict:
    result = {"ok": True, "record_id": rec["record_id"], "late_by_minutes": rec.get("late_by_minutes")}
    if rec.get("offline_synced") and rec.get("check_in_client_punch_id"):
        result["offline_synced"] = True
        result["synced_at"] = rec.get("synced_at")
        result["client_timestamp"] = rec.get("client_timestamp")
    return result

def checkout_result(rec: dict) -> dict:
    result = {
        "ok": True,
        "duration_minutes": rec.get("duration_minutes"),
        "net_work_minutes": rec.get("net_work_minutes"),
        "over_break": bool(rec.get("over_break")),
    }
    if rec.get("check_out_offline_synced"):
        result["offline_synced"] = True
        result["synced_at"] = rec.get("check_out_synced_at")
        result["client_timestamp"] = rec.get("check_out_client_timestamp")
    return result

async def replay_checkin(user: dict, punch_id: Optional[str]):
    hit = await load_punch_receipt(user, punch_id, "checkin")
    if hit:
        return hit
    if not punch_id:
        return None
    prior = await find_attendance_by_punch(user["user_id"], "check_in_client_punch_id", punch_id)
    if not prior:
        return None
    result = checkin_result(prior)
    await save_punch_receipt(user, punch_id, "checkin", result)
    return {**result, "replayed": True}

async def replay_checkout(user: dict, punch_id: Optional[str]):
    hit = await load_punch_receipt(user, punch_id, "checkout")
    if hit:
        return hit
    if not punch_id:
        return None
    prior = await find_attendance_by_punch(user["user_id"], "check_out_client_punch_id", punch_id)
    if not prior:
        return None
    result = checkout_result(prior)
    await save_punch_receipt(user, punch_id, "checkout", result)
    return {**result, "replayed": True}

def break_result(brk: dict, end: bool = False) -> dict:
    result = {"ok": True, "break_id": brk.get("break_id")}
    if end:
        result["duration_minutes"] = brk.get("duration_minutes")
    flag = "end_offline_synced" if end else "start_offline_synced"
    if brk.get(flag):
        result["offline_synced"] = True
        result["synced_at"] = brk.get("end_synced_at" if end else "start_synced_at")
        result["client_timestamp"] = brk.get("end_client_timestamp" if end else "start_client_timestamp")
    return result

async def replay_break(user: dict, punch_id: Optional[str], kind: str):
    hit = await load_punch_receipt(user, punch_id, kind)
    if hit:
        return hit
    if not punch_id:
        return None
    field = "start_client_punch_id" if kind == "break_start" else "end_client_punch_id"
    prior = await db.attendance.find_one(
        {"user_id": user["user_id"], f"breaks.{field}": punch_id}, {"_id": 0}
    )
    if not prior:
        return None
    for brk in prior.get("breaks") or []:
        if brk.get(field) == punch_id:
            result = break_result(brk, end=kind == "break_end")
            if kind == "break_end":
                result["total_break_minutes"] = prior.get("total_break_minutes")
                result["over_break"] = bool(prior.get("over_break"))
            await save_punch_receipt(user, punch_id, kind, result)
            return {**result, "replayed": True}
    return None

async def note_offline_punch(user: dict, kind: str, punched: datetime, synced_at: str):
    label = {"checkin": "check-in", "checkout": "check-out", "break_start": "break start", "break_end": "break end"}.get(kind, kind)
    await log_activity(
        user, "offline_punch_synced", user.get("name") or user["user_id"],
        f"{label} captured {punched.isoformat()} synced {synced_at}",
    )

# ---------- Attendance ----------
def require_selfie(image_b64: str, detail: Optional[str] = None):
    raw = (image_b64 or "").split(",", 1)[-1]
    if len(raw) < 200:
        raise HTTPException(status_code=400, detail=detail or "Please take a selfie to check in or out.")

def face_client_fields(user: dict) -> dict:
    """What Dashboard and Profile should believe about enrolment.

    Only a valid 512-d numeric vector counts as InsightFace-enrolled. A legacy
    128-d list, a missing descriptor, or a junk vector is reported as not
    enrolled so the person is asked to enroll again. ``face_needs_reenroll``
    is the same case when they already have a saved vector, photo, or flag.
    """
    raw = user.get("face_descriptor")
    enrolled = punch_photos.insightface_embedding(raw) is not None
    has_vector = isinstance(raw, (list, tuple)) and len(raw) > 0
    has_photo = bool(user.get("face_photo_path"))
    stored = user.get("face_enrolled") is True
    return {
        "face_enrolled": enrolled,
        "face_needs_reenroll": (not enrolled) and (has_vector or has_photo or stored),
    }


def publish_user(user: dict) -> dict:
    """Client view of a user document. The descriptor never leaves the server."""
    user.update(face_client_fields(user))
    user.pop("face_descriptor", None)
    user.pop("password_hash", None)
    user.setdefault("can_mark_proxy_attendance", False)
    user.setdefault("proxy_attendance_all_branches", False)
    return user


def _enrolled_descriptor(user: dict):
    """Normalised 512-d enrolment used to verify a punch, or None.

    The stored ``face_enrolled`` flag is ignored on purpose. It stays true for
    legacy 128-d rows, and a punch must not treat that as a match target.
    A real 512-d vector is used even when the flag was left false. Anything
    else skips InsightFace and the selfie is kept, the same as someone who
    has not enrolled.
    """
    raw = user.get("face_descriptor")
    embedding = punch_photos.insightface_embedding(raw)
    if embedding is None and (user.get("face_enrolled") or (isinstance(raw, (list, tuple)) and len(raw) > 0)):
        logger.info(
            "Face verification skipped for %s: descriptor is %s, not a 512-d InsightFace embedding",
            user.get("user_id"),
            f"length {len(raw)}" if isinstance(raw, (list, tuple)) else ("missing" if raw is None else type(raw).__name__),
        )
    return embedding

async def prepare_punch_photo(user: dict, image_b64: Optional[str], kind: str, detail: Optional[str] = None):
    """Verify an enrolled face in memory. Write a JPEG only when the check is not clean.

    Someone who is not InsightFace-enrolled (no descriptor, or a legacy 128-d
    vector), or a server with recognition turned off or failing to load, still
    stores the selfie and records no match. A valid 512-d embedding always
    runs the check. A clean match drops the image bytes and keeps the score.
    """
    require_selfie(image_b64 or "", detail)
    prefix = punch_photos.KIND_PREFIX[kind]
    descriptor = _enrolled_descriptor(user)
    verifier = face_engine.current_verifier() if descriptor is not None else None
    if descriptor is not None and verifier is None:
        logger.info(
            "Face verification skipped for %s: InsightFace is off or failed to load; keeping the selfie",
            user.get("user_id"),
        )
    if verifier is None or descriptor is None:
        return upload_face_image(user["user_id"], image_b64, kind), {}
    try:
        raw = face_engine.image_bytes(image_b64)
        view = await asyncio.to_thread(verifier.inspect, raw)
    except Exception:
        logger.warning("Face check failed open for %s; keeping the selfie", user.get("user_id"), exc_info=True)
        return upload_face_image(user["user_id"], image_b64, kind), {}
    decision = punch_photos.decide_observation(view, descriptor)
    path = upload_face_image(user["user_id"], image_b64, kind) if decision["store_photo"] else None
    return path, punch_photos.verification_fields(prefix, decision)

def require_break_proof(payload: BreakRequest):
    """Selfie and coordinates are required. The branch geofence is not re-checked.

    The server decides afterwards whether the selfie file is kept.
    """
    if payload.lat is None or payload.lng is None:
        raise HTTPException(status_code=400, detail="Precise location is required to start or end a break.")
    require_selfie(payload.image_b64 or "", "Please take a selfie to start or end a break.")

def break_cap_minutes(user: dict) -> int:
    raw = user.get("break_max_minutes")
    if raw is None:
        return 60
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 60

def break_cap_crossed(previous: int, total: int, cap: int, already_notified: bool) -> bool:
    """True only the first time the session total moves from within the cap to over it."""
    return (not already_notified) and previous <= cap < total

CHECKIN_ENROLLMENT_REQUIRED = (
    "Face enrollment is required before punching in. Please enroll your face first."
)

def require_checkin_enrollment(user: dict) -> None:
    """Block a new check-in when InsightFace is on and this person has no 512-d embedding.

    Admins are exempt: they manage the system and are not required to enroll.
    sub_admin and employee still are. A legacy 128-d vector does not count.
    Checkout and ending a break stay open so a shift that is already running
    can still close. When recognition is switched off, or the model failed to
    load, check-in keeps the selfie fallback.
    """
    if user.get("role") == "admin":
        return
    if not face_engine.enabled():
        return
    if face_engine.current_verifier() is None:
        return
    if punch_photos.insightface_embedding(user.get("face_descriptor")) is None:
        raise HTTPException(status_code=400, detail=CHECKIN_ENROLLMENT_REQUIRED)

@api_router.post("/attendance/checkin")
async def check_in(payload: CheckRequest, user: dict = Depends(get_current_user)):
    punch_id = normalize_punch_id(payload.client_punch_id)
    replay = await replay_checkin(user, punch_id)
    if replay:
        return replay
    require_selfie(payload.image_b64)
    punched, offline = resolve_offline_time(payload.client_timestamp, payload.offline_sync)
    synced_at = now_utc().isoformat()

    active = await db.attendance.find_one(
        {"user_id": user["user_id"], "check_out": None}, {"_id": 0},
        sort=[("check_in", -1)]
    )
    if active:
        raise HTTPException(status_code=400, detail="Already checked in")
    require_checkin_enrollment(user)
    branch = await enforce_geofence(user, payload.lat, payload.lng, payload.accuracy, "in")

    today = punch_local_date(user, punched)
    check_in_iso = punched.isoformat()
    timing = await timing_for_user(user, ddate.fromisoformat(today))
    if timing.uses_schedule:
        late_by = late_minutes(punched, ddate.fromisoformat(today), timing, user.get("timezone") or DEFAULT_TZ)
    else:
        late_by = compute_late_minutes(check_in_iso, user)
    photo_path, photo_meta = await prepare_punch_photo(user, payload.image_b64, "checkin")
    record_id = f"att_{uuid.uuid4().hex[:12]}"
    doc = {
        "record_id": record_id,
        "user_id": user["user_id"],
        "date": today,
        "check_in": check_in_iso,
        "check_in_lat": payload.lat,
        "check_in_lng": payload.lng,
        "check_in_accuracy": payload.accuracy,
        "check_in_photo_path": photo_path,
        **photo_meta,
        "check_in_branch": branch,
        "check_out": None,
        "status": "on_duty",
        "breaks": [],
        "total_break_minutes": 0,
        "on_break": False,
        "late_by_minutes": late_by,
        **offline_fields(offline, punched, synced_at),
    }
    device_id = anomalies.normalize_device_id(payload.device_id)
    if device_id:
        doc["check_in_device_id"] = device_id
    if punch_id:
        doc["check_in_client_punch_id"] = punch_id
    try:
        await db.attendance.insert_one(doc)
    except DuplicateKeyError:
        replay = await replay_checkin(user, punch_id)
        if replay:
            return replay
        raise
    await db.locations.insert_one({
        "ping_id": f"ping_{uuid.uuid4().hex[:12]}",
        "user_id": user["user_id"],
        "record_id": record_id,
        "date": today,
        "lat": payload.lat,
        "lng": payload.lng,
        "accuracy": payload.accuracy,
        "timestamp": check_in_iso,
        "source": "check_in",
        "excluded": False,
        "exclude_reason": None,
    })
    result = {"ok": True, "record_id": record_id, "late_by_minutes": late_by}
    if offline:
        result["offline_synced"] = True
        result["synced_at"] = synced_at
        result["client_timestamp"] = check_in_iso
        await note_offline_punch(user, "checkin", punched, synced_at)
    await save_punch_receipt(user, punch_id, "checkin", result)
    await note_punch_anomalies(user, record_id)
    return result

@api_router.post("/attendance/checkout")
async def check_out(payload: CheckRequest, user: dict = Depends(get_current_user)):
    punch_id = normalize_punch_id(payload.client_punch_id)
    replay = await replay_checkout(user, punch_id)
    if replay:
        return replay
    require_selfie(payload.image_b64)
    punched, offline = resolve_offline_time(payload.client_timestamp, payload.offline_sync)
    synced_at = now_utc().isoformat()

    active = await db.attendance.find_one(
        {"user_id": user["user_id"], "check_out": None}, {"_id": 0},
        sort=[("check_in", -1)]
    )
    if not active:
        raise HTTPException(status_code=400, detail="No active check-in")
    if active.get("on_break"):
        raise HTTPException(status_code=400, detail="You are currently on break. End break before checking out.")
    check_in_dt = parse_iso(active["check_in"])
    if punched < check_in_dt:
        raise HTTPException(status_code=400, detail="Punch time is before check-in")
    branch = await enforce_geofence(user, payload.lat, payload.lng, payload.accuracy, "out")

    photo_path, photo_meta = await prepare_punch_photo(user, payload.image_b64, "checkout")
    out_dt = punched
    tz_name = user.get("timezone") or DEFAULT_TZ
    day = ddate.fromisoformat(active["date"]) if active.get("date") else user_local_now(user).date()
    timing = await timing_for_user(user, day)
    cap_start, cap_end = cap_shift(timing, user.get("shift_start"), user.get("shift_end"))
    auto_closed = out_dt > session_cap(active["check_in"], tz_name, None, None)
    if auto_closed:
        out_dt = session_cap(active["check_in"], tz_name, cap_start, cap_end)
    break_minutes = int(active.get("total_break_minutes", 0))
    calc = compute_session(active["check_in"], out_dt.isoformat(), break_minutes, user.get("shift_start"), user.get("shift_end"))
    total_minutes, net_minutes = calc["duration_minutes"], calc["net_work_minutes"]
    break_max_raw = user.get("break_max_minutes")
    break_max = int(break_max_raw) if break_max_raw is not None else 60
    over_break = break_minutes > break_max

    updates = {
        "check_out": out_dt.isoformat(),
        "check_out_lat": payload.lat,
        "check_out_lng": payload.lng,
        "check_out_accuracy": payload.accuracy,
        "check_out_photo_path": photo_path,
        **photo_meta,
        "check_out_branch": branch,
        "status": "off_duty",
        "duration_minutes": total_minutes,
        "net_work_minutes": net_minutes,
        "overtime_minutes": calc["overtime_minutes"],
        "over_cap": calc["over_cap"],
        "auto_closed": auto_closed,
        "auto_close_reason": "missed checkout (checked out on a later day)" if auto_closed else None,
        "over_break": over_break,
        **({"early_by_minutes": early_minutes(out_dt, day, timing, tz_name)} if timing.uses_schedule else {}),
    }
    if punch_id:
        updates["check_out_client_punch_id"] = punch_id
    device_id = anomalies.normalize_device_id(payload.device_id)
    if device_id:
        updates["check_out_device_id"] = device_id
    if offline:
        updates["offline_synced"] = True
        updates["check_out_offline_synced"] = True
        updates["check_out_client_timestamp"] = punched.isoformat()
        updates["check_out_synced_at"] = synced_at
    filt = {"record_id": active["record_id"], "check_out": None}
    res = await db.attendance.update_one(filt, {"$set": updates})
    if res is not None and res.modified_count == 0:
        replay = await replay_checkout(user, punch_id)
        if replay:
            return replay
        raise HTTPException(status_code=400, detail="No active check-in")
    await db.locations.insert_one({
        "ping_id": f"ping_{uuid.uuid4().hex[:12]}",
        "user_id": user["user_id"],
        "record_id": active["record_id"],
        "date": active["date"],
        "lat": payload.lat,
        "lng": payload.lng,
        "accuracy": payload.accuracy,
        "timestamp": out_dt.isoformat(),
        "source": "check_out",
        "excluded": False,
        "exclude_reason": None,
    })
    await resolve_alerts({"record_id": active["record_id"], "resolved_at": None}, out_dt.isoformat(), "checked out")
    result = {"ok": True, "duration_minutes": total_minutes, "net_work_minutes": net_minutes, "over_break": over_break}
    if offline:
        result["offline_synced"] = True
        result["synced_at"] = synced_at
        result["client_timestamp"] = punched.isoformat()
        await note_offline_punch(user, "checkout", punched, synced_at)
    await save_punch_receipt(user, punch_id, "checkout", result)
    await note_punch_anomalies(user, active["record_id"])
    return result

# ---------- Breaks ----------
async def notify_over_break(user: dict, total: int, cap: int):
    """Push sub-admins who cover this person once the day's break total crosses the cap.

    Coverage is the same scoped_user_ids / manager_id set used everywhere else.
    Devices with the reminders preference turned off are skipped. Full admins
    are not added here; payroll and the rest of the admin surface stay as they are.
    """
    subs = await db.push_subscriptions.find({"reminders": {"$ne": False}}, {"_id": 0}).to_list(5000)
    if not subs:
        return
    managers = await db.users.find(
        {"user_id": {"$in": list({x["user_id"] for x in subs})}, "role": "sub_admin"},
        {"_id": 0},
    ).to_list(500)
    allowed = set()
    for manager in managers:
        ids = await scoped_user_ids(manager)
        if ids is not None and user.get("user_id") in ids:
            allowed.add(manager["user_id"])
    targets = [sub for sub in subs if sub["user_id"] in allowed]
    if not targets:
        return
    name = user.get("name") or user.get("email") or "Employee"
    branch = user.get("site") or "No branch"
    await push_to_subscriptions(targets, {
        "title": f"{name} is over the break limit",
        "body": f"{name} · {branch} · {total} min break (limit {cap})",
        "tag": f"over-break-{user.get('user_id')}-{user_local_today(user)}",
        "url": PUSH_URL["over_break"],
        "employee_name": name,
        "branch": branch,
        "minutes": total,
    })
    logger.info(f"Over-break push for {user.get('user_id')} ({total} min, limit {cap})")

async def notify_over_break_safe(user: dict, total: int, cap: int):
    try:
        await notify_over_break(user, total, cap)
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"Over-break push failed for {user.get('user_id')}: {type(exc).__name__}")

@api_router.post("/attendance/break/start")
async def break_start(payload: BreakRequest, user: dict = Depends(get_current_user)):
    punch_id = normalize_punch_id(payload.client_punch_id)
    replay = await replay_break(user, punch_id, "break_start")
    if replay:
        return replay
    active = await db.attendance.find_one(
        {"user_id": user["user_id"], "check_out": None}, {"_id": 0},
        sort=[("check_in", -1)]
    )
    if not active:
        raise HTTPException(status_code=400, detail="Not currently on duty")
    if active.get("on_break"):
        raise HTTPException(status_code=400, detail="Already on break")
    require_break_proof(payload)
    punched, offline = resolve_offline_time(payload.client_timestamp, payload.offline_sync)
    if punched < parse_iso(active["check_in"]):
        raise HTTPException(status_code=400, detail="Punch time is before check-in")
    synced_at = now_utc().isoformat()

    photo_path, photo_meta = await prepare_punch_photo(
        user, payload.image_b64, "break_start",
        "Please take a selfie to start or end a break.",
    )
    break_id = f"brk_{uuid.uuid4().hex[:10]}"
    brk = {
        "break_id": break_id,
        "start": punched.isoformat(),
        "end": None,
        "duration_minutes": None,
        "start_lat": payload.lat,
        "start_lng": payload.lng,
        "start_accuracy": payload.accuracy,
        "start_photo_path": photo_path,
        **photo_meta,
        "end_lat": None,
        "end_lng": None,
        "end_accuracy": None,
        "end_photo_path": None,
    }
    device_id = anomalies.normalize_device_id(payload.device_id)
    if device_id:
        brk["start_device_id"] = device_id
    if punch_id:
        brk["start_client_punch_id"] = punch_id
    if offline:
        brk["start_offline_synced"] = True
        brk["start_client_timestamp"] = punched.isoformat()
        brk["start_synced_at"] = synced_at
    sets = {"on_break": True}
    if offline:
        sets["offline_synced"] = True
    res = await db.attendance.update_one(
        {"record_id": active["record_id"], "on_break": {"$ne": True}, "check_out": None},
        {"$push": {"breaks": brk}, "$set": sets},
    )
    if res is not None and res.modified_count == 0:
        replay = await replay_break(user, punch_id, "break_start")
        if replay:
            return replay
        raise HTTPException(status_code=400, detail="Already on break")
    result = {"ok": True, "break_id": break_id}
    if offline:
        result["offline_synced"] = True
        result["synced_at"] = synced_at
        result["client_timestamp"] = punched.isoformat()
        await note_offline_punch(user, "break_start", punched, synced_at)
    await save_punch_receipt(user, punch_id, "break_start", result)
    await note_punch_anomalies(user, active["record_id"])
    return result

@api_router.post("/attendance/break/end")
async def break_end(payload: BreakRequest, user: dict = Depends(get_current_user)):
    punch_id = normalize_punch_id(payload.client_punch_id)
    replay = await replay_break(user, punch_id, "break_end")
    if replay:
        return replay
    active = await db.attendance.find_one(
        {"user_id": user["user_id"], "check_out": None}, {"_id": 0},
        sort=[("check_in", -1)]
    )
    if not active:
        raise HTTPException(status_code=400, detail="Not currently on duty")
    if not active.get("on_break"):
        raise HTTPException(status_code=400, detail="Not currently on break")

    breaks = active.get("breaks", [])
    if not breaks:
        raise HTTPException(status_code=400, detail="No active break")
    # find last open break
    last = None
    for i in range(len(breaks) - 1, -1, -1):
        if breaks[i].get("end") is None:
            last = i
            break
    if last is None:
        raise HTTPException(status_code=400, detail="No open break")
    require_break_proof(payload)
    punched, offline = resolve_offline_time(payload.client_timestamp, payload.offline_sync)
    synced_at = now_utc().isoformat()

    photo_path, photo_meta = await prepare_punch_photo(
        user, payload.image_b64, "break_end",
        "Please take a selfie to start or end a break.",
    )
    start_dt = parse_iso(breaks[last]["start"])
    if punched < start_dt:
        raise HTTPException(status_code=400, detail="Punch time is before the break started")
    end_dt = punched
    mins = int((end_dt - start_dt).total_seconds() // 60)

    breaks[last]["end"] = end_dt.isoformat()
    breaks[last]["end_lat"] = payload.lat
    breaks[last]["end_lng"] = payload.lng
    breaks[last]["end_accuracy"] = payload.accuracy
    breaks[last]["end_photo_path"] = photo_path
    breaks[last].update(photo_meta)
    breaks[last]["duration_minutes"] = mins
    if punch_id:
        breaks[last]["end_client_punch_id"] = punch_id
    device_id = anomalies.normalize_device_id(payload.device_id)
    if device_id:
        breaks[last]["end_device_id"] = device_id
    if offline:
        breaks[last]["end_offline_synced"] = True
        breaks[last]["end_client_timestamp"] = punched.isoformat()
        breaks[last]["end_synced_at"] = synced_at
    total = sum((b.get("duration_minutes") or 0) for b in breaks)
    previous = int(active.get("total_break_minutes") or 0)
    cap = break_cap_minutes(user)
    over = total > cap
    notify = break_cap_crossed(previous, total, cap, bool(active.get("over_break_notified")))
    updates = {"breaks": breaks, "on_break": False, "total_break_minutes": total, "over_break": over}
    if notify:
        updates["over_break_notified"] = True
    if offline:
        updates["offline_synced"] = True
    res = await db.attendance.update_one(
        {"record_id": active["record_id"], "on_break": True, "check_out": None},
        {"$set": updates},
    )
    if res is not None and res.modified_count == 0:
        replay = await replay_break(user, punch_id, "break_end")
        if replay:
            return replay
        raise HTTPException(status_code=400, detail="Not currently on break")
    if notify:
        await notify_over_break_safe(user, total, cap)
    result = {"ok": True, "duration_minutes": mins, "total_break_minutes": total, "over_break": over, "break_id": breaks[last].get("break_id")}
    if offline:
        result["offline_synced"] = True
        result["synced_at"] = synced_at
        result["client_timestamp"] = punched.isoformat()
        await note_offline_punch(user, "break_end", punched, synced_at)
    await save_punch_receipt(user, punch_id, "break_end", result)
    await note_punch_anomalies(user, active["record_id"])
    return result

@api_router.get("/attendance/geofence")
async def my_geofence(user: dict = Depends(get_current_user)):
    branches = await geofenced_branches()
    return {
        "field_staff": bool(user.get("field_staff")),
        "tolerance_m": GEOFENCE_ACCURACY_TOLERANCE_M,
        "branches": [{k: b.get(k) for k in ("unit_id", "name", "address", "lat", "lng", "radius_m")} for b in branches],
    }

@api_router.get("/attendance/today")
async def attendance_today(user: dict = Depends(get_current_user)):
    today = user_local_today(user)
    active = await db.attendance.find_one(
        {"user_id": user["user_id"], "check_out": None}, {"_id": 0},
        sort=[("check_in", -1)]
    )
    records = await db.attendance.find(
        {"user_id": user["user_id"], "date": today}, {"_id": 0}
    ).sort("check_in", 1).to_list(100)
    timing = await timing_for_user(user, ddate.fromisoformat(today))
    return {"active": active, "today_records": records, "timing": timing_public(timing)}

@api_router.get("/attendance/me")
async def attendance_history(user: dict = Depends(get_current_user), limit: int = 60):
    records = await db.attendance.find(
        {"user_id": user["user_id"]}, {"_id": 0}
    ).sort("check_in", -1).to_list(limit)
    return {"records": records}

# ---------- Location ----------
@api_router.post("/location/ping")
async def location_ping(payload: LocationPing, user: dict = Depends(get_current_user)):
    active = await db.attendance.find_one(
        {"user_id": user["user_id"], "check_out": None}, {"_id": 0},
        sort=[("check_in", -1)]
    )
    if not active:
        raise HTTPException(status_code=400, detail="Not currently on duty")
    if active.get("on_break"):
        return {"ok": False, "skipped": True, "reason": "on_break"}
    # Worse than 500 m is not a fix we can use. Do not store it.
    # Milder coarse readings and impossible jumps are stored with a flag
    # so the raw point remains, and the map leaves them off the line.
    if payload.accuracy is not None and payload.accuracy > ACCURACY_HARD_DROP_M:
        return {"ok": False, "skipped": True, "reason": "low_accuracy"}

    captured = now_utc().isoformat()
    point = {
        "lat": payload.lat,
        "lng": payload.lng,
        "accuracy": payload.accuracy,
        "timestamp": captured,
        "source": "ping",
    }
    recent = await db.locations.find(
        {"user_id": user["user_id"], "record_id": active["record_id"]},
        {"_id": 0, "lat": 1, "lng": 1, "accuracy": 1, "timestamp": 1, "source": 1},
    ).sort("timestamp", -1).to_list(60)
    recent.reverse()
    kept = clean_track(recent)["points"]
    reason = ingest_decision(point, kept[-1] if kept else None)
    await db.locations.insert_one({
        "ping_id": f"ping_{uuid.uuid4().hex[:12]}",
        "user_id": user["user_id"],
        "record_id": active["record_id"],
        "date": active["date"],
        **point,
        "excluded": reason is not None,
        "exclude_reason": reason,
    })
    # A precise coordinate still updates the geofence, even when the speed
    # from the previous fix looks impossible (the phone may have been asleep).
    # A coarse fix does not: it is what paints false "left the area" alerts.
    if reason != "low_accuracy":
        await track_zone(user, active, payload.lat, payload.lng, payload.accuracy)
    return {"ok": True, "excluded": reason is not None, "reason": reason}

@api_router.get("/location/today")
async def location_today(user: dict = Depends(get_current_user), date: Optional[str] = None):
    d = date or user_local_today(user)
    pings = await db.locations.find(
        {"user_id": user["user_id"], "date": d}, {"_id": 0}
    ).sort("timestamp", 1).to_list(5000)
    return {"date": d, "pings": pings}

# ---------- Visit logs ----------
def _clip(value: Optional[str], limit: int) -> str:
    return (value or "").strip()[:limit]

def public_visit(doc: dict) -> dict:
    purpose = doc.get("purpose") or "other"
    return {
        "visit_id": doc.get("visit_id"),
        "user_id": doc.get("user_id"),
        "date": doc.get("date"),
        "place_name": doc.get("place_name") or "",
        "purpose": purpose,
        "purpose_label": VISIT_PURPOSE_LABELS.get(purpose, purpose),
        "purpose_text": doc.get("purpose_text") or "",
        "note": doc.get("note") or "",
        "lat": doc.get("lat"),
        "lng": doc.get("lng"),
        "accuracy": doc.get("accuracy"),
        "photo_path": doc.get("photo_path"),
        "visited_at": doc.get("visited_at"),
        "record_id": doc.get("record_id"),
    }

def optional_visit_photo(user_id: str, image_b64: Optional[str]) -> Optional[str]:
    if image_b64 is None or not str(image_b64).strip():
        return None
    raw = str(image_b64).split(",", 1)[-1].strip()
    if len(raw) < 100:
        raise HTTPException(status_code=400, detail="Photo could not be read")
    if len(raw) > 6_000_000:
        raise HTTPException(status_code=400, detail="Photo is too large")
    stored = employee_hub.store_visit_image(user_id, image_b64)
    if not stored:
        raise HTTPException(status_code=400, detail="Photo could not be read")
    return stored

async def visits_for(user_id: str, day: str) -> list:
    rows = await db.visit_logs.find(
        {"user_id": user_id, "date": day}, {"_id": 0}
    ).sort("visited_at", 1).to_list(200)
    return [public_visit(row) for row in rows]

@api_router.post("/visits")
async def create_visit(payload: VisitIn, user: dict = Depends(get_current_user)):
    """Checked-in staff, including field staff, log a stop on today's route."""
    place = _clip(payload.place_name, 120)
    if len(place) < 2:
        raise HTTPException(status_code=400, detail="Place name is required")
    if payload.purpose not in VISIT_PURPOSES:
        raise HTTPException(status_code=400, detail="Choose a purpose")
    detail = _clip(payload.purpose_text, 160)
    if payload.purpose == "other" and len(detail) < 2:
        raise HTTPException(status_code=400, detail="Describe the other purpose")
    note = _clip(payload.note, 500)
    if not (-90 <= payload.lat <= 90) or not (-180 <= payload.lng <= 180):
        raise HTTPException(status_code=400, detail="A GPS location is required")
    active = await db.attendance.find_one(
        {"user_id": user["user_id"], "check_out": None}, {"_id": 0, "record_id": 1, "date": 1},
        sort=[("check_in", -1)],
    )
    if not active:
        raise HTTPException(status_code=400, detail="Check in before logging a visit")
    photo_path = optional_visit_photo(user["user_id"], payload.image_b64)
    visited = now_utc()
    doc = {
        "visit_id": f"vis_{uuid.uuid4().hex[:12]}",
        "user_id": user["user_id"],
        "record_id": active["record_id"],
        "date": punch_local_date(user, visited),
        "place_name": place,
        "purpose": payload.purpose,
        "purpose_text": detail,
        "note": note,
        "lat": payload.lat,
        "lng": payload.lng,
        "accuracy": payload.accuracy,
        "photo_path": photo_path,
        "visited_at": visited.isoformat(),
        "created_at": visited.isoformat(),
    }
    await db.visit_logs.insert_one(doc)
    await log_activity(user, "visit_logged", user.get("name") or user["user_id"], f"{place} · {VISIT_PURPOSE_LABELS.get(payload.purpose, payload.purpose)}")
    doc.pop("_id", None)
    return {"ok": True, "visit": public_visit(doc)}

@api_router.get("/visits/me")
async def my_visits(date: Optional[str] = None, user: dict = Depends(get_current_user)):
    if date:
        try:
            ddate.fromisoformat(date)
        except ValueError:
            raise HTTPException(status_code=400, detail="Use a YYYY-MM-DD date") from None
        day = date
    else:
        day = user_local_today(user)
    return {"date": day, "visits": await visits_for(user["user_id"], day)}

@api_router.get("/admin/visits")
async def admin_visits(date: Optional[str] = None, user_id: Optional[str] = None, user: dict = Depends(require_manager)):
    if date:
        try:
            ddate.fromisoformat(date)
        except ValueError:
            raise HTTPException(status_code=400, detail="Use a YYYY-MM-DD date") from None
        day = date
    else:
        day = user_local_today(user)
    if user_id:
        await ensure_in_scope(user, user_id)
        query = {"user_id": user_id, "date": day}
    else:
        ids = await scoped_user_ids(user)
        query = {"date": day, **user_filter(ids)}
    rows = await db.visit_logs.find(query, {"_id": 0}).sort("visited_at", 1).to_list(2000)
    people = {}
    if rows:
        found = await db.users.find(
            {"user_id": {"$in": list({r["user_id"] for r in rows})}},
            {"_id": 0, "user_id": 1, "name": 1, "email": 1, "site": 1},
        ).to_list(1000)
        people = {p["user_id"]: p for p in found}
    visits = []
    for row in rows:
        person = people.get(row["user_id"], {})
        item = public_visit(row)
        item["name"] = person.get("name") or ""
        item["email"] = person.get("email") or ""
        item["site"] = person.get("site") or ""
        visits.append(item)
    return {"date": day, "visits": visits}

# ---------- Admin ----------
async def close_session(rec: dict, u: dict, close_at: datetime, reason: str, extra: Optional[dict] = None, notify: bool = False):
    breaks = rec.get("breaks") or []
    previous = int(rec.get("total_break_minutes") or 0)
    total_break = previous
    if rec.get("on_break") and breaks and not breaks[-1].get("end"):
        start = parse_iso(breaks[-1]["start"])
        mins = max(0, int((close_at - start).total_seconds() // 60))
        # The open break is closed at this instant. There is no resume selfie.
        breaks[-1].update({
            "end": close_at.isoformat(),
            "duration_minutes": mins,
            "closed_without_selfie": True,
        })
        total_break = sum((b.get("duration_minutes") or 0) for b in breaks)
    calc = compute_session(rec["check_in"], close_at.isoformat(), total_break, u.get("shift_start"), u.get("shift_end"))
    cap = break_cap_minutes(u)
    over = total_break > cap
    crossed = notify and break_cap_crossed(previous, total_break, cap, bool(rec.get("over_break_notified")))
    fields = {
        "check_out": close_at.isoformat(), "status": "off_duty", "on_break": False, "breaks": breaks,
        "total_break_minutes": total_break, "auto_closed": True, "auto_close_reason": reason,
        "over_break": over, **calc, **(extra or {}),
    }
    if crossed:
        fields["over_break_notified"] = True
    await db.attendance.update_one({"record_id": rec["record_id"]}, {"$set": fields})
    await resolve_alerts({"record_id": rec["record_id"], "resolved_at": None}, close_at.isoformat(), "auto-closed")
    if crossed:
        person = dict(u)
        person.setdefault("user_id", rec.get("user_id"))
        await notify_over_break_safe(person, total_break, cap)

async def auto_close_stale_sessions():
    now = now_utc()
    opens = await db.attendance.find({"check_out": None}, {"_id": 0}).to_list(5000)
    if not opens:
        return 0
    users = {u["user_id"]: u for u in await db.users.find(
        {"user_id": {"$in": list({o["user_id"] for o in opens})}}, {"_id": 0, "face_descriptor": 0}).to_list(5000)}
    resolve = await load_resolution(users, [o.get("date") for o in opens])
    closed = 0
    for rec in opens:
        u = users.get(rec["user_id"], {})
        tz = u.get("timezone") or DEFAULT_TZ
        if now > session_cap(rec["check_in"], tz, None, None):
            if rec.get("date"):
                timing = resolve(rec["user_id"], ddate.fromisoformat(rec["date"]))
                start, end = cap_shift(timing, u.get("shift_start"), u.get("shift_end"))
            else:
                start, end = u.get("shift_start"), u.get("shift_end")
            await close_session(rec, u, session_cap(rec["check_in"], tz, start, end), "missed checkout", notify=True)
            closed += 1
    return closed

async def recalc_attendance_migration():
    key = "recalc_work_hours_v1"
    if await db.migrations.find_one({"key": key}):
        return
    users = {u["user_id"]: u for u in await db.users.find({}, {"_id": 0, "face_descriptor": 0}).to_list(10000)}
    fixed = 0
    async for rec in db.attendance.find({"check_out": {"$ne": None}}, {"_id": 0}):
        u = users.get(rec["user_id"], {})
        tz = u.get("timezone") or DEFAULT_TZ
        day_cap = session_cap(rec["check_in"], tz, None, None)
        if parse_iso(rec["check_out"]) > day_cap:
            await close_session(rec, u, session_cap(rec["check_in"], tz, u.get("shift_start"), u.get("shift_end")),
                                "missed checkout (recalculated)", {"original_check_out": rec["check_out"]})
            fixed += 1
        else:
            calc = compute_session(rec["check_in"], rec["check_out"], rec.get("total_break_minutes") or 0,
                                   u.get("shift_start"), u.get("shift_end"))
            await db.attendance.update_one({"record_id": rec["record_id"]}, {"$set": calc})
    await db.migrations.insert_one({"key": key, "applied_at": now_utc().isoformat(), "reclosed": fixed})
    logger.info(f"Attendance recalculation done, {fixed} sessions re-closed")

async def auto_close_loop():
    while True:
        try:
            await auto_close_stale_sessions()
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"auto-close failed: {exc}")
        try:
            await purge_expired_sessions()
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"session cleanup failed: {exc}")
        await asyncio.sleep(300)

def running_minutes(rec: dict, now: datetime) -> int:
    total = int((now - parse_iso(rec["check_in"])).total_seconds() // 60)
    brk = int(rec.get("total_break_minutes") or 0)
    breaks = rec.get("breaks") or []
    if rec.get("on_break") and breaks and not breaks[-1].get("end"):
        brk += int((now - parse_iso(breaks[-1]["start"])).total_seconds() // 60)
    return max(0, min(total - brk, 16 * 60))

@api_router.get("/admin/stats")
async def admin_stats(user: dict = Depends(require_manager)):
    await auto_close_stale_sessions()
    today = user_local_today(user)
    ids = await scoped_user_ids(user)
    uf = user_filter(ids)
    digest = await build_morning_digest(user, today)
    # Same population and live zero-grace lateness as the Morning digest, so
    # Headcount / Check-ins / Late Today stay aligned with that table and list.
    total_employees = digest["totals"]["headcount"]
    today_checkins = digest["totals"]["checked_in"]
    late_today = len(digest["late"])
    on_duty = await db.attendance.count_documents({"check_out": None, **uf})
    pipeline = [
        {"$match": {"date": today, "net_work_minutes": {"$exists": True}, **uf}},
        {"$group": {"_id": None, "total": {"$sum": "$net_work_minutes"}}}
    ]
    cursor = db.attendance.aggregate(pipeline)
    total_minutes = 0
    async for row in cursor:
        total_minutes = row.get("total", 0) or 0
    now = now_utc()
    for rec in await db.attendance.find({"check_out": None, **uf}, {"_id": 0}).to_list(2000):
        total_minutes += running_minutes(rec, now)
    leave_q = {"status": "approved", "start_date": {"$lte": today}, "end_date": {"$gte": today}, **uf}
    on_leave_today = await db.leave_requests.count_documents(leave_q)
    pending_leave = await db.leave_requests.count_documents({"status": "pending", **uf})
    return {
        "total_employees": total_employees,
        "on_duty": on_duty,
        "today_checkins": today_checkins,
        "total_work_minutes_today": total_minutes,
        "late_today": late_today,
        "on_leave_today": on_leave_today,
        "pending_leave": pending_leave,
    }

@api_router.get("/admin/employees")
async def admin_employees(user: dict = Depends(require_manager)):
    ids = await scoped_user_ids(user)
    uf = user_filter(ids)
    users = await db.users.find(uf, {"_id": 0, "face_descriptor": 0}).sort("created_at", -1).to_list(1000)
    today = user_local_today(user)
    actives = await db.attendance.find({"check_out": None, **uf}, {"_id": 0}).to_list(1000)
    active_map = {a["user_id"]: a for a in actives}
    today_records = await db.attendance.find({"date": today, **uf}, {"_id": 0}).to_list(5000)
    today_minutes = {}
    today_counts = {}
    for r in today_records:
        today_counts[r["user_id"]] = today_counts.get(r["user_id"], 0) + 1
        if r.get("net_work_minutes"):
            today_minutes[r["user_id"]] = today_minutes.get(r["user_id"], 0) + r["net_work_minutes"]
    for u in users:
        u["is_on_duty"] = u["user_id"] in active_map
        u["on_break"] = bool(active_map.get(u["user_id"], {}).get("on_break"))
        u["today_minutes"] = today_minutes.get(u["user_id"], 0)
        u["today_sessions"] = today_counts.get(u["user_id"], 0)
        u.setdefault("face_enrolled", False)
        u.setdefault("face_photo_path", None)
        u.setdefault("shift_start", None)
        u.setdefault("shift_end", None)
        u.setdefault("break_max_minutes", 60)
        u.setdefault("timezone", DEFAULT_TZ)
        u.setdefault("tracking_mode", "duty_only")
        u.setdefault("department", None)
        u.setdefault("site", None)
        u.setdefault("field_staff", False)
        u.setdefault("can_mark_proxy_attendance", False)
        u.setdefault("proxy_attendance_all_branches", False)
        u.setdefault("manager_id", None)
        u.setdefault("designation", None)
        u.setdefault("phone", None)
        u.setdefault("employee_code", None)
        u.setdefault("pending_invite", False)
        u.setdefault("must_change_password", False)
        u["has_password"] = bool(u.pop("password_hash", None))
    return {"employees": users}

@api_router.patch("/admin/employees/{user_id}/role")
async def admin_set_role(user_id: str, payload: RoleUpdate, user: dict = Depends(require_admin)):
    if payload.role not in ("admin", "sub_admin", "employee"):
        raise HTTPException(status_code=400, detail="Invalid role")
    if user_id == user["user_id"] and payload.role != "admin":
        raise HTTPException(status_code=400, detail="Cannot demote yourself")
    target = await db.users.find_one({"user_id": user_id}, {"_id": 0, "name": 1})
    res = await db.users.update_one({"user_id": user_id}, {"$set": {"role": payload.role}})
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="User not found")
    await log_activity(user, "role_changed", (target or {}).get("name", user_id), f"→ {payload.role}",
                       entity_type="user", entity_id=user_id, target_user_id=user_id,
                       changes={"role": {"after": payload.role}})
    return {"ok": True}

@api_router.patch("/admin/employees/{user_id}/shift")
async def admin_set_shift(user_id: str, payload: ShiftUpdate, user: dict = Depends(require_manager)):
    await ensure_manages_other(user, user_id)
    updates = {}
    if payload.shift_start is not None:
        if payload.shift_start == "":
            updates["shift_start"] = None
        elif parse_hhmm(payload.shift_start):
            updates["shift_start"] = payload.shift_start
        else:
            raise HTTPException(status_code=400, detail="Invalid shift_start (use HH:MM)")
    if payload.shift_end is not None:
        if payload.shift_end == "":
            updates["shift_end"] = None
        elif parse_hhmm(payload.shift_end):
            updates["shift_end"] = payload.shift_end
        else:
            raise HTTPException(status_code=400, detail="Invalid shift_end (use HH:MM)")
    if payload.break_max_minutes is not None:
        if payload.break_max_minutes < 0 or payload.break_max_minutes > 600:
            raise HTTPException(status_code=400, detail="break_max_minutes 0-600")
        updates["break_max_minutes"] = payload.break_max_minutes
    if payload.timezone is not None:
        try:
            ZoneInfo(payload.timezone)
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid timezone") from None
        updates["timezone"] = payload.timezone
    if payload.weekly_off is not None:
        if any(d not in range(7) for d in payload.weekly_off):
            raise HTTPException(status_code=400, detail="Weekly off days must be 0 (Mon) to 6 (Sun)")
        updates["weekly_off"] = sorted(set(payload.weekly_off))
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    res = await db.users.update_one({"user_id": user_id}, {"$set": updates})
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="User not found")
    emp = await db.users.find_one({"user_id": user_id}, {"_id": 0, "face_descriptor": 0, "password_hash": 0})
    await log_activity(user, "shift_updated", (emp or {}).get("name", user_id), ", ".join(f"{k}={v}" for k, v in updates.items()),
                       entity_type="user", entity_id=user_id, target_user_id=user_id,
                       changes={k: {"after": v} for k, v in updates.items()})
    return {"ok": True, "employee": emp}

@api_router.get("/me/work-timing")
async def my_work_timing(date: Optional[str] = None, user: dict = Depends(get_current_user)):
    day = _parse_day(date) if date else local_today_date(user)
    timing = await timing_for_user(user, day)
    return {"date": day.isoformat(), "timing": timing_public(timing)}

@api_router.get("/admin/employees/{user_id}/work-timing")
async def admin_get_work_timing(user_id: str, user: dict = Depends(require_manager)):
    target = await ensure_can_edit_timing(user, user_id)
    return await work_timing_view(target)

@api_router.put("/admin/employees/{user_id}/work-timing")
async def admin_put_work_timing(user_id: str, payload: WorkTimingIn, user: dict = Depends(require_manager)):
    target = await ensure_can_edit_timing(user, user_id)
    week = _checked(validate_week, payload.week)
    await save_week(user, target, 0, week, "work_timing_updated", summarize_week(week))
    return {"ok": True, **await work_timing_view(target)}

@api_router.delete("/admin/employees/{user_id}/work-timing")
async def admin_clear_work_timing(user_id: str, user: dict = Depends(require_manager)):
    target = await ensure_can_edit_timing(user, user_id)
    res = await db.work_schedules.delete_one({"user_id": user_id})
    if not res.deleted_count:
        raise HTTPException(status_code=404, detail="No weekly timing to clear")
    await record_timing_change(user, target, "work_timing_cleared", "weekly timing cleared; one-day overrides kept")
    return {"ok": True}

@api_router.put("/admin/employees/{user_id}/work-timing/overrides/{day}")
async def admin_put_work_override(user_id: str, day: str, payload: WorkTimingOverrideIn, user: dict = Depends(require_manager)):
    target = await ensure_can_edit_timing(user, user_id)
    parsed = _parse_day(day)
    entry = _checked(validate_override, payload.model_dump())
    update = {"$set": {
        **entry, "user_id": user_id, "date": parsed.isoformat(),
        "updated_at": now_utc().isoformat(), "updated_by": user["user_id"],
    }}
    if not entry.get("working"):
        update["$unset"] = {"start": "", "end": "", "break_minutes": ""}
    await db.work_schedule_overrides.update_one({"user_id": user_id, "date": parsed.isoformat()}, update, upsert=True)
    await record_timing_change(user, target, "work_timing_override", summarize_override(parsed.isoformat(), entry))
    return {"ok": True, **await work_timing_view(target)}

@api_router.delete("/admin/employees/{user_id}/work-timing/overrides/{day}")
async def admin_clear_work_override(user_id: str, day: str, user: dict = Depends(require_manager)):
    target = await ensure_can_edit_timing(user, user_id)
    parsed = _parse_day(day)
    res = await db.work_schedule_overrides.delete_one({"user_id": user_id, "date": parsed.isoformat()})
    if not res.deleted_count:
        raise HTTPException(status_code=404, detail="No timing override on that day")
    await record_timing_change(user, target, "work_timing_override_cleared", f"{parsed.isoformat()} override removed")
    return {"ok": True}

@api_router.post("/admin/work-timings/copy")
async def copy_work_timing(payload: WorkTimingCopyIn, user: dict = Depends(require_manager)):
    if not payload.to_user_ids:
        raise HTTPException(status_code=400, detail="Choose at least one employee")
    scope = await scoped_user_ids(user)
    if scope is not None and payload.from_user_id not in scope:
        raise HTTPException(status_code=403, detail="This employee is not in your team")
    source = await db.users.find_one({"user_id": payload.from_user_id}, {"_id": 0, "user_id": 1, "name": 1})
    if not source:
        raise HTTPException(status_code=404, detail="Employee not found")
    sched = await db.work_schedules.find_one({"user_id": payload.from_user_id}, {"_id": 0})
    if not sched or not sched.get("week"):
        raise HTTPException(status_code=400, detail="That employee has no weekly timing to copy")
    allowed, skipped = await timing_targets(user, payload.to_user_ids, None, None)
    allowed = [t for t in allowed if t["user_id"] != payload.from_user_id]
    if not allowed:
        raise HTTPException(status_code=400, detail="Choose other employees to copy this timing to")
    summary = f"copied weekly timing from {source.get('name') or source['user_id']}"
    for target in allowed:
        await save_week(user, target, 0, sched["week"], "work_timing_copied", summary)
    return {"ok": True, "updated": len(allowed), "skipped": skipped}

@api_router.post("/admin/work-timings/apply")
async def apply_work_timing(payload: WorkTimingApplyIn, user: dict = Depends(require_manager)):
    week = _checked(validate_week, payload.week)
    allowed, skipped = await timing_targets(user, payload.user_ids, payload.site, payload.department)
    where = []
    if (payload.site or "").strip():
        where.append(f"branch {(payload.site or '').strip()}")
    if (payload.department or "").strip():
        where.append(f"department {(payload.department or '').strip()}")
    summary = (("bulk " + ", ".join(where) + ": ") if where else "bulk: ") + summarize_week(week)
    for target in allowed:
        await save_week(user, target, 0, week, "work_timing_updated", summary)
    return {"ok": True, "updated": len(allowed), "skipped": skipped}

@api_router.patch("/admin/employees/{user_id}/tracking_mode")
async def admin_set_tracking_mode(user_id: str, payload: TrackingModeUpdate, user: dict = Depends(require_admin)):
    if payload.tracking_mode not in ("duty_only", "always_on"):
        raise HTTPException(status_code=400, detail="tracking_mode must be 'duty_only' or 'always_on'")
    res = await db.users.update_one({"user_id": user_id}, {"$set": {"tracking_mode": payload.tracking_mode}})
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="User not found")
    emp = await db.users.find_one({"user_id": user_id}, {"_id": 0, "face_descriptor": 0, "password_hash": 0})
    return {"ok": True, "employee": emp}


@api_router.get("/admin/live")
async def admin_live(user: dict = Depends(require_manager)):
    """All currently on-duty employees with their latest known location."""
    ids = await scoped_user_ids(user)
    actives = await db.attendance.find({"check_out": None, **user_filter(ids)}, {"_id": 0}).to_list(1000)
    open_alert_records = {
        x["record_id"] for x in await db.geofence_alerts.find(
            {"resolved_at": None, "record_id": {"$in": [a["record_id"] for a in actives]}}, {"_id": 0, "record_id": 1}
        ).to_list(1000)
    }
    result = []
    for a in actives:
        emp = await db.users.find_one(
            {"user_id": a["user_id"]}, {"_id": 0, "face_descriptor": 0, "password_hash": 0}
        )
        if not emp:
            continue
        hour_ago = (now_utc() - timedelta(hours=1)).isoformat()
        recent = await db.locations.find(
            {"user_id": a["user_id"], "record_id": a["record_id"]},
            {"_id": 0, "lat": 1, "lng": 1, "timestamp": 1, "accuracy": 1, "ping_id": 1, "source": 1},
        ).sort("timestamp", -1).to_list(400)
        recent.reverse()
        # Marker follows the last trustworthy fix. The trail itself stays raw
        # so the client can mark gaps; poor fixes are still in the database.
        trustworthy = clean_track(recent)["points"]
        latest = trustworthy[-1] if trustworthy else None
        trail = [
            {
                "lat": t["lat"], "lng": t["lng"], "timestamp": t.get("timestamp"),
                "accuracy": t.get("accuracy"), "ping_id": t.get("ping_id"), "source": t.get("source"),
            }
            for t in recent if (t.get("timestamp") or "") >= hour_ago
        ]
        result.append({
            "user_id": a["user_id"],
            "name": emp.get("name"),
            "email": emp.get("email"),
            "picture": emp.get("picture"),
            "face_photo_path": emp.get("face_photo_path"),
            "on_break": bool(a.get("on_break")),
            "check_in": a.get("check_in"),
            "shift_start": emp.get("shift_start"),
            "shift_end": emp.get("shift_end"),
            "lat": latest.get("lat") if latest else None,
            "lng": latest.get("lng") if latest else None,
            "accuracy": latest.get("accuracy") if latest else None,
            "last_ping": latest.get("timestamp") if latest else None,
            "trail": trail,
            "outside_zone": a["record_id"] in open_alert_records,
        })
    return {"employees": result, "server_time": now_utc().isoformat()}

@api_router.get("/admin/employees/{user_id}/route")
async def admin_employee_route(user_id: str, date: Optional[str] = None, user: dict = Depends(require_manager)):
    await ensure_in_scope(user, user_id)
    emp = await db.users.find_one({"user_id": user_id}, {"_id": 0, "face_descriptor": 0, "password_hash": 0})
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    d = date or user_local_today(emp)
    pings = await db.locations.find(
        {"user_id": user_id, "date": d}, {"_id": 0}
    ).sort("timestamp", 1).to_list(5000)
    attendance = await db.attendance.find(
        {"user_id": user_id, "date": d}, {"_id": 0}
    ).sort("check_in", 1).to_list(100)
    visits = await visits_for(user_id, d)
    return {"employee": emp, "date": d, "pings": pings, "attendance": attendance, "visits": visits}

@api_router.get("/admin/attendance")
async def admin_attendance(date: Optional[str] = None, user: dict = Depends(require_manager)):
    d = date or user_local_today(user)
    ids = await scoped_user_ids(user)
    records = await db.attendance.find({"date": d, **user_filter(ids)}, {"_id": 0}).sort("check_in", 1).to_list(5000)
    user_ids = list({r["user_id"] for r in records})
    users = await db.users.find({"user_id": {"$in": user_ids}}, {"_id": 0, "face_descriptor": 0, "password_hash": 0}).to_list(1000)
    umap = {u["user_id"]: u for u in users}
    resolve = None
    try:
        day = ddate.fromisoformat(d)
    except ValueError:
        day = None
    if day and umap:
        resolve = await load_resolution(umap, [d])
    for r in records:
        u = umap.get(r["user_id"], {})
        r["name"] = u.get("name", "")
        r["email"] = u.get("email", "")
        r["picture"] = u.get("picture")
        r["shift_start"] = u.get("shift_start")
        r["shift_end"] = u.get("shift_end")
        timing = resolve(r["user_id"], day) if resolve else None
        r["timing"] = timing_public(timing) if timing else None
    return {"date": d, "records": records}

@api_router.delete("/admin/employees/{user_id}/face")
async def admin_reset_face(user_id: str, user: dict = Depends(require_manager)):
    await ensure_manages_other(user, user_id)
    emp = await db.users.find_one({"user_id": user_id}, {"_id": 0, "face_photo_path": 1, "name": 1})
    if not emp:
        raise HTTPException(status_code=404, detail="User not found")
    await db.users.update_one(
        {"user_id": user_id},
        {"$set": {"face_enrolled": False, "face_descriptor": None, "face_photo_path": None}}
    )
    await db.face_profiles.delete_one({"user_id": user_id})
    if emp.get("face_photo_path"):
        await asyncio.to_thread(scrub_object, emp["face_photo_path"])
    await log_activity(user, "face_reset", emp.get("name") or user_id,
                       entity_type="user", entity_id=user_id, target_user_id=user_id,
                       changes={"face_enrolled": {"before": True, "after": False}})
    return {"ok": True}

def break_photo_fields(breaks) -> list:
    rows = []
    for brk in breaks or []:
        if not isinstance(brk, dict):
            continue
        rows.append({
            "break_id": brk.get("break_id"),
            "start": brk.get("start"),
            "end": brk.get("end"),
            "duration_minutes": brk.get("duration_minutes"),
            "start_photo_path": brk.get("start_photo_path"),
            "end_photo_path": brk.get("end_photo_path"),
            "start_photo_purged": bool(brk.get("start_photo_purged")),
            "end_photo_purged": bool(brk.get("end_photo_purged")),
            "closed_without_selfie": bool(brk.get("closed_without_selfie")),
            "start_face_verified": brk.get("start_face_verified"),
            "end_face_verified": brk.get("end_face_verified"),
            "start_face_match_score": brk.get("start_face_match_score"),
            "end_face_match_score": brk.get("end_face_match_score"),
            "start_face_confidence": brk.get("start_face_confidence"),
            "end_face_confidence": brk.get("end_face_confidence"),
            "start_face_distance": brk.get("start_face_distance"),
            "end_face_distance": brk.get("end_face_distance"),
            "start_liveness": brk.get("start_liveness"),
            "end_liveness": brk.get("end_liveness"),
            "start_low_light": brk.get("start_low_light"),
            "end_low_light": brk.get("end_low_light"),
            "start_face_review": brk.get("start_face_review"),
            "end_face_review": brk.get("end_face_review"),
            "start_face_review_reason": brk.get("start_face_review_reason"),
            "end_face_review_reason": brk.get("end_face_review_reason"),
        })
    return rows

# ---------- Face check review ----------
@api_router.get("/admin/face-checks")
async def admin_face_checks(user: dict = Depends(require_manager), flagged: bool = False, person: Optional[str] = None,
                            from_date: Optional[str] = Query(None, alias="from"), to_date: Optional[str] = Query(None, alias="to"),
                            page: int = Query(1, ge=1), page_size: int = Query(24, ge=1, le=100)):
    ids = await scoped_user_ids(user)
    if person:
        ids = [person] if ids is None or person in ids else []
    q: dict = {**user_filter(ids)}
    if from_date or to_date:
        q["date"] = {k: v for k, v in (("$gte", from_date), ("$lte", to_date)) if v}
    q["$or"] = ([{"check_in_face_review": True}, {"check_out_face_review": True}] if flagged else
                [{"check_in_photo_path": {"$ne": None}}, {"check_out_photo_path": {"$ne": None}},
                 {"check_in_face_review": True}, {"check_out_face_review": True},
                 {"breaks": {"$elemMatch": {"start_photo_path": {"$ne": None}}}},
                 {"breaks": {"$elemMatch": {"end_photo_path": {"$ne": None}}}}])
    total = await db.attendance.count_documents(q)
    recs = await db.attendance.find(q, {"_id": 0}).sort("check_in", -1).skip((page - 1) * page_size).limit(page_size).to_list(page_size)
    users = {u["user_id"]: u for u in await db.users.find({"user_id": {"$in": list({r["user_id"] for r in recs})}},
             {"_id": 0, "user_id": 1, "name": 1, "email": 1, "face_photo_path": 1, "avatar_path": 1, "site": 1}).to_list(500)}
    pending = await db.attendance.count_documents({**{k: v for k, v in q.items() if k != "$or"}, "$or": [
        {"check_in_face_review": True, "check_in_face_review_status": None},
        {"check_out_face_review": True, "check_out_face_review_status": None}]})
    rev_ids = {r.get(k) for r in recs for k in ("check_in_face_reviewed_by", "check_out_face_reviewed_by")} - {None}
    reviewers = {x["user_id"]: x.get("name") or x.get("email") for x in await db.users.find(
        {"user_id": {"$in": list(rev_ids)}}, {"_id": 0, "user_id": 1, "name": 1, "email": 1}).to_list(200)}
    items = []
    for r in recs:
        u = users.get(r["user_id"], {})
        items.append({**{k: r.get(k) for k in (
            "record_id", "user_id", "date", "check_in", "check_out", "check_in_photo_path", "check_out_photo_path",
            "check_in_face_distance", "check_out_face_distance", "check_in_face_review", "check_out_face_review",
            "check_in_face_review_reason", "check_out_face_review_reason", "check_in_face_review_status",
            "check_out_face_review_status", "check_in_liveness", "check_out_liveness", "check_in_low_light",
            "check_out_low_light", "check_in_face_verified", "check_out_face_verified",
            "check_in_face_match_score", "check_out_face_match_score",
            "check_in_face_confidence", "check_out_face_confidence",
            "check_in_lat", "check_in_lng", "check_out_lat", "check_out_lng",
            "check_in_accuracy", "check_out_accuracy", "photos_purged_at", "check_in_face_review_note",
            "check_out_face_review_note", "check_in_face_reviewed_at", "check_out_face_reviewed_at")},
            "check_in_face_reviewed_by": reviewers.get(r.get("check_in_face_reviewed_by")),
            "check_out_face_reviewed_by": reviewers.get(r.get("check_out_face_reviewed_by")),
            "auto_closed": bool(r.get("auto_closed")),
            "breaks": break_photo_fields(r.get("breaks")),
            "name": u.get("name") or u.get("email"), "site": u.get("site"), "enrollment_photo_path": u.get("face_photo_path")})
    return {"items": items, "total": total, "page": page, "page_size": page_size, "pending_review": pending,
            "retention_months": selfie_retention.selfie_retention_months()}

# ---------- Selfie retention ----------
# Punch and break selfies. Enrolment photos and avatars live on the user
# document and are never selected here. Each break photo is judged by its own
# start or end timestamp, not by the punch on the same session.
async def run_selfie_purge() -> int:
    cutoff = selfie_retention.selfie_retention_cutoff()
    cutoff_iso = cutoff.isoformat()
    # Each selfie is judged by the time it was taken. A later photo on the
    # same record is kept even when an earlier one is past the cutoff.
    recs = await db.attendance.find(
        {"$or": [
            {"check_in_photo_path": {"$ne": None}, "check_in": {"$lt": cutoff_iso}},
            {"check_out_photo_path": {"$ne": None}, "check_out": {"$lt": cutoff_iso}},
            {"breaks": {"$elemMatch": {"start_photo_path": {"$ne": None}, "start": {"$lt": cutoff_iso}}}},
            {"breaks": {"$elemMatch": {"end_photo_path": {"$ne": None}, "end": {"$lt": cutoff_iso}}}},
        ]},
        {"_id": 0, "record_id": 1, "check_in": 1, "check_out": 1,
         "check_in_photo_path": 1, "check_out_photo_path": 1, "breaks": 1},
    ).to_list(5000)
    cleared = 0
    for r in recs:
        updates = {}
        for kind in ("check_in", "check_out"):
            path_key = f"{kind}_photo_path"
            path = r.get(path_key)
            if (
                path
                and selfie_retention.photo_taken_before(r.get(kind), cutoff)
                and not flagged_retention.is_face_flagged(r, kind)
            ):
                await asyncio.to_thread(scrub_object, path)
                updates[path_key] = None
        breaks = [dict(b) for b in (r.get("breaks") or []) if isinstance(b, dict)]
        break_changed = False
        for brk in breaks:
            for side in ("start", "end"):
                path_key = f"{side}_photo_path"
                path = brk.get(path_key)
                if (
                    path
                    and selfie_retention.photo_taken_before(brk.get(side), cutoff)
                    and not flagged_retention.is_face_flagged(brk, side)
                ):
                    await asyncio.to_thread(scrub_object, path)
                    brk[path_key] = None
                    brk[f"{side}_photo_purged"] = True
                    break_changed = True
        if break_changed:
            updates["breaks"] = breaks
        if not updates:
            # The query can over-select on odd timestamp strings. Do not scrub
            # a photo whose real timestamp is still inside the window.
            continue
        updates["photos_purged_at"] = now_utc().isoformat()
        await db.attendance.update_one({"record_id": r["record_id"]}, {"$set": updates})
        cleared += 1
    if cleared:
        logger.info(f"Selfie purge: cleared photos on {cleared} attendance records (before {cutoff_iso})")
    return cleared

@api_router.post("/cron/selfie-purge")
async def cron_selfie_purge(request: Request):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    if not _cron_authorized(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    try:
        envelope = await request.json()
    except ValueError:
        envelope = None
    if envelope is not None and not isinstance(envelope, dict):
        raise HTTPException(status_code=400, detail="Invalid body")
    _track(asyncio.create_task(run_selfie_purge()))
    export_job.cleanup_stale()
    return {"ok": True, "queued": True}


async def run_flagged_photo_purge() -> dict:
    return await flagged_retention.purge_stored_photos(db, delete_photo_file)


@api_router.post("/cron/flagged-photo-purge")
async def cron_flagged_photo_purge(request: Request):
    """Delete out-of-office and face-flagged photos older than 45 days."""
    if not _cron_authorized(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    try:
        envelope = await request.json()
    except ValueError:
        envelope = None
    if envelope is not None and not isinstance(envelope, dict):
        raise HTTPException(status_code=400, detail="Invalid body")
    _track(asyncio.create_task(run_flagged_photo_purge()))
    return {"ok": True, "queued": True}

# ---------- Organisation ----------
@api_router.get("/admin/org")
async def admin_org(user: dict = Depends(require_manager)):
    depts = await db.departments.find({}, {"_id": 0}).sort("name", 1).to_list(500)
    sites = await db.sites.find({}, {"_id": 0}).sort("name", 1).to_list(500)
    managers = await db.users.find(
        {"role": {"$in": ["admin", "sub_admin"]}}, {"_id": 0, "user_id": 1, "name": 1, "role": 1, "managed_departments": 1, "managed_sites": 1}
    ).sort("name", 1).to_list(500)
    if user.get("role") != "admin":
        for site in sites:
            site.pop("leave_sandwich_lop", None)
    return {"departments": depts, "sites": sites, "managers": managers}

@api_router.post("/admin/org/departments")
async def add_department(payload: OrgUnitIn, user: dict = Depends(require_admin)):
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Name required")
    if await db.departments.find_one({"name": name}):
        raise HTTPException(status_code=400, detail="Department already exists")
    doc = {"unit_id": f"dept_{uuid.uuid4().hex[:10]}", "name": name, "created_at": now_utc().isoformat()}
    await db.departments.insert_one(doc)
    await log_activity(user, "department_added", name)
    return {"ok": True, "department": {k: v for k, v in doc.items() if k != "_id"}}

@api_router.delete("/admin/org/departments/{unit_id}")
async def delete_department(unit_id: str, user: dict = Depends(require_admin)):
    doc = await db.departments.find_one({"unit_id": unit_id}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Not found")
    await db.departments.delete_one({"unit_id": unit_id})
    await db.users.update_many({"department": doc["name"]}, {"$set": {"department": None}})
    await log_activity(user, "department_removed", doc["name"])
    return {"ok": True}

@api_router.post("/admin/org/sites")
async def add_site(payload: OrgUnitIn, user: dict = Depends(require_admin)):
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Name required")
    if await db.sites.find_one({"name": name}):
        raise HTTPException(status_code=400, detail="Branch already exists")
    doc = {"unit_id": f"site_{uuid.uuid4().hex[:10]}", "name": name, "created_at": now_utc().isoformat()}
    await db.sites.insert_one(doc)
    await log_activity(user, "site_added", name)
    return {"ok": True, "site": {k: v for k, v in doc.items() if k != "_id"}}

@api_router.patch("/admin/org/sites/{unit_id}")
async def update_site(unit_id: str, payload: BranchUpdate, user: dict = Depends(require_admin)):
    doc = await db.sites.find_one({"unit_id": unit_id}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Branch not found")
    updates = {}
    if payload.name is not None:
        name = payload.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="Name required")
        if name != doc["name"]:
            if await db.sites.find_one({"name": name}):
                raise HTTPException(status_code=400, detail="A branch with this name already exists")
            updates["name"] = name
    if payload.address is not None:
        updates["address"] = payload.address.strip() or None
    if payload.clear_geofence:
        updates.update({"lat": None, "lng": None, "radius_m": None})
    elif payload.lat is not None or payload.lng is not None or payload.radius_m is not None:
        if payload.lat is None or payload.lng is None or payload.radius_m is None:
            raise HTTPException(status_code=400, detail="Pin a location and set a radius")
        if not (-90 <= payload.lat <= 90 and -180 <= payload.lng <= 180):
            raise HTTPException(status_code=400, detail="Invalid location")
        if not (10 <= payload.radius_m <= 10000):
            raise HTTPException(status_code=400, detail="Radius must be between 10 and 10000 metres")
        updates.update({"lat": payload.lat, "lng": payload.lng, "radius_m": payload.radius_m})
    if payload.leave_sandwich_lop is not None:
        updates["leave_sandwich_lop"] = bool(payload.leave_sandwich_lop)
    if not updates:
        raise HTTPException(status_code=400, detail="No changes")
    await db.sites.update_one({"unit_id": unit_id}, {"$set": updates})
    if "name" in updates:
        await db.users.update_many({"site": doc["name"]}, {"$set": {"site": updates["name"]}})
        await db.users.update_many({"managed_sites": doc["name"]}, {"$set": {"managed_sites.$": updates["name"]}})
        await db.holidays.update_many({"branches": doc["name"]}, {"$set": {"branches.$": updates["name"]}})
        await _rename_branch_in_visibility_groups(doc["name"], updates["name"])
    new_doc = await db.sites.find_one({"unit_id": unit_id}, {"_id": 0})
    bits = []
    if payload.leave_sandwich_lop is not None:
        bits.append("sandwich loss of pay on" if new_doc.get("leave_sandwich_lop") else "sandwich loss of pay off")
    if payload.clear_geofence or payload.lat is not None:
        bits.append(f"radius {new_doc.get('radius_m')} m" if new_doc.get("radius_m") else "geofence cleared")
    if "name" in updates:
        bits.append(f"renamed from {doc['name']}")
    await log_activity(user, "branch_updated", new_doc["name"], " · ".join(bits) or "updated")
    return {"ok": True, "site": new_doc}

GEOCODE_UA = {"User-Agent": "Kelasa-Attendance/1.0 (branch geofence setup)"}

@api_router.get("/admin/geocode")
async def admin_geocode(q: str, user: dict = Depends(require_admin)):
    q = q.strip()[:200]
    if not q:
        raise HTTPException(status_code=400, detail="Enter a place to search")
    async with httpx.AsyncClient(timeout=10, headers=GEOCODE_UA) as hc:
        try:
            r = await hc.get("https://photon.komoot.io/api/", params={"q": q, "limit": 1})
            feats = r.json().get("features", []) if r.status_code == 200 else []
            if feats:
                lng, lat = feats[0]["geometry"]["coordinates"]
                p = feats[0].get("properties", {})
                label = ", ".join(x for x in (p.get("name"), p.get("street"), p.get("city"), p.get("state"), p.get("country")) if x)
                return {"result": {"lat": lat, "lng": lng, "label": label}}
        except (httpx.HTTPError, ValueError, KeyError):
            pass
        try:
            r = await hc.get("https://nominatim.openstreetmap.org/search", params={"q": q, "format": "json", "limit": 1})
            hits = r.json() if r.status_code == 200 else []
            if hits:
                return {"result": {"lat": float(hits[0]["lat"]), "lng": float(hits[0]["lon"]), "label": hits[0].get("display_name", "")}}
        except (httpx.HTTPError, ValueError, KeyError):
            pass
        try:
            r = await hc.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": q.split(",")[0].strip(), "count": 1})
            hits = r.json().get("results", []) if r.status_code == 200 else []
            if hits:
                h = hits[0]
                label = ", ".join(x for x in (h.get("name"), h.get("admin1"), h.get("country")) if x)
                return {"result": {"lat": h["latitude"], "lng": h["longitude"], "label": label, "approximate": True}}
        except (httpx.HTTPError, ValueError, KeyError):
            pass
    return {"result": None}

@api_router.delete("/admin/org/sites/{unit_id}")
async def delete_site(unit_id: str, user: dict = Depends(require_admin)):
    doc = await db.sites.find_one({"unit_id": unit_id}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Not found")
    await db.sites.delete_one({"unit_id": unit_id})
    await db.users.update_many({"site": doc["name"]}, {"$set": {"site": None}})
    await db.users.update_many({"managed_sites": doc["name"]}, {"$pull": {"managed_sites": doc["name"]}})
    branch_hols = await db.holidays.find({"branches": doc["name"]}, {"_id": 0, "holiday_id": 1, "branches": 1}).to_list(2000)
    await db.holidays.delete_many({"holiday_id": {"$in": [h["holiday_id"] for h in branch_hols if h["branches"] == [doc["name"]]]}})
    await db.holidays.update_many({"branches": doc["name"]}, {"$pull": {"branches": doc["name"]}})
    # An empty group is left in place. Staff simply stop seeing the removed branch.
    await db.branch_visibility_groups.update_many({"branches": doc["name"]}, {"$pull": {"branches": doc["name"]}})
    await log_activity(user, "site_removed", doc["name"])
    return {"ok": True}

# ---------- Employee management ----------
@api_router.post("/admin/employees")
async def admin_create_employee(payload: EmployeeCreate, user: dict = Depends(require_manager)):
    email = payload.email.strip().lower()
    if "@" not in email:
        raise HTTPException(status_code=400, detail="Valid email required")
    if await db.users.find_one({"email": email}):
        raise HTTPException(status_code=400, detail="An employee with this email already exists")
    role = payload.role if payload.role in ("admin", "sub_admin", "employee") else "employee"
    if user.get("role") != "admin":
        role = "employee"
    user_id = f"user_{uuid.uuid4().hex[:12]}"
    doc = {
        "user_id": user_id,
        "email": email,
        "name": payload.name.strip() or email,
        "picture": None,
        "role": role,
        "face_enrolled": False,
        "face_descriptor": None,
        "face_photo_path": None,
        "shift_start": payload.shift_start or None,
        "shift_end": payload.shift_end or None,
        "break_max_minutes": payload.break_max_minutes if payload.break_max_minutes is not None else 60,
        "timezone": DEFAULT_TZ,
        "tracking_mode": "duty_only",
        "can_mark_proxy_attendance": False,
        "proxy_attendance_all_branches": False,
        "department": payload.department or None,
        "site": payload.site or None,
        "manager_id": payload.manager_id or (None if user.get("role") == "admin" else user["user_id"]),
        "designation": payload.designation or None,
        "phone": payload.phone or None,
        "employee_code": payload.employee_code or None,
        "pending_invite": True,
        "created_at": now_utc().isoformat(),
        "created_by": user["user_id"],
    }
    if payload.password:
        doc["password_hash"] = hash_password(validate_password(payload.password))
        doc["must_change_password"] = True
    payroll = payroll_profile_for_new_employee(payload, user_local_today(user))
    await db.users.insert_one(doc)
    await db.employee_profiles.insert_one({
        "user_id": user_id, "updated_at": now_utc().isoformat(), **payroll,
    })
    await log_activity(user, "employee_added", doc["name"], f"{email} · PF, ESI and bank account saved with the employee",
                       entity_type="user", entity_id=user_id, target_user_id=user_id,
                       changes={"email": email, "role": role, "site": doc.get("site"), "department": doc.get("department"),
                                "password": "[redacted]" if payload.password else None})
    return {"ok": True, "employee": {k: v for k, v in doc.items() if k not in ("_id", "face_descriptor", "password_hash")}}

@api_router.patch("/admin/employees/{user_id}/password")
async def admin_set_password(user_id: str, payload: SetEmployeePassword, user: dict = Depends(require_manager)):
    await ensure_manages_other(user, user_id)
    emp = await db.users.find_one({"user_id": user_id}, {"_id": 0, "name": 1})
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    await db.users.update_one({"user_id": user_id}, {"$set": {
        "password_hash": hash_password(validate_password(payload.password)),
        "must_change_password": True,
        "password_set_at": now_utc().isoformat(),
    }})
    await db.user_sessions.delete_many({"user_id": user_id})
    await log_activity(user, "password_set", emp.get("name", user_id), "temporary password issued",
                       entity_type="user", entity_id=user_id, target_user_id=user_id,
                       changes={"password": {"before": "[redacted]", "after": "[redacted]"},
                                "must_change_password": {"after": True}})
    return {"ok": True}

@api_router.delete("/admin/employees/{user_id}")
async def admin_delete_employee(user_id: str, user: dict = Depends(require_manager)):
    if user_id == user["user_id"]:
        raise HTTPException(status_code=400, detail="You cannot remove your own account")
    await ensure_manages_other(user, user_id)
    emp = await db.users.find_one({"user_id": user_id}, {"_id": 0, "name": 1, "role": 1})
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    if emp.get("role") == "admin" and user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Only an admin can remove another admin")
    full = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    await db.removed_users.insert_one({**full, "removed_at": now_utc().isoformat(), "removed_by": user.get("name")})
    await db.users.delete_one({"user_id": user_id})
    await db.user_sessions.delete_many({"user_id": user_id})
    await db.push_subscriptions.delete_many({"user_id": user_id})
    await db.users.update_many({"manager_id": user_id}, {"$set": {"manager_id": None}})
    await log_activity(user, "employee_removed", emp.get("name", user_id),
                       entity_type="user", entity_id=user_id, target_user_id=user_id,
                       changes={"status": {"before": "active", "after": "removed"}, "role": emp.get("role")})
    return {"ok": True}

@api_router.patch("/admin/employees/{user_id}/assignment")
async def admin_set_assignment(user_id: str, payload: AssignmentUpdate, user: dict = Depends(require_manager)):
    await ensure_manages_other(user, user_id)
    updates = {k: (v or None) for k, v in payload.model_dump(exclude_unset=True).items() if k not in ("name", "email")}
    if payload.name is not None:
        if not payload.name.strip():
            raise HTTPException(status_code=400, detail="Name cannot be empty")
        updates["name"] = payload.name.strip()
    if payload.email is not None:
        email = payload.email.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise HTTPException(status_code=400, detail="Enter a valid email address")
        clash = await db.users.find_one({"email": email, "user_id": {"$ne": user_id}}, {"_id": 0, "user_id": 1})
        if clash:
            raise HTTPException(status_code=400, detail="Another employee already uses this email")
        updates["email"] = email
        current = await db.users.find_one({"user_id": user_id}, {"_id": 0, "email": 1})
        if current and current.get("email") != email:
            await db.user_sessions.delete_many({"user_id": user_id})
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    res = await db.users.update_one({"user_id": user_id}, {"$set": updates})
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Employee not found")
    emp = await db.users.find_one({"user_id": user_id}, {"_id": 0, "face_descriptor": 0, "password_hash": 0})
    await log_activity(user, "employee_assigned", emp.get("name", user_id), ", ".join(f"{k}={v}" for k, v in updates.items()),
                       entity_type="user", entity_id=user_id, target_user_id=user_id,
                       changes={k: {"after": v} for k, v in updates.items()})
    return {"ok": True, "employee": emp}

@api_router.patch("/admin/employees/{user_id}/field_staff")
async def admin_set_field_staff(user_id: str, payload: FieldStaffUpdate, user: dict = Depends(require_manager)):
    await ensure_manages_other(user, user_id)
    emp = await db.users.find_one({"user_id": user_id}, {"_id": 0, "name": 1})
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    await db.users.update_one({"user_id": user_id}, {"$set": {"field_staff": payload.field_staff}})
    await log_activity(user, "field_staff_changed", emp.get("name", user_id), "can punch anywhere" if payload.field_staff else "branch area only",
                       entity_type="user", entity_id=user_id, target_user_id=user_id,
                       changes={"field_staff": {"after": payload.field_staff}})
    return {"ok": True}

@api_router.patch("/admin/employees/{user_id}/proxy-attendance")
async def admin_set_proxy_attendance(user_id: str, payload: ProxyAttendancePermission, user: dict = Depends(require_admin)):
    emp = await db.users.find_one({"user_id": user_id}, {"_id": 0, "name": 1, "role": 1,
                                                         "can_mark_proxy_attendance": 1, "proxy_attendance_all_branches": 1})
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    if emp.get("role") != "employee":
        raise HTTPException(status_code=400, detail="Only regular staff can be given this permission")
    allowed = bool(payload.can_mark_proxy_attendance)
    all_branches = bool(payload.proxy_attendance_all_branches) if allowed else False
    before = {
        "can_mark_proxy_attendance": bool(emp.get("can_mark_proxy_attendance")),
        "proxy_attendance_all_branches": bool(emp.get("proxy_attendance_all_branches")),
    }
    after = {"can_mark_proxy_attendance": allowed, "proxy_attendance_all_branches": all_branches}
    await db.users.update_one({"user_id": user_id}, {"$set": after})
    detail = "can mark attendance for colleagues" if allowed else "cannot mark attendance for colleagues"
    if allowed and all_branches:
        detail += " in every branch"
    elif allowed:
        detail += " in their branch"
    await log_activity(user, "proxy_attendance_permission", emp.get("name") or user_id, detail,
                       entity_type="user", entity_id=user_id, target_user_id=user_id,
                       changes={
                           "can_mark_proxy_attendance": {"before": before["can_mark_proxy_attendance"], "after": allowed},
                           "proxy_attendance_all_branches": {"before": before["proxy_attendance_all_branches"], "after": all_branches},
                       })
    return {"ok": True, **after}

@api_router.patch("/admin/employees/{user_id}/scope")
async def admin_set_scope(user_id: str, payload: ScopeUpdate, user: dict = Depends(require_admin)):
    emp = await db.users.find_one({"user_id": user_id}, {"_id": 0, "name": 1, "role": 1})
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    await db.users.update_one({"user_id": user_id}, {"$set": {
        "managed_departments": payload.managed_departments,
        "managed_sites": payload.managed_sites,
    }})
    await log_activity(user, "scope_updated", emp.get("name", user_id),
                       f"departments={payload.managed_departments}, sites={payload.managed_sites}",
                       entity_type="user", entity_id=user_id, target_user_id=user_id,
                       changes={"managed_departments": payload.managed_departments, "managed_sites": payload.managed_sites})
    return {"ok": True}

# ---------- Leave ----------
# One paid leave day per calendar month. Older CL / SL / EL / LOP documents stay
# in the database so past requests and payroll still read their type names.
LEGACY_LEAVE_CODES = ("CL", "SL", "EL", "LOP")
PAID_LEAVE_TYPE = {
    "code": PAID_LEAVE_CODE, "name": PAID_LEAVE_NAME, "policy": "monthly_reset",
    "annual_quota": 0, "monthly_accrual": 1, "paid": True, "color": "#0047FF",
    "requestable": True,
}

async def seed_leave_types():
    existing = await db.leave_types.find_one({"code": PAID_LEAVE_CODE}, {"_id": 0, "type_id": 1})
    if not existing:
        await db.leave_types.insert_one({
            "type_id": f"lt_{uuid.uuid4().hex[:10]}", "active": True,
            "created_at": now_utc().isoformat(), **PAID_LEAVE_TYPE,
        })
        logger.info("Seeded monthly paid leave")
    else:
        await db.leave_types.update_one({"code": PAID_LEAVE_CODE}, {"$set": {
            "name": PAID_LEAVE_NAME, "policy": "monthly_reset", "monthly_accrual": 1,
            "annual_quota": 0, "paid": True, "active": True, "requestable": True,
        }})
    # Retire the old types for new requests. Do not delete them or rewrite leave documents.
    await db.leave_types.update_many(
        {"code": {"$in": list(LEGACY_LEAVE_CODES)}},
        {"$set": {"requestable": False}},
    )

def count_leave_days_raw(start: str, end: str, half_day: bool) -> float:
    try:
        d1 = ddate.fromisoformat(start)
        d2 = ddate.fromisoformat(end)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid dates (use YYYY-MM-DD)") from None
    if d2 < d1:
        raise HTTPException(status_code=400, detail="End date is before start date")
    n = (d2 - d1).days + 1
    if n > 60:
        raise HTTPException(status_code=400, detail="Leave cannot exceed 60 days")
    if half_day:
        if n != 1:
            raise HTTPException(status_code=400, detail="Half-day applies to a single date only")
        return 0.5
    return float(n)

def holiday_scope(site: Optional[str]) -> dict:
    """Holidays that apply to someone at `site`: company-wide ones plus their branch's."""
    conds = [{"branches": {"$in": [None, []]}}]
    if site:
        conds.append({"branches": site})
    return {"$or": conds}

def holiday_applies(h: dict, site: Optional[str]) -> bool:
    return not h.get("branches") or (site in h["branches"])

async def branch_sandwich_lop(site: Optional[str]) -> bool:
    """Missing field and unknown branches stay off until an admin opts a branch in."""
    if not site:
        return False
    doc = await db.sites.find_one({"name": site}, {"_id": 0, "leave_sandwich_lop": 1})
    return bool(doc and doc.get("leave_sandwich_lop"))

async def holiday_dates_between(site: Optional[str], start: ddate, end: ddate) -> set:
    """Holidays that apply to `site`, including one day either side for sandwich adjacency."""
    lo = (start - timedelta(days=1)).isoformat()
    hi = (end + timedelta(days=1)).isoformat()
    docs = await db.holidays.find(
        {"date": {"$gte": lo, "$lte": hi}}, {"_id": 0, "date": 1, "branches": 1}
    ).to_list(500)
    return {ddate.fromisoformat(h["date"]) for h in docs if holiday_applies(h, site)}

async def off_dates_for_user(user: dict, start: ddate, end: ddate) -> set:
    """Weekly offs from the employee's work timing when one is saved, else weekly_off (Sunday by default)."""
    dates = []
    cur = start
    while cur <= end:
        dates.append(cur.isoformat())
        cur += timedelta(days=1)
    resolve = await load_resolution({user["user_id"]: user}, dates)
    has_schedule = await db.work_schedules.find_one({"user_id": user["user_id"]}, {"_id": 0, "user_id": 1})
    legacy = set(user.get("weekly_off") if user.get("weekly_off") is not None else DEFAULT_WEEKLY_OFF)
    offs = set()
    cur = start
    while cur <= end:
        if has_schedule:
            timing = resolve(user["user_id"], cur)
            if timing.uses_schedule and not timing.working:
                offs.add(cur)
            elif not timing.uses_schedule and cur.weekday() in legacy:
                offs.add(cur)
        elif cur.weekday() in legacy:
            offs.add(cur)
        cur += timedelta(days=1)
    return offs

def _months_in(start: ddate, end: ddate) -> set:
    months = set()
    cur = start.replace(day=1)
    last = end.replace(day=1)
    while cur <= last:
        months.add(f"{cur.year:04d}-{cur.month:02d}")
        cur = ddate(cur.year + (cur.month == 12), 1 if cur.month == 12 else cur.month + 1, 1)
    return months

async def paid_consumed(user_id: str, months: set) -> dict:
    """Paid days already taken (approved or still pending) in each month, from stored classifications."""
    if not months:
        return {}
    reqs = await db.leave_requests.find(
        {"user_id": user_id, "status": {"$in": ["approved", "pending"]}, "paid_dates": {"$exists": True}},
        {"_id": 0, "paid_dates": 1, "half_day": 1},
    ).to_list(2000)
    used = {}
    for req in reqs:
        portion = Decimal("0.5") if req.get("half_day") else Decimal("1")
        for raw in req.get("paid_dates") or []:
            month = str(raw)[:7]
            if month in months:
                used[month] = used.get(month, Decimal("0")) + portion
    return used

def _leave_numbers(result: dict) -> dict:
    def num(value: Decimal) -> float:
        return float(value)
    return {
        "days": num(result["days"]),
        "paid_days": num(result["paid_days"]),
        "lop_days": num(result["lop_days"]),
        "paid_dates": result["paid_dates"],
        "lop_dates": result["lop_dates"],
    }

async def assess_leave(user: dict, start: str, end: str, half_day: bool) -> dict:
    """Classify a request. Raises when the range is only holidays and weekly offs."""
    count_leave_days_raw(start, end, half_day)
    start_d, end_d = ddate.fromisoformat(start), ddate.fromisoformat(end)
    hols = await holiday_dates_between(user.get("site"), start_d, end_d)
    offs = await off_dates_for_user(user, start_d, end_d)
    sandwich = await branch_sandwich_lop(user.get("site"))
    already = await paid_consumed(user["user_id"], _months_in(start_d, end_d))
    result = classify_leave_days(
        start_d, end_d, half_day, off_dates=offs, holiday_dates=hols,
        sandwich_enabled=sandwich, already_paid=already,
    )
    if result["days"] <= 0:
        in_span = {d.isoformat() for d in hols if start_d <= d <= end_d}
        raise HTTPException(status_code=400, detail=empty_span_message(result["skipped_dates"], in_span))
    numbers = _leave_numbers(result)
    numbers["leave_sandwich_lop"] = sandwich
    numbers["warning_dates"] = leave_warning_dates(result, sandwich)
    return numbers

def fmt_days(n: float) -> str:
    return str(int(n)) if float(n).is_integer() else str(n)

def _portion_in_month(req: dict, month: str) -> float:
    """Paid days of one request that fall in YYYY-MM. Legacy rows without paid_dates use `days` in their start month."""
    dates = req.get("paid_dates")
    portion = 0.5 if req.get("half_day") else 1.0
    if dates is not None:
        return portion * sum(1 for raw in dates if str(raw)[:7] == month)
    if req.get("start_date", "")[:7] == month:
        return float(req.get("paid_days") if req.get("paid_days") is not None else req.get("days") or 0)
    return 0.0

async def leave_balances_for(user_id: str, year: int, ltypes=None, month: Optional[str] = None) -> List[dict]:
    if ltypes is None:
        ltypes = await db.leave_types.find({"active": True, "requestable": {"$ne": False}}, {"_id": 0}).to_list(100)
    reqs = await db.leave_requests.find(
        {"user_id": user_id, "status": {"$in": ["approved", "pending"]}}, {"_id": 0}
    ).to_list(2000)
    now_local = datetime.now(ZoneInfo(DEFAULT_TZ))
    if month is None:
        month = f"{year:04d}-{now_local.month:02d}" if now_local.year == year else f"{year:04d}-01"
    elapsed = 12 if now_local.year > year else (0 if now_local.year < year else now_local.month)
    out = []
    for t in ltypes:
        mine = [r for r in reqs if r.get("type_id") == t["type_id"]]
        if t.get("policy") == "monthly_reset":
            used = sum(_portion_in_month(r, month) for r in mine if r["status"] == "approved")
            pending = sum(_portion_in_month(r, month) for r in mine if r["status"] == "pending")
            entitled = 1.0
        elif t["policy"] == "yearly":
            used = sum(r["days"] for r in mine if r["status"] == "approved" and r.get("year") == year)
            pending = sum(r["days"] for r in mine if r["status"] == "pending" and r.get("year") == year)
            entitled = float(t.get("annual_quota") or 0)
        elif t["policy"] == "monthly":
            used = sum(r["days"] for r in mine if r["status"] == "approved" and r.get("year") == year)
            pending = sum(r["days"] for r in mine if r["status"] == "pending" and r.get("year") == year)
            entitled = round(float(t.get("monthly_accrual") or 0) * elapsed, 1)
        else:
            used = sum(r["days"] for r in mine if r["status"] == "approved" and r.get("year") == year)
            pending = sum(r["days"] for r in mine if r["status"] == "pending" and r.get("year") == year)
            entitled = None
        out.append({
            "type_id": t["type_id"], "name": t["name"], "code": t["code"], "policy": t["policy"],
            "color": t.get("color"), "paid": t.get("paid", True),
            "month": month if t.get("policy") == "monthly_reset" else None,
            "entitled": entitled, "used": used, "pending": pending,
            "available": None if entitled is None else round(entitled - used - pending, 1),
        })
    return out

@api_router.get("/leave/types")
async def leave_types(user: dict = Depends(get_current_user)):
    types = await db.leave_types.find({"active": True, "requestable": {"$ne": False}}, {"_id": 0}).to_list(100)
    return {"types": types}

@api_router.get("/leave/balance")
async def my_leave_balance(user: dict = Depends(get_current_user), year: Optional[int] = None, month: Optional[str] = None):
    now_local = datetime.now(ZoneInfo(DEFAULT_TZ))
    y = year or now_local.year
    if month and (len(month) != 7 or month[4] != "-"):
        raise HTTPException(status_code=400, detail="month must be YYYY-MM")
    m = month or f"{y:04d}-{now_local.month:02d}"
    types = await db.leave_types.find({"active": True, "code": PAID_LEAVE_CODE}, {"_id": 0}).to_list(5)
    return {
        "year": y, "month": m,
        "leave_sandwich_lop": await branch_sandwich_lop(user.get("site")),
        "balances": await leave_balances_for(user["user_id"], y, types, month=m),
    }

@api_router.get("/leave/preview")
async def leave_preview(
    start_date: str, end_date: str, half_day: bool = False, user: dict = Depends(get_current_user),
):
    """What a request would do. The warning lists LOP dates only when this branch has sandwich LOP on."""
    end = start_date if half_day else end_date
    try:
        assessed = await assess_leave(user, start_date, end, half_day)
    except HTTPException as exc:
        if exc.status_code != 400:
            raise
        sandwich = await branch_sandwich_lop(user.get("site"))
        return {"ok": False, "detail": exc.detail, "leave_sandwich_lop": sandwich, "warning_dates": [], "lop_dates": [], "paid_dates": []}
    return {"ok": True, **assessed}

@api_router.get("/leave/me")
async def my_leave_requests(user: dict = Depends(get_current_user), limit: int = 100):
    reqs = await db.leave_requests.find({"user_id": user["user_id"]}, {"_id": 0}).sort("created_at", -1).to_list(limit)
    return {"requests": reqs}

@api_router.post("/leave/request")
async def create_leave_request(payload: LeaveRequestIn, user: dict = Depends(get_current_user)):
    ltype = await db.leave_types.find_one({"type_id": payload.type_id, "active": True}, {"_id": 0})
    if not ltype or ltype.get("requestable") is False or ltype.get("code") != PAID_LEAVE_CODE:
        raise HTTPException(status_code=400, detail="Use the monthly paid leave")
    end = payload.start_date if payload.half_day else payload.end_date
    assessed = await assess_leave(user, payload.start_date, end, payload.half_day)
    overlap = await db.leave_requests.find_one({
        "user_id": user["user_id"],
        "status": {"$in": ["approved", "pending"]},
        "start_date": {"$lte": end},
        "end_date": {"$gte": payload.start_date},
    }, {"_id": 0})
    if overlap:
        raise HTTPException(status_code=400, detail="You already have a leave request covering these dates")
    year = ddate.fromisoformat(payload.start_date).year
    doc = {
        "leave_id": f"lv_{uuid.uuid4().hex[:12]}",
        "user_id": user["user_id"],
        "user_name": user.get("name"),
        "type_id": ltype["type_id"],
        "type_name": ltype["name"],
        "type_code": ltype["code"],
        "start_date": payload.start_date,
        "end_date": end,
        "half_day": payload.half_day,
        "days": assessed["days"],
        "paid_days": assessed["paid_days"],
        "lop_days": assessed["lop_days"],
        "paid_dates": assessed["paid_dates"],
        "lop_dates": assessed["lop_dates"],
        "year": year,
        "reason": (payload.reason or "").strip(),
        "status": "pending",
        "decided_by": None,
        "decided_by_name": None,
        "decision_note": None,
        "decided_at": None,
        "created_at": now_utc().isoformat(),
    }
    await db.leave_requests.insert_one(doc)
    _track(asyncio.create_task(push_leave_filed(user, doc)))
    return {"ok": True, "request": {k: v for k, v in doc.items() if k != "_id"}}

@api_router.post("/leave/{leave_id}/cancel")
async def cancel_leave_request(leave_id: str, user: dict = Depends(get_current_user)):
    req = await db.leave_requests.find_one({"leave_id": leave_id}, {"_id": 0})
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    if req["user_id"] != user["user_id"]:
        if user.get("role") not in ("admin", "sub_admin"):
            raise HTTPException(status_code=403, detail="Not allowed")
        await ensure_in_scope(user, req["user_id"])
    if req["status"] not in ("pending", "approved"):
        raise HTTPException(status_code=400, detail="Already closed")
    await db.leave_requests.update_one({"leave_id": leave_id}, {"$set": {
        "status": "cancelled",
        "cancelled_by": user["user_id"],
        "cancelled_by_name": user.get("name"),
        "decided_at": now_utc().isoformat(),
    }})
    if req["user_id"] != user["user_id"]:
        await log_activity(user, "leave_cancelled", req.get("user_name", req["user_id"]),
                           f"{req['type_name']} {req['start_date']}→{req['end_date']}")
    return {"ok": True}

@api_router.get("/admin/leave")
async def admin_leave_list(
    status: Optional[str] = None,
    user: dict = Depends(require_manager),
):
    ids = await scoped_user_ids(user)
    q = dict(user_filter(ids))
    if status and status != "all":
        q["status"] = status
    reqs = await db.leave_requests.find(q, {"_id": 0}).sort("created_at", -1).to_list(1000)
    emp_ids = list({r["user_id"] for r in reqs})
    emps = await db.users.find({"user_id": {"$in": emp_ids}}, {"_id": 0, "face_descriptor": 0, "password_hash": 0}).to_list(1000)
    emap = {e["user_id"]: e for e in emps}
    for r in reqs:
        e = emap.get(r["user_id"], {})
        r["user_name"] = e.get("name", r.get("user_name"))
        r["email"] = e.get("email")
        r["picture"] = e.get("picture")
        r["department"] = e.get("department")
        r["site"] = e.get("site")
    pending = sum(1 for r in reqs if r["status"] == "pending" and r["user_id"] != user["user_id"])
    return {"requests": reqs, "pending_count": pending}

@api_router.post("/admin/leave/{leave_id}/decide")
async def admin_decide_leave(leave_id: str, payload: LeaveDecision, user: dict = Depends(require_manager)):
    if payload.status not in ("approved", "rejected"):
        raise HTTPException(status_code=400, detail="status must be approved or rejected")
    req = await db.leave_requests.find_one({"leave_id": leave_id}, {"_id": 0})
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    if req["status"] != "pending":
        raise HTTPException(status_code=400, detail="This request has already been decided")
    if req["user_id"] == user["user_id"]:
        raise HTTPException(status_code=403, detail="You cannot decide on your own leave request")
    await ensure_in_scope(user, req["user_id"])
    await db.leave_requests.update_one({"leave_id": leave_id}, {"$set": {
        "status": payload.status,
        "decided_by": user["user_id"],
        "decided_by_name": user.get("name"),
        "decision_note": (payload.note or "").strip(),
        "decided_at": now_utc().isoformat(),
    }})
    await log_activity(user, f"leave_{payload.status}", req.get("user_name", req["user_id"]),
                       f"{req['type_name']} {req['start_date']}→{req['end_date']} ({req['days']}d)",
                       entity_type="leave", entity_id=leave_id, target_user_id=req["user_id"],
                       changes={"status": {"before": "pending", "after": payload.status},
                                "note": (payload.note or "").strip()})
    spawn_user_push(req["user_id"], leave_push_payload(req, payload.status, (payload.note or "").strip(), user.get("name")))
    return {"ok": True}

@api_router.get("/admin/leave/balances")
async def admin_leave_balances(user: dict = Depends(require_manager), year: Optional[int] = None):
    y = year or datetime.now(ZoneInfo(DEFAULT_TZ)).year
    ids = await scoped_user_ids(user)
    emps = await db.users.find(user_filter(ids), {"_id": 0, "user_id": 1, "name": 1, "email": 1, "department": 1}).sort("name", 1).to_list(1000)
    ltypes = await db.leave_types.find({"active": True, "code": PAID_LEAVE_CODE}, {"_id": 0}).to_list(5)
    month = f"{y:04d}-{datetime.now(ZoneInfo(DEFAULT_TZ)).month:02d}" if y == datetime.now(ZoneInfo(DEFAULT_TZ)).year else f"{y:04d}-01"
    rows = []
    for e in emps:
        rows.append({**e, "balances": await leave_balances_for(e["user_id"], y, ltypes, month=month)})
    return {"year": y, "month": month, "rows": rows, "types": ltypes}

@api_router.post("/admin/leave-types")
async def create_leave_type(payload: LeaveTypeIn, user: dict = Depends(require_admin)):
    if payload.policy not in ("yearly", "monthly", "none"):
        raise HTTPException(status_code=400, detail="policy must be yearly, monthly or none")
    code = payload.code.strip().upper()
    if await db.leave_types.find_one({"code": code, "active": True}):
        raise HTTPException(status_code=400, detail="A leave type with this code already exists")
    doc = {
        "type_id": f"lt_{uuid.uuid4().hex[:10]}",
        "name": payload.name.strip(), "code": code, "policy": payload.policy,
        "annual_quota": payload.annual_quota, "monthly_accrual": payload.monthly_accrual,
        "paid": payload.paid, "color": payload.color or "#0047FF",
        "active": True, "created_at": now_utc().isoformat(),
    }
    await db.leave_types.insert_one(doc)
    await log_activity(user, "leave_type_added", doc["name"], f"{payload.policy}")
    return {"ok": True, "type": {k: v for k, v in doc.items() if k != "_id"}}

@api_router.patch("/admin/leave-types/{type_id}")
async def update_leave_type(type_id: str, payload: LeaveTypeIn, user: dict = Depends(require_admin)):
    if payload.policy not in ("yearly", "monthly", "none"):
        raise HTTPException(status_code=400, detail="policy must be yearly, monthly or none")
    code = payload.code.strip().upper()
    clash = await db.leave_types.find_one({"code": code, "active": True, "type_id": {"$ne": type_id}})
    if clash:
        raise HTTPException(status_code=400, detail="A leave type with this code already exists")
    res = await db.leave_types.update_one({"type_id": type_id}, {"$set": {
        "name": payload.name.strip(), "code": code, "policy": payload.policy,
        "annual_quota": payload.annual_quota, "monthly_accrual": payload.monthly_accrual,
        "paid": payload.paid, "color": payload.color or "#0047FF",
    }})
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Leave type not found")
    await log_activity(user, "leave_type_updated", payload.name)
    return {"ok": True}

@api_router.delete("/admin/leave-types/{type_id}")
async def delete_leave_type(type_id: str, user: dict = Depends(require_admin)):
    t = await db.leave_types.find_one({"type_id": type_id}, {"_id": 0})
    if not t:
        raise HTTPException(status_code=404, detail="Leave type not found")
    await db.leave_types.update_one({"type_id": type_id}, {"$set": {"active": False}})
    await log_activity(user, "leave_type_removed", t["name"])
    return {"ok": True}

# ---------- Holiday calendar ----------
@api_router.get("/holidays")
async def list_holidays(user: dict = Depends(get_current_user), year: Optional[int] = None):
    y = year or datetime.now(ZoneInfo(DEFAULT_TZ)).year
    q = {"date": {"$gte": f"{y}-01-01", "$lte": f"{y}-12-31"}}
    if user.get("role") not in ("admin", "sub_admin"):
        q.update(holiday_scope(user.get("site")))
    docs = await db.holidays.find(q, {"_id": 0}).sort("date", 1).to_list(400)
    for d in docs:
        d["branches"] = d.get("branches") or []
        d["can_edit"] = can_edit_holiday(user, d)
    return {"year": y, "holidays": docs}

def can_edit_holiday(user: dict, h: dict) -> bool:
    if user.get("role") == "admin":
        return True
    mine = set(user.get("managed_sites") or [])
    return user.get("role") == "sub_admin" and bool(h.get("branches")) and set(h["branches"]) <= mine

@api_router.post("/admin/holidays")
async def add_holiday(payload: HolidayIn, user: dict = Depends(require_manager)):
    try:
        ddate.fromisoformat(payload.date)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date") from None
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Give the holiday a name")
    branches = sorted({b.strip() for b in payload.branches if b.strip()})
    known = {s["name"] for s in await db.sites.find({}, {"_id": 0, "name": 1}).to_list(500)}
    if set(branches) - known:
        raise HTTPException(status_code=400, detail=f"Unknown branch: {', '.join(sorted(set(branches) - known))}")
    if user.get("role") != "admin":
        mine = set(user.get("managed_sites") or [])
        if not mine:
            raise HTTPException(status_code=403, detail="You don't manage any branch yet. Ask an admin to assign one.")
        if not branches:
            raise HTTPException(status_code=400, detail="Pick at least one of your branches")
        if set(branches) - mine:
            raise HTTPException(status_code=403, detail="You can only mark holidays for your own branches")
    clash_q = {"date": payload.date}
    if branches:
        clash_q["$or"] = [{"branches": {"$in": [None, []]}}, {"branches": {"$in": branches}}]
    clash = await db.holidays.find_one(clash_q, {"_id": 0})
    if clash:
        where = ", ".join(clash.get("branches") or []) or "the whole company"
        raise HTTPException(status_code=400, detail=f"{clash['name']} is already a holiday on this date for {where}")
    doc = {"holiday_id": f"hol_{uuid.uuid4().hex[:10]}", "date": payload.date, "name": name, "branches": branches,
           "created_by": user["user_id"], "created_at": now_utc().isoformat()}
    await db.holidays.insert_one(doc)
    await log_activity(user, "holiday_added", doc["name"], f"{doc['date']} · {', '.join(branches) or 'whole company'}")
    return {"ok": True, "holiday": {k: v for k, v in doc.items() if k != "_id"}}

@api_router.delete("/admin/holidays/{holiday_id}")
async def delete_holiday(holiday_id: str, user: dict = Depends(require_manager)):
    doc = await db.holidays.find_one({"holiday_id": holiday_id}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Not found")
    if not can_edit_holiday(user, doc):
        raise HTTPException(status_code=403, detail="You can only remove holidays for your own branches")
    await db.holidays.delete_one({"holiday_id": holiday_id})
    await log_activity(user, "holiday_removed", doc["name"], doc["date"])
    return {"ok": True}

# ---------- Announcements ----------
def _announcement_target(user: dict, payload: AnnouncementIn) -> tuple:
    audience = payload.audience or "all"
    branches = sorted({b.strip() for b in (payload.branches or []) if b and b.strip()})
    if user.get("role") != "admin":
        mine = set(user.get("managed_sites") or [])
        if not mine:
            raise HTTPException(status_code=403, detail="You don't manage any branch yet. Ask an admin to assign one.")
        if audience == "all" or not branches:
            raise HTTPException(status_code=400, detail="Pick at least one of your branches")
        if set(branches) - mine:
            raise HTTPException(status_code=403, detail="You can only post notices for your own branches")
        return "branches", branches
    if audience == "branches":
        if not branches:
            raise HTTPException(status_code=400, detail="Pick at least one branch")
        return "branches", branches
    return "all", []

NOTICE_STAFF_ROLES = ("employee", "sub_admin")

def _notice_targets(notice: dict, staff: List[dict], scope) -> List[dict]:
    """Active staff the notice is for. Pending invites and the author are not in the count.
    `scope` is None for an admin. A sub-admin only sees people already in their team."""
    targets = []
    for person in staff:
        if person.get("user_id") == notice.get("author_id"):
            continue
        if not announcement_visible(notice, person):
            continue
        if scope is not None and person["user_id"] not in scope:
            continue
        targets.append(person)
    return targets

async def _notice_staff() -> List[dict]:
    return await db.users.find(
        {"role": {"$in": list(NOTICE_STAFF_ROLES)}, "pending_invite": {"$ne": True}},
        {"_id": 0, "user_id": 1, "name": 1, "site": 1, "role": 1, "managed_sites": 1},
    ).to_list(5000)

async def announcement_progress(rows: List[dict], viewer: dict) -> dict:
    if not rows or viewer.get("role") not in ("admin", "sub_admin"):
        return {}
    staff = await _notice_staff()
    scope = await scoped_user_ids(viewer) if viewer.get("role") == "sub_admin" else None
    ids = [row["announcement_id"] for row in rows if row.get("announcement_id")]
    seen: dict = {}
    if ids:
        for rec in await db.announcement_reads.find(
            {"announcement_id": {"$in": ids}}, {"_id": 0, "announcement_id": 1, "user_id": 1},
        ).to_list(20000):
            seen.setdefault(rec["announcement_id"], set()).add(rec["user_id"])
    progress = {}
    for row in rows:
        targets = _notice_targets(row, staff, scope)
        readers = seen.get(row.get("announcement_id"), set())
        progress[row.get("announcement_id")] = {
            "read": sum(1 for person in targets if person["user_id"] in readers),
            "total": len(targets),
        }
    return progress

async def attach_announcement_state(rows: List[dict], viewer: dict) -> List[dict]:
    if not rows:
        return []
    ids = [row["announcement_id"] for row in rows if row.get("announcement_id")]
    mine = {}
    if ids:
        for rec in await db.announcement_reads.find(
            {"user_id": viewer["user_id"], "announcement_id": {"$in": ids}},
            {"_id": 0, "announcement_id": 1, "read_at": 1},
        ).to_list(len(ids)):
            mine[rec["announcement_id"]] = rec.get("read_at")
    progress = await announcement_progress(rows, viewer)
    out = []
    for row in rows:
        read_at = mine.get(row.get("announcement_id"))
        item = {**row, "read_at": read_at, "unread": not read_at}
        stats = progress.get(row.get("announcement_id"))
        if stats:
            item["read_count"] = stats["read"]
            item["target_count"] = stats["total"]
        out.append(item)
    return out

@api_router.get("/announcements")
async def list_announcements(user: dict = Depends(get_current_user), limit: int = 20):
    # Read every notice, then filter. A query that required `audience` would hide
    # pre-existing documents that have no audience field, including from an admin.
    docs = await db.announcements.find({}, {"_id": 0}).to_list(500)
    visible = select_announcements(docs, user, 100)
    annotated = await attach_announcement_state(visible, user)
    try:
        cap = int(limit)
    except (TypeError, ValueError):
        cap = 20
    cap = max(1, min(cap, 100))
    return {
        "announcements": annotated[:cap],
        "unread_count": sum(1 for row in annotated if row.get("unread")),
    }

@api_router.post("/announcements/{announcement_id}/read")
async def acknowledge_announcement(announcement_id: str, user: dict = Depends(get_current_user)):
    """Idempotent. The first acknowledgement keeps its read_at."""
    doc = await db.announcements.find_one({"announcement_id": announcement_id}, {"_id": 0})
    if not doc or not announcement_visible(doc, user):
        raise HTTPException(status_code=404, detail="Not found")
    now = now_utc().isoformat()
    try:
        await db.announcement_reads.insert_one({
            "announcement_id": announcement_id,
            "user_id": user["user_id"],
            "read_at": now,
        })
        read_at = now
    except DuplicateKeyError:
        existing = await db.announcement_reads.find_one(
            {"announcement_id": announcement_id, "user_id": user["user_id"]},
            {"_id": 0, "read_at": 1},
        )
        read_at = (existing or {}).get("read_at") or now
    try:
        await db.notice_reads.update_one(
            {"notice_id": announcement_id, "user_id": user["user_id"]},
            {"$setOnInsert": {
                "notice_id": announcement_id, "announcement_id": announcement_id,
                "user_id": user["user_id"], "read_at": read_at,
            }},
            upsert=True,
        )
    except Exception:
        logger.info("Could not write notice_reads for %s", announcement_id)
    return {"ok": True, "announcement_id": announcement_id, "read_at": read_at}

@api_router.get("/admin/announcements/{announcement_id}/receipts")
async def announcement_receipts(announcement_id: str, user: dict = Depends(require_manager)):
    doc = await db.announcements.find_one({"announcement_id": announcement_id}, {"_id": 0})
    if not doc or not announcement_visible(doc, user):
        raise HTTPException(status_code=404, detail="Not found")
    staff = await _notice_staff()
    scope = await scoped_user_ids(user) if user.get("role") == "sub_admin" else None
    targets = _notice_targets(doc, staff, scope)
    reads = {
        rec["user_id"]: rec.get("read_at")
        for rec in await db.announcement_reads.find(
            {"announcement_id": announcement_id}, {"_id": 0, "user_id": 1, "read_at": 1},
        ).to_list(5000)
    }
    for rec in await db.notice_reads.find(
        {"notice_id": announcement_id}, {"_id": 0, "user_id": 1, "read_at": 1},
    ).to_list(5000):
        reads.setdefault(rec["user_id"], rec.get("read_at"))
    read, unread = [], []
    for person in targets:
        row = {"user_id": person["user_id"], "name": person.get("name"), "site": person.get("site")}
        if person["user_id"] in reads:
            read.append({**row, "read_at": reads[person["user_id"]]})
        else:
            unread.append(row)
    read.sort(key=lambda row: row.get("read_at") or "")
    unread.sort(key=lambda row: (row.get("name") or "").lower())
    return {
        "announcement_id": announcement_id,
        "read_count": len(read),
        "target_count": len(targets),
        "read": read,
        "unread": unread,
    }

@api_router.post("/admin/announcements")
async def add_announcement(payload: AnnouncementIn, user: dict = Depends(require_manager)):
    if not payload.title.strip():
        raise HTTPException(status_code=400, detail="Title required")
    audience, branches = _announcement_target(user, payload)
    if branches:
        known = {s["name"] for s in await db.sites.find({}, {"_id": 0, "name": 1}).to_list(500)}
        unknown = set(branches) - known
        if unknown:
            raise HTTPException(status_code=400, detail=f"Unknown branch: {', '.join(sorted(unknown))}")
    doc = {
        "announcement_id": f"ann_{uuid.uuid4().hex[:10]}",
        "title": payload.title.strip(), "body": payload.body.strip(),
        "pinned": payload.pinned, "author_id": user["user_id"], "author_name": user.get("name"),
        "audience": audience, "branches": branches,
        "created_at": now_utc().isoformat(), "notify_phones": payload.notify_phones,
    }
    await db.announcements.insert_one(doc)
    if payload.notify_phones:
        _track(asyncio.create_task(push_announcement(dict(doc))))
    where = "whole company" if audience == "all" else ", ".join(branches)
    await log_activity(user, "announcement_posted", doc["title"], where)
    return {"ok": True, "announcement": {k: v for k, v in doc.items() if k != "_id"}}

@api_router.delete("/admin/announcements/{announcement_id}")
async def delete_announcement(announcement_id: str, user: dict = Depends(require_manager)):
    doc = await db.announcements.find_one({"announcement_id": announcement_id}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Not found")
    if user.get("role") != "admin" and doc.get("author_id") != user["user_id"]:
        raise HTTPException(status_code=403, detail="You can only remove your own notices")
    await db.announcements.delete_one({"announcement_id": announcement_id})
    await log_activity(user, "announcement_removed", doc["title"])
    return {"ok": True}

# ---------- Activity log ----------
@api_router.get("/admin/activity")
async def admin_activity(
    user: dict = Depends(require_admin),
    action: Optional[str] = None, person: Optional[str] = None, q: Optional[str] = None,
    from_date: Optional[str] = Query(None, alias="from"), to_date: Optional[str] = Query(None, alias="to"),
    page: int = Query(1, ge=1), page_size: int = Query(25, ge=5, le=100),
):
    filt: dict = {}
    if action:
        filt["action"] = action
    if person:
        rx = {"$regex": re.escape(person), "$options": "i"}
        filt["$or"] = [{"actor_name": rx}, {"target_name": rx}]
    if q:
        rx = {"$regex": re.escape(q), "$options": "i"}
        filt.setdefault("$and", []).append({"$or": [{"actor_name": rx}, {"target_name": rx}, {"details": rx}, {"action": rx}]})
    if from_date or to_date:
        rng = {}
        tz = ZoneInfo(user.get("timezone") or DEFAULT_TZ)
        if from_date:
            rng["$gte"] = datetime.combine(ddate.fromisoformat(from_date), dtime(0, 0), tz).astimezone(timezone.utc).isoformat()
        if to_date:
            rng["$lt"] = datetime.combine(ddate.fromisoformat(to_date) + timedelta(days=1), dtime(0, 0), tz).astimezone(timezone.utc).isoformat()
        filt["created_at"] = rng
    total = await db.activity_log.count_documents(filt)
    docs = await db.activity_log.find(filt, {"_id": 0}).sort("created_at", -1).skip((page - 1) * page_size).to_list(page_size)
    actions = sorted(await db.activity_log.distinct("action"))
    return {"entries": docs, "total": total, "page": page, "page_size": page_size, "actions": actions}

# ---------- Analytics ----------
@api_router.get("/admin/analytics")
async def admin_analytics(days: int = 14, user: dict = Depends(require_manager)):
    days = max(3, min(days, 90))
    ids = await scoped_user_ids(user)
    uf = user_filter(ids)
    today_local = datetime.now(ZoneInfo(user.get("timezone") or DEFAULT_TZ)).date()
    start = today_local - timedelta(days=days - 1)
    from_s, to_s = start.isoformat(), today_local.isoformat()

    records = await db.attendance.find(
        {"date": {"$gte": from_s, "$lte": to_s}, **uf}, {"_id": 0}
    ).to_list(20000)
    leaves = await db.leave_requests.find(
        {"status": "approved", "start_date": {"$lte": to_s}, "end_date": {"$gte": from_s}, **uf}, {"_id": 0}
    ).to_list(5000)
    headcount = await db.users.count_documents(uf)

    shift_users = {u["user_id"] for u in await db.users.find({**uf, "shift_start": {"$nin": [None, ""]}}, {"_id": 0, "user_id": 1}).to_list(5000)}
    daily = {}
    for i in range(days):
        d = (start + timedelta(days=i)).isoformat()
        daily[d] = {"date": d, "present": 0, "late": 0, "on_leave": 0, "work_hours": 0.0}
    seen = set()
    for r in records:
        row = daily.get(r["date"])
        if not row:
            continue
        key = (r["date"], r["user_id"])
        if key not in seen:
            seen.add(key)
            row["present"] += 1
            if (r.get("late_by_minutes") or 0) > 0 and r["user_id"] in shift_users:
                row["late"] += 1
        row["work_hours"] += round((r.get("net_work_minutes") or 0) / 60.0, 2)
    for lv in leaves:
        s = max(ddate.fromisoformat(lv["start_date"]), start)
        e = min(ddate.fromisoformat(lv["end_date"]), today_local)
        cur = s
        while cur <= e:
            row = daily.get(cur.isoformat())
            if row:
                row["on_leave"] += 1
            cur += timedelta(days=1)
    for row in daily.values():
        row["work_hours"] = round(row["work_hours"], 1)

    leave_by_type = {}
    for lv in leaves:
        leave_by_type[lv["type_name"]] = leave_by_type.get(lv["type_name"], 0) + lv["days"]

    dept_rows = await db.users.find(uf, {"_id": 0, "department": 1}).to_list(2000)
    dept_counts = {}
    for d in dept_rows:
        key = d.get("department") or "Unassigned"
        dept_counts[key] = dept_counts.get(key, 0) + 1

    return {
        "from": from_s, "to": to_s, "headcount": headcount,
        "daily": list(daily.values()),
        "leave_by_type": [{"name": k, "days": v} for k, v in sorted(leave_by_type.items(), key=lambda x: -x[1])],
        "departments": [{"name": k, "count": v} for k, v in sorted(dept_counts.items(), key=lambda x: -x[1])],
    }

# ---------- Reports ----------
async def build_report(from_date: str, to_date: str, user_ids=None) -> List[dict]:
    """Build per-employee aggregated report for date range (inclusive)."""
    await auto_close_stale_sessions()
    uf = user_filter(user_ids)
    users = await db.users.find(uf, {"_id": 0, "face_descriptor": 0, "password_hash": 0}).to_list(1000)
    # All records in range
    records = await db.attendance.find(
        {"date": {"$gte": from_date, "$lte": to_date}, **uf}, {"_id": 0}
    ).to_list(20000)
    by_user = {}
    for r in records:
        by_user.setdefault(r["user_id"], []).append(r)

    # Generate date list
    d_from = datetime.fromisoformat(from_date).date()
    d_to = datetime.fromisoformat(to_date).date()
    total_days = (d_to - d_from).days + 1
    all_dates = {(d_from + timedelta(days=i)).isoformat() for i in range(total_days)}

    holiday_docs = await db.holidays.find(
        {"date": {"$gte": from_date, "$lte": to_date}}, {"_id": 0, "date": 1, "branches": 1}
    ).to_list(2000)

    leaves = await db.leave_requests.find(
        {"status": "approved", "start_date": {"$lte": to_date}, "end_date": {"$gte": from_date}, **uf}, {"_id": 0}
    ).to_list(20000)
    leave_dates_by_user = {}
    for lv in leaves:
        s = max(datetime.fromisoformat(lv["start_date"]).date(), d_from)
        e = min(datetime.fromisoformat(lv["end_date"]).date(), d_to)
        cur = s
        while cur <= e:
            leave_dates_by_user.setdefault(lv["user_id"], set()).add(cur.isoformat())
            cur += timedelta(days=1)

    joined = {p["user_id"]: p.get("date_of_joining") for p in await db.employee_profiles.find(
        {"user_id": {"$in": [u["user_id"] for u in users]}}, {"_id": 0, "user_id": 1, "date_of_joining": 1}).to_list(5000)}
    timed = {s["user_id"] for s in await db.work_schedules.find({}, {"_id": 0, "user_id": 1}).to_list(10000)}
    timed.update(s["user_id"] for s in await db.work_schedule_overrides.find({}, {"_id": 0, "user_id": 1}).to_list(20000))
    rows = []
    for u in users:
        recs = by_user.get(u["user_id"], [])
        present_dates = {r["date"] for r in recs}
        leave_dates = leave_dates_by_user.get(u["user_id"], set())
        holiday_dates = {h["date"] for h in holiday_docs if holiday_applies(h, u.get("site"))}
        has_shift = bool(u.get("shift_start"))
        late_dates = {r["date"] for r in recs if (has_shift or u["user_id"] in timed) and (r.get("late_by_minutes") or 0) > 0}
        jd = joined.get(u["user_id"]) or (u.get("created_at") or "")[:10] or None
        counts: dict = {}
        today_d = datetime.now(ZoneInfo(u.get("timezone") or DEFAULT_TZ)).date()
        for d in all_dates:
            st = day_status(ddate.fromisoformat(d), today=today_d, present=d in present_dates, late=d in late_dates,
                            on_leave=d in leave_dates, holiday=d in holiday_dates,
                            weekly_off=u.get("weekly_off", DEFAULT_WEEKLY_OFF), has_shift=has_shift,
                            joined=ddate.fromisoformat(jd) if jd else None, pending_invite=bool(u.get("pending_invite")))
            counts[st] = counts.get(st, 0) + 1
        absent_days = counts.get("absent", 0)
        late_days = len(late_dates)
        total_late = sum((r.get("late_by_minutes") or 0) for r in recs)
        total_work = sum((r.get("net_work_minutes") or 0) for r in recs)
        total_break = sum((r.get("total_break_minutes") or 0) for r in recs)
        over_break_days = sum(1 for r in recs if r.get("over_break"))
        punch_counts = {}
        for r in recs:
            key = r.get("check_in_branch") or "Outside / no zone"
            punch_counts[key] = punch_counts.get(key, 0) + 1
        rows.append({
            "punch_branches": ", ".join(f"{k} ({v})" for k, v in sorted(punch_counts.items(), key=lambda x: -x[1])),
            "user_id": u["user_id"],
            "name": u.get("name", ""),
            "email": u.get("email", ""),
            "department": u.get("department"),
            "site": u.get("site"),
            "shift_start": u.get("shift_start"),
            "shift_end": u.get("shift_end"),
            "break_max_minutes": u.get("break_max_minutes", 60),
            "present_days": len(present_dates),
            "leave_days": len(leave_dates),
            "holiday_days": counts.get("holiday", 0),
            "absent_days": absent_days,
            "weekly_off_days": counts.get("weekly_off", 0),
            "no_shift_days": counts.get("no_shift", 0),
            "not_joined_days": counts.get("not_joined", 0),
            "future_days": counts.get("future", 0),
            "overtime_minutes": sum((r.get("overtime_minutes") or 0) for r in recs),
            "auto_closed_sessions": sum(1 for r in recs if r.get("auto_closed")),
            "over_cap_sessions": sum(1 for r in recs if r.get("over_cap")),
            "late_days": late_days,
            "total_late_minutes": total_late,
            "total_work_minutes": total_work,
            "total_break_minutes": total_break,
            "over_break_days": over_break_days,
            "sessions": len(recs),
        })
    rows.sort(key=lambda x: x["name"].lower())
    return rows

def filter_report_rows(rows: List[dict], branch: Optional[str], department: Optional[str], employee: Optional[str]) -> List[dict]:
    return [r for r in rows if (not branch or r.get("site") == branch)
            and (not department or r.get("department") == department) and (not employee or r["user_id"] == employee)]

@api_router.get("/admin/reports")
async def admin_reports(
    from_date: str = Query(..., alias="from"),
    to_date: str = Query(..., alias="to"),
    branch: Optional[str] = None,
    department: Optional[str] = None,
    employee: Optional[str] = None,
    user: dict = Depends(require_manager),
):
    rows = filter_report_rows(await build_report(from_date, to_date, await scoped_user_ids(user)), branch, department, employee)
    return {"from": from_date, "to": to_date, "rows": rows}

@api_router.get("/admin/reports.csv")
async def admin_reports_csv(
    request: Request,
    from_date: str = Query(..., alias="from"),
    to_date: str = Query(..., alias="to"),
    branch: Optional[str] = None,
    department: Optional[str] = None,
    employee: Optional[str] = None,
):
    u = await manager_from_request(request)

    rows = filter_report_rows(await build_report(from_date, to_date, await scoped_user_ids(u)), branch, department, employee)
    data = []
    for r in rows:
        hours = (r["total_work_minutes"] or 0) // 60
        mins = (r["total_work_minutes"] or 0) % 60
        data.append([
            r["name"], r["email"], r.get("department") or "", r.get("site") or "", r.get("punch_branches") or "",
            r["shift_start"] or "", r["shift_end"] or "",
            r["break_max_minutes"], r["present_days"], r["leave_days"], r["holiday_days"], r["weekly_off_days"], r["no_shift_days"], r["absent_days"],
            r["late_days"], r["total_late_minutes"],
            f"{hours}h {mins}m",
            r["total_break_minutes"], r["over_break_days"], r["sessions"], r["auto_closed_sessions"],
        ])
    return csv_response([
        "Employee", "Email", "Department", "Home Branch", "Punched At", "Shift Start", "Shift End", "Break Limit (min)",
        "Present Days", "Leave Days", "Holidays", "Weekly Off Days", "No Shift Days", "Absent Days", "Late Days", "Total Late (min)",
        "Total Work (h:m)", "Total Break (min)", "Over-Break Days", "Sessions", "Auto-closed (missed checkout)",
    ], data, f"attendance_report_{from_date}_to_{to_date}.csv")

# ---------- Push subscription endpoints ----------
@api_router.get("/push/public-key")
async def push_public_key(user: dict = Depends(get_current_user)):
    return {"public_key": VAPID_PUBLIC_KEY}

@api_router.get("/push/status")
async def push_status(endpoint: Optional[str] = None, user: dict = Depends(get_current_user)):
    devices = await db.push_subscriptions.count_documents({"user_id": user["user_id"]})
    mine = await db.push_subscriptions.find_one({"endpoint": endpoint, "user_id": user["user_id"]}, {"_id": 0}) if endpoint else None
    mine = mine or {}
    return {
        "devices": devices, "this_device": bool(mine), "silent": bool(mine.get("silent")),
        **preference_flags(mine),
    }

@api_router.patch("/push/subscribe")
async def push_update_device(payload: PushDeviceSettings, user: dict = Depends(get_current_user)):
    updates = payload.model_dump(exclude={"endpoint"}, exclude_none=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No changes")
    res = await db.push_subscriptions.update_one(
        {"endpoint": payload.endpoint, "user_id": user["user_id"]}, {"$set": updates}
    )
    if not res.matched_count:
        raise HTTPException(status_code=404, detail="This phone isn't subscribed")
    return {"ok": True, **updates}

@api_router.post("/push/subscribe")
async def push_subscribe(payload: PushSubscriptionIn, request: Request, user: dict = Depends(get_current_user)):
    if not payload.endpoint.startswith("https://"):
        raise HTTPException(status_code=400, detail="Invalid push endpoint")
    now_iso = now_utc().isoformat()
    await db.push_subscriptions.update_one({"endpoint": payload.endpoint}, {
        "$set": {"endpoint": payload.endpoint, "keys": payload.keys.model_dump(), "user_id": user["user_id"],
                 "user_agent": request.headers.get("user-agent", "")[:200], "updated_at": now_iso},
        "$setOnInsert": {"created_at": now_iso, "silent": False},
    }, upsert=True)
    return {"ok": True}

@api_router.delete("/push/subscribe")
async def push_unsubscribe(endpoint: str, user: dict = Depends(get_current_user)):
    await db.push_subscriptions.delete_one({"endpoint": endpoint, "user_id": user["user_id"]})
    return {"ok": True}

@api_router.post("/push/test")
async def push_test(user: dict = Depends(get_current_user)):
    subs = await db.push_subscriptions.find({"user_id": user["user_id"]}, {"_id": 0}).to_list(50)
    if not subs:
        raise HTTPException(status_code=400, detail="No device is subscribed yet")
    manager = user.get("role") in ("admin", "sub_admin")
    sent = await push_to_subscriptions(subs, {
        "title": "Kelasa notifications are on",
        "body": "You'll get a notification when someone leaves a branch area." if manager
                else "You'll get a notification when your leave is approved or rejected.",
        "tag": "kelasa-test", "url": PUSH_URL["test_manager"] if manager else PUSH_URL["test_employee"],
    })
    return {"ok": True, "sent": sent, "devices": len(subs)}

# ---------- Geofence alerts ----------
DEFAULT_ESCALATE_MINUTES = 30

async def escalate_minutes() -> int:
    doc = await db.settings.find_one({"key": "geofence"}, {"_id": 0})
    return (doc or {}).get("escalate_minutes") or DEFAULT_ESCALATE_MINUTES

async def resolve_alerts(query: dict, resolved_iso: str, reason: str):
    every = await escalate_minutes()
    for a in await db.geofence_alerts.find(query, {"_id": 0}).to_list(100):
        a["resolved_at"] = resolved_iso
        e = enrich_alert(a, every)
        await db.geofence_alerts.update_one({"alert_id": a["alert_id"]}, {"$set": {
            "resolved_at": resolved_iso, "resolved_reason": reason,
            "final_minutes": e["minutes_outside"], "final_level": e["escalation_level"],
        }})

async def hydrate_alert_places(alerts: List[dict]) -> List[dict]:
    """Fill branch circle fields for alerts saved before those columns existed."""
    names = [a.get("nearest_branch") for a in alerts if a.get("nearest_branch") and a.get("branch_lat") is None]
    sites = []
    if names:
        sites = await db.sites.find({"name": {"$in": list(set(names))}}, {"_id": 0}).to_list(200)
    by_name = {site.get("name"): site for site in sites}
    for alert in alerts:
        if alert.get("branch_lat") is None and alert.get("nearest_branch"):
            alert.update({k: v for k, v in branch_snapshot(by_name.get(alert["nearest_branch"])).items() if v is not None or k not in alert})
        if alert.get("photo_expired"):
            alert["photo_path"] = None
    return alerts


def enrich_alert(a: dict, every: int) -> dict:
    end = parse_iso(a["resolved_at"]) if a.get("resolved_at") else now_utc()
    minutes = a.get("final_minutes")
    if minutes is None:
        minutes = max(0, int((end - parse_iso(a["created_at"])).total_seconds() // 60))
    level = a["final_level"] if a.get("final_level") is not None else minutes // every
    a["minutes_outside"] = minutes
    a["escalation_level"] = level
    # Acknowledge ends this outing. Minutes keep growing while they stay
    # outside, including when the last ping is hours old, but that must not
    # put the Overview card back. A new alert is only inserted after this one
    # is resolved (they return, check out, or the shift auto-closes).
    a["needs_attention"] = not a.get("resolved_at") and not a.get("acknowledged_at")
    return a

@api_router.get("/admin/settings/geofence")
async def get_geofence_settings(user: dict = Depends(require_manager)):
    return {"escalate_minutes": await escalate_minutes()}

@api_router.put("/admin/settings/geofence")
async def put_geofence_settings(payload: GeofenceSettings, user: dict = Depends(require_admin)):
    if not (5 <= payload.escalate_minutes <= 480):
        raise HTTPException(status_code=400, detail="Escalation must be between 5 and 480 minutes")
    await db.settings.update_one({"key": "geofence"}, {"$set": {"escalate_minutes": payload.escalate_minutes}}, upsert=True)
    await log_activity(user, "geofence_settings", "Leaving-area alerts", f"repeat every {payload.escalate_minutes} min")
    return {"escalate_minutes": payload.escalate_minutes}

@api_router.get("/admin/geofence-alerts")
async def admin_geofence_alerts(user: dict = Depends(require_manager)):
    uf = user_filter(await scoped_user_ids(user))
    every = await escalate_minutes()
    active = await db.geofence_alerts.find({"resolved_at": None, **uf}, {"_id": 0}).sort("created_at", -1).to_list(200)
    since = (now_utc() - timedelta(hours=24)).isoformat()
    recent = await db.geofence_alerts.find(
        {"resolved_at": {"$ne": None}, "created_at": {"$gte": since}, **uf}, {"_id": 0}
    ).sort("created_at", -1).to_list(50)
    active_rows = [enrich_alert(a, every) for a in active]
    recent_rows = [enrich_alert(a, every) for a in recent]
    await hydrate_alert_places(active_rows + recent_rows)
    return {
        "escalate_minutes": every,
        "active": active_rows,
        "recent": recent_rows,
    }

async def alert_history(user: dict, from_date: str, to_date: str) -> dict:
    every = await escalate_minutes()
    docs = await db.geofence_alerts.find(
        {"date": {"$gte": from_date, "$lte": to_date}, **user_filter(await scoped_user_ids(user))}, {"_id": 0}
    ).sort("created_at", -1).to_list(5000)
    rows = [enrich_alert(a, every) for a in docs]
    await hydrate_alert_places(rows)
    return {"from": from_date, "to": to_date, "escalate_minutes": every, "alerts": rows}

@api_router.get("/admin/geofence-alerts/history")
async def admin_alert_history(
    from_date: str = Query(..., alias="from"),
    to_date: str = Query(..., alias="to"),
    user: dict = Depends(require_manager),
):
    return await alert_history(user, from_date, to_date)

@api_router.get("/admin/geofence-alerts/history.csv")
async def admin_alert_history_csv(
    request: Request,
    from_date: str = Query(..., alias="from"),
    to_date: str = Query(..., alias="to"),
):
    u = await manager_from_request(request)
    data = await alert_history(u, from_date, to_date)
    tz = u.get("timezone") or DEFAULT_TZ
    fmt = lambda iso: to_local(iso, tz).strftime("%H:%M") if iso else ""  # noqa: E731
    rows = [[
        a["date"], a.get("name") or "", fmt(a["created_at"]),
        fmt(a.get("resolved_at")) or "Still outside", a.get("resolved_reason") or "",
        a["minutes_outside"], a.get("distance_m") or "", a.get("nearest_branch") or "",
        a["escalation_level"], a.get("acknowledged_by") or "",
    ] for a in data["alerts"]]
    return csv_response([
        "Date", "Employee", "Left At", "Returned At", "How It Ended", "Minutes Outside",
        "Last Distance (m)", "Nearest Branch", "Repeat Alerts", "Acknowledged By",
    ], rows, f"left_area_log_{from_date}_to_{to_date}.csv")

@api_router.post("/admin/geofence-alerts/{alert_id}/ack")
async def admin_ack_geofence_alert(alert_id: str, user: dict = Depends(require_manager)):
    alert = await db.geofence_alerts.find_one({"alert_id": alert_id}, {"_id": 0})
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    await ensure_in_scope(user, alert["user_id"])
    level = enrich_alert(dict(alert), await escalate_minutes())["escalation_level"]
    await db.geofence_alerts.update_one({"alert_id": alert_id}, {"$set": {
        "acknowledged_by": user.get("name"), "acknowledged_at": now_utc().isoformat(), "acknowledged_level": level,
    }})
    return {"ok": True}

# ---------- Anomaly alerts (anti-proxy) ----------
def anomaly_scope_filter(ids):
    if ids is None:
        return {}
    id_list = list(ids)
    return {"$or": [{"user_id": {"$in": id_list}}, {"involved_user_ids": {"$in": id_list}}]}


async def ensure_anomaly_scope(actor: dict, alert: dict):
    ids = await scoped_user_ids(actor)
    if ids is None:
        return
    involved = set(alert.get("involved_user_ids") or [])
    if alert.get("user_id"):
        involved.add(alert["user_id"])
    if not (involved & set(ids)):
        raise HTTPException(status_code=403, detail="This employee is not in your team")


@api_router.get("/admin/anomalies")
async def admin_anomalies(
    user: dict = Depends(require_manager),
    anomaly_type: Optional[str] = Query(None, alias="type"),
    status: Optional[str] = None,
    branch: Optional[str] = None,
    from_date: Optional[str] = Query(None, alias="from"),
    to_date: Optional[str] = Query(None, alias="to"),
):
    await anomalies.scan_recent(db)
    filt: dict = {**anomaly_scope_filter(await scoped_user_ids(user))}
    if anomaly_type:
        if anomaly_type not in anomalies.ANOMALY_TYPES:
            raise HTTPException(status_code=400, detail="Unknown anomaly type")
        filt["type"] = anomaly_type
    if status in ("open", "acknowledged"):
        filt["status"] = status
    if branch:
        filt["$and"] = filt.get("$and", []) + [{"$or": [{"site": branch}, {"details.branch_name": branch}, {"details.sites": branch}]}]
    from_date = (from_date or "").strip() or None
    to_date = (to_date or "").strip() or None
    if from_date or to_date:
        rng = {}
        if from_date:
            rng["$gte"] = from_date
        if to_date:
            rng["$lte"] = to_date
        filt["date"] = rng
    docs = await db.anomaly_alerts.find(filt, {"_id": 0}).sort([("date", -1), ("created_at", -1)]).to_list(1000)
    items = [anomalies.public_alert(d) for d in docs]
    open_count = sum(1 for item in items if item["status"] == "open")
    return {
        "items": items,
        "open_count": open_count,
        "rules": {
            "face_mismatch_threshold": anomalies.FACE_MISMATCH_THRESHOLD,
            "face_mismatch_window": "same_day",
            "out_of_branch_meters": anomalies.OUT_OF_BRANCH_METERS,
            "shared_device_window": "same_day",
        },
    }


@api_router.get("/admin/anomalies/summary")
async def admin_anomalies_summary(user: dict = Depends(require_manager)):
    await anomalies.scan_recent(db)
    filt = {"status": "open", **anomaly_scope_filter(await scoped_user_ids(user))}
    docs = await db.anomaly_alerts.find(filt, {"_id": 0, "type": 1}).to_list(1000)
    by_type = {kind: 0 for kind in anomalies.ANOMALY_TYPES}
    for doc in docs:
        if doc.get("type") in by_type:
            by_type[doc["type"]] += 1
    return {"open_count": len(docs), "by_type": by_type}


@api_router.post("/admin/anomalies/{alert_id}/ack")
async def admin_ack_anomaly(alert_id: str, user: dict = Depends(require_manager)):
    alert = await db.anomaly_alerts.find_one({"alert_id": alert_id}, {"_id": 0})
    if not alert:
        raise HTTPException(status_code=404, detail="Anomaly not found")
    await ensure_anomaly_scope(user, alert)
    if alert.get("acknowledged_at") or alert.get("status") == "acknowledged":
        return {"ok": True, "alert": anomalies.public_alert(alert)}
    now = now_utc().isoformat()
    await db.anomaly_alerts.update_one({"alert_id": alert_id, "status": {"$ne": "acknowledged"}}, {"$set": {
        "status": "acknowledged",
        "acknowledged_at": now,
        "acknowledged_by": user["user_id"],
        "acknowledged_by_name": user.get("name"),
        "updated_at": now,
    }})
    saved = await db.anomaly_alerts.find_one({"alert_id": alert_id}, {"_id": 0})
    await log_activity(
        user, "anomaly_acknowledged", alert.get("user_name") or alert.get("user_id") or alert_id,
        alert.get("summary") or alert.get("type") or "",
        entity_type="anomaly", entity_id=alert_id, target_user_id=alert.get("user_id") or "",
        changes={"status": {"before": "open", "after": "acknowledged"}, "type": alert.get("type")},
    )
    return {"ok": True, "alert": anomalies.public_alert(saved or alert)}


# ---------- Admin audit log (append-only, admin only) ----------
@api_router.get("/admin/audit-log")
async def admin_audit_log(
    user: dict = Depends(require_admin),
    category: Optional[str] = None,
    actor: Optional[str] = None,
    q: Optional[str] = None,
    from_date: Optional[str] = Query(None, alias="from"),
    to_date: Optional[str] = Query(None, alias="to"),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=5, le=100),
):
    filt: dict = {}
    if category:
        filt["category"] = category
    if actor:
        rx = {"$regex": re.escape(actor), "$options": "i"}
        filt["$or"] = [{"actor_name": rx}, {"actor_id": actor}]
    if q:
        rx = {"$regex": re.escape(q), "$options": "i"}
        filt.setdefault("$and", []).append({"$or": [
            {"actor_name": rx}, {"target_user_name": rx}, {"summary": rx}, {"action": rx}, {"entity_id": rx},
        ]})
    if from_date or to_date:
        rng = {}
        tz = ZoneInfo(user.get("timezone") or DEFAULT_TZ)
        if from_date:
            rng["$gte"] = datetime.combine(ddate.fromisoformat(from_date), dtime(0, 0), tz).astimezone(timezone.utc).isoformat()
        if to_date:
            rng["$lt"] = datetime.combine(ddate.fromisoformat(to_date) + timedelta(days=1), dtime(0, 0), tz).astimezone(timezone.utc).isoformat()
        filt["timestamp"] = rng
    total = await db.audit_log.count_documents(filt)
    docs = await db.audit_log.find(filt, {"_id": 0}).sort("timestamp", -1).skip((page - 1) * page_size).limit(page_size).to_list(page_size)
    actors = sorted({
        row.get("actor_name") for row in await db.audit_log.find({}, {"_id": 0, "actor_name": 1}).to_list(2000)
        if row.get("actor_name")
    })
    return {
        "entries": [audit_log.public_entry(d) for d in docs],
        "total": total,
        "page": page,
        "page_size": page_size,
        "categories": [{"id": key, "label": label} for key, label in audit_log.CATEGORY_LABELS.items()],
        "actors": actors,
    }


# ---------- Branch punch report ----------
async def build_punch_log(from_date: str, to_date: str, user_ids=None) -> List[dict]:
    uf = user_filter(user_ids)
    records = await db.attendance.find(
        {"date": {"$gte": from_date, "$lte": to_date}, **uf}, {"_id": 0}
    ).sort("check_in", 1).to_list(20000)
    users = await db.users.find(
        {"user_id": {"$in": list({r["user_id"] for r in records})}},
        {"_id": 0, "user_id": 1, "name": 1, "email": 1, "site": 1, "department": 1, "timezone": 1, "field_staff": 1},
    ).to_list(5000)
    umap = {u["user_id"]: u for u in users}
    fmt = lambda iso, tz: to_local(iso, tz).strftime("%H:%M") if iso else None  # noqa: E731
    out = []
    for r in records:
        u = umap.get(r["user_id"], {})
        tz = u.get("timezone") or DEFAULT_TZ
        out.append({
            "record_id": r["record_id"], "user_id": r["user_id"],
            "name": u.get("name", ""), "email": u.get("email", ""),
            "home_branch": u.get("site"), "department": u.get("department"),
            "field_staff": bool(u.get("field_staff")), "date": r["date"],
            "check_in": fmt(r.get("check_in"), tz), "check_in_branch": r.get("check_in_branch"),
            "check_out": fmt(r.get("check_out"), tz), "check_out_branch": r.get("check_out_branch"),
            "net_work_minutes": r.get("net_work_minutes"), "late_by_minutes": r.get("late_by_minutes"),
        })
    return out

@api_router.get("/admin/reports/branches")
async def admin_branch_report(
    from_date: str = Query(..., alias="from"),
    to_date: str = Query(..., alias="to"),
    user: dict = Depends(require_manager),
):
    log = await build_punch_log(from_date, to_date, await scoped_user_ids(user))
    alerts = await db.geofence_alerts.count_documents(
        {"date": {"$gte": from_date, "$lte": to_date}, **user_filter(await scoped_user_ids(user))}
    )
    return {"from": from_date, "to": to_date, "punches": log, "zone_alerts": alerts}

async def manager_from_request(request: Request) -> dict:
    u = await user_from_request(request)
    if u.get("role") not in ("admin", "sub_admin"):
        raise HTTPException(status_code=403, detail="Admin only")
    return u

async def user_from_request(request: Request) -> dict:
    return await get_session_user(request)

def csv_response(header: List[str], rows: List[list], filename: str) -> StreamingResponse:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(csv_safe_row(header))
    writer.writerows(csv_safe_row(row) for row in rows)
    return StreamingResponse(
        iter([buf.getvalue()]), media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

@api_router.get("/admin/reports/punches.csv")
async def admin_punches_csv(
    request: Request,
    from_date: str = Query(..., alias="from"),
    to_date: str = Query(..., alias="to"),
):
    u = await manager_from_request(request)
    log = await build_punch_log(from_date, to_date, await scoped_user_ids(u))
    rows = [[
        p["date"], p["name"], p["email"], p["home_branch"] or "", p["department"] or "",
        "Yes" if p["field_staff"] else "No",
        p["check_in"] or "", p["check_in_branch"] or "Outside / no zone",
        p["check_out"] or "", (p["check_out_branch"] or "Outside / no zone") if p["check_out"] else "",
        p["net_work_minutes"] if p["net_work_minutes"] is not None else "", p["late_by_minutes"] or 0,
    ] for p in log]
    return csv_response([
        "Date", "Employee", "Email", "Home Branch", "Department", "Field Staff",
        "Punch In", "Punch In Branch", "Punch Out", "Punch Out Branch", "Net Work (min)", "Late (min)",
    ], rows, f"branch_punches_{from_date}_to_{to_date}.csv")

# ---------- Employee profile ----------
PROFILE_DATE_FIELDS = ("dob", "wedding_anniversary", "date_of_joining")
PROFILE_LABELS = {"dob": "Date of birth", "wedding_anniversary": "Wedding anniversary", "date_of_joining": "Joining date"}
IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")

def clean_profile(payload: ProfileUpdate, today_iso: str) -> dict:
    out = {}
    data = payload.model_dump(exclude_unset=True)
    for k in PROFILE_DATE_FIELDS:
        if k in data:
            v = (data[k] or "").strip()
            if v:
                try:
                    d = ddate.fromisoformat(v)
                except ValueError:
                    raise HTTPException(status_code=400, detail=f"Invalid {PROFILE_LABELS[k].lower()}") from None
                if d > ddate.fromisoformat(today_iso):
                    raise HTTPException(status_code=400, detail=f"{PROFILE_LABELS[k]} can't be in the future")
            out[k] = v or None
    if "uan" in data:
        v = re.sub(r"\s", "", data["uan"] or "")
        if v and not re.fullmatch(r"\d{12}", v):
            raise HTTPException(status_code=400, detail="UAN must be 12 digits")
        out["uan"] = v or None
    if "esi" in data:
        v = re.sub(r"\s", "", data["esi"] or "")
        if v and not re.fullmatch(r"\d{10}|\d{17}", v):
            raise HTTPException(status_code=400, detail="ESI number must be 10 or 17 digits")
        out["esi"] = v or None
    if data.get("esi_not_applicable") is not None:
        out["esi_not_applicable"] = bool(data["esi_not_applicable"])
        if out["esi_not_applicable"] and not out.get("esi"):
            out["esi"] = None
    if out.get("esi"):
        out["esi_not_applicable"] = False
    if data.get("epf_not_applicable") is not None:
        out["epf_not_applicable"] = bool(data["epf_not_applicable"])
        if out["epf_not_applicable"] and not out.get("uan"):
            out["uan"] = None
    if out.get("uan"):
        out["epf_not_applicable"] = False
    return out

def payroll_profile_for_new_employee(payload: EmployeeCreate, today_iso: str) -> dict:
    """PF (UAN), ESI and bank account are part of adding an employee."""
    statutory = clean_profile(ProfileUpdate(
        uan=payload.uan, esi=payload.esi,
        epf_not_applicable=payload.epf_not_applicable,
        esi_not_applicable=payload.esi_not_applicable,
    ), today_iso)
    if payload.epf_not_applicable:
        statutory["uan"] = None
        statutory["epf_not_applicable"] = True
    elif not statutory.get("uan"):
        raise HTTPException(status_code=400, detail="Enter the PF UAN, or mark PF as not applicable")
    if payload.esi_not_applicable:
        statutory["esi"] = None
        statutory["esi_not_applicable"] = True
    elif not statutory.get("esi"):
        raise HTTPException(status_code=400, detail="Enter the ESI number, or mark ESI as not applicable")
    holder = (payload.account_holder or payload.name or "").strip()
    if not (payload.bank_name or "").strip():
        raise HTTPException(status_code=400, detail="Bank name is required")
    bank = clean_bank(BankDetailsIn(
        account_holder=holder,
        account_number=payload.account_number or "",
        ifsc=payload.ifsc or "",
        bank_name=payload.bank_name,
    ))
    return {**statutory, "bank": bank}


def clean_bank(payload: BankDetailsIn) -> dict:
    number = re.sub(r"\s", "", payload.account_number)
    ifsc = payload.ifsc.strip().upper()
    holder = payload.account_holder.strip()
    if not holder:
        raise HTTPException(status_code=400, detail="Account holder name required")
    if not re.fullmatch(r"\d{9,18}", number):
        raise HTTPException(status_code=400, detail="Account number must be 9 to 18 digits")
    if not IFSC_RE.fullmatch(ifsc):
        raise HTTPException(status_code=400, detail="IFSC must look like SBIN0001234")
    return {"account_holder": holder, "account_number": number, "ifsc": ifsc, "bank_name": (payload.bank_name or "").strip() or None}

async def load_profile(user_id: str) -> dict:
    prof = await db.employee_profiles.find_one({"user_id": user_id}, {"_id": 0}) or {"user_id": user_id}
    u = await db.users.find_one(
        {"user_id": user_id},
        {"_id": 0, "avatar_path": 1, "name": 1, "email": 1, "phone": 1, "site": 1, "department": 1,
         "directory_show_phone": 1, "directory_show_email": 1,
         "face_enrolled": 1, "face_descriptor": 1, "face_photo_path": 1},
    )
    pending = await db.bank_change_requests.find_one({"user_id": user_id, "status": "pending"}, {"_id": 0})
    last = await db.bank_change_requests.find_one(
        {"user_id": user_id, "status": {"$ne": "pending"}}, {"_id": 0}, sort=[("decided_at", -1)]
    )
    merged = {**prof, **(u or {}), "pending_bank": pending, "last_bank_decision": last}
    # Missing opt-in flags stay off. Staff cannot change the phone or email values here.
    merged["directory_show_phone"] = merged.get("directory_show_phone") is True
    merged["directory_show_email"] = merged.get("directory_show_email") is True
    return publish_user(merged)


def mask_bank_account_number(number: Optional[str]) -> str:
    return employee_hub.mask_bank_account(number)


def mask_profile_bank_for_sub_admin(profile: dict) -> dict:
    """Sub-admins see only the last four digits of bank account numbers."""
    masked = dict(profile)
    bank = masked.get("bank")
    if isinstance(bank, dict) and bank.get("account_number"):
        masked["bank"] = {**bank, "account_number": mask_bank_account_number(bank.get("account_number"))}
    pending = masked.get("pending_bank")
    if isinstance(pending, dict) and pending.get("account_number"):
        masked["pending_bank"] = {**pending, "account_number": mask_bank_account_number(pending.get("account_number"))}
    last = masked.get("last_bank_decision")
    if isinstance(last, dict) and last.get("account_number"):
        masked["last_bank_decision"] = {**last, "account_number": mask_bank_account_number(last.get("account_number"))}
    return masked

async def ensure_can_view_sensitive(actor: dict, target_id: str):
    if actor.get("role") == "admin":
        return
    if actor.get("role") == "sub_admin":
        await ensure_in_scope(actor, target_id)
        return
    raise HTTPException(status_code=403, detail="Not allowed")

async def save_profile_fields(user_id: str, updates: dict):
    if not updates:
        raise HTTPException(status_code=400, detail="No changes")
    await db.employee_profiles.update_one(
        {"user_id": user_id}, {"$set": {**updates, "updated_at": now_utc().isoformat()}, "$setOnInsert": {"user_id": user_id}}, upsert=True
    )

@api_router.get("/profile/me")
async def my_profile(user: dict = Depends(get_current_user)):
    return await load_profile(user["user_id"])

@api_router.put("/profile/me")
async def update_my_profile(payload: ProfileUpdate, user: dict = Depends(get_current_user)):
    updates = clean_profile(payload, user_local_today(user))
    await save_profile_fields(user["user_id"], updates)
    await log_activity(user, "profile_updated", user.get("name", ""), ", ".join(updates))
    return await load_profile(user["user_id"])

@api_router.patch("/profile/me/directory")
async def update_directory_opt_in(payload: DirectoryOptIn, user: dict = Depends(get_current_user)):
    """Show or hide phone and email on the staff directory. The values themselves stay admin-managed."""
    data = payload.model_dump(exclude_unset=True)
    if not data:
        raise HTTPException(status_code=400, detail="No changes")
    updates = {key: bool(value) for key, value in data.items()}
    await db.users.update_one({"user_id": user["user_id"]}, {"$set": updates})
    shown = ", ".join(f"{key.removeprefix('directory_show_')} {'on' if on else 'off'}" for key, on in updates.items())
    await log_activity(user, "directory_opt_in", user.get("name", ""), shown)
    return await load_profile(user["user_id"])

class FaceEnrollIn(BaseModel):
    image_b64: str

@api_router.post("/profile/me/face-enroll")
async def enroll_my_face(payload: FaceEnrollIn, user: dict = Depends(get_current_user)):
    """Save one enrolment photo and its 512-d embedding.

    Check-in is refused while recognition is on and this embedding is missing.
    Checkout and ending a break stay available so an open shift can still close.
    """
    verifier = face_engine.current_verifier()
    if not face_engine.enabled() or verifier is None:
        raise HTTPException(status_code=503, detail="Face recognition is not available right now.")
    require_selfie(payload.image_b64, "Take a clear selfie to enroll your face.")
    try:
        raw = face_engine.image_bytes(payload.image_b64)
        view = await asyncio.to_thread(verifier.inspect, raw)
    except Exception:
        logger.warning("Face enrolment failed for %s", user.get("user_id"), exc_info=True)
        raise HTTPException(status_code=400, detail="That photo could not be read. Take another selfie and try again.") from None
    problem = punch_photos.enrollment_problem(view)
    if problem:
        raise HTTPException(status_code=400, detail=problem)
    embedding = punch_photos._as_embedding(view.get("embedding"))
    previous = await db.users.find_one({"user_id": user["user_id"]}, {"_id": 0, "face_photo_path": 1})
    path = await asyncio.to_thread(upload_face_image, user["user_id"], payload.image_b64, "enrollment")
    await db.users.update_one(
        {"user_id": user["user_id"]},
        {"$set": {"face_enrolled": True, "face_descriptor": embedding, "face_photo_path": path}},
    )
    old = (previous or {}).get("face_photo_path")
    if old and old != path:
        await asyncio.to_thread(scrub_object, old)
    await log_activity(user, "face_enroll", user.get("name") or user["user_id"])
    return {"ok": True, "face_enrolled": True, "face_photo_path": path}

@api_router.post("/profile/me/avatar")
async def upload_avatar(payload: AvatarUpload, user: dict = Depends(get_current_user)):
    raw = payload.image_b64.split(",", 1)[1] if payload.image_b64.startswith("data:") else payload.image_b64
    try:
        data = base64.b64decode(raw, validate=True)
    except (ValueError, binascii.Error):
        raise HTTPException(status_code=400, detail="Invalid image") from None
    if len(data) > 3 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Photo too large (max 3 MB)")
    if data[:3] == b"\xff\xd8\xff":
        ext, ctype = "jpg", "image/jpeg"
    elif data[:8] == b"\x89PNG\r\n\x1a\n":
        ext, ctype = "png", "image/png"
    else:
        raise HTTPException(status_code=400, detail="Use a JPG or PNG photo")
    path = f"{APP_NAME}/avatars/{user['user_id']}/{uuid.uuid4().hex}.{ext}"
    result = await asyncio.to_thread(put_object, path, data, ctype)
    await db.users.update_one({"user_id": user["user_id"]}, {"$set": {"avatar_path": result["path"]}})
    return {"ok": True, "avatar_path": result["path"]}

@api_router.delete("/profile/me/avatar")
async def delete_avatar(user: dict = Depends(get_current_user)):
    await db.users.update_one({"user_id": user["user_id"]}, {"$set": {"avatar_path": None}})
    return {"ok": True}

@api_router.post("/profile/me/bank")
async def request_bank_change(payload: BankDetailsIn, user: dict = Depends(get_current_user)):
    bank = clean_bank(payload)
    now_iso = now_utc().isoformat()
    await db.bank_change_requests.update_many(
        {"user_id": user["user_id"], "status": "pending"}, {"$set": {"status": "superseded", "decided_at": now_iso}}
    )
    req = {
        "request_id": f"bank_{uuid.uuid4().hex[:12]}", "user_id": user["user_id"], "user_name": user.get("name"),
        **bank, "status": "pending", "created_at": now_iso, "decided_at": None, "decided_by": None, "note": None,
    }
    await db.bank_change_requests.insert_one(dict(req))
    await log_activity(user, "bank_change_requested", user.get("name", ""), f"{bank['ifsc']} ••{bank['account_number'][-4:]}")
    admins = [a["user_id"] for a in await db.users.find({"role": "admin"}, {"_id": 0, "user_id": 1}).to_list(50)]
    subs = await db.push_subscriptions.find({"user_id": {"$in": admins}}, {"_id": 0}).to_list(200)
    if subs:
        _track(asyncio.create_task(push_to_subscriptions(subs, {
            "title": "Bank details change request", "body": f"{user.get('name')} submitted new bank details for approval",
            "tag": req["request_id"], "url": PUSH_URL["bank_filed"],
        })))
    return {"ok": True, "request": req}

@api_router.delete("/profile/me/bank")
async def cancel_bank_change(user: dict = Depends(get_current_user)):
    res = await db.bank_change_requests.update_many(
        {"user_id": user["user_id"], "status": "pending"}, {"$set": {"status": "cancelled", "decided_at": now_utc().isoformat()}}
    )
    if not res.modified_count:
        raise HTTPException(status_code=404, detail="No pending change")
    return {"ok": True}

@api_router.get("/admin/employees/{user_id}/profile")
async def admin_employee_profile(user_id: str, user: dict = Depends(require_manager)):
    await ensure_can_view_sensitive(user, user_id)
    if not await db.users.find_one({"user_id": user_id}, {"_id": 1}):
        raise HTTPException(status_code=404, detail="Employee not found")
    profile = await load_profile(user_id)
    if user.get("role") != "admin":
        return mask_profile_bank_for_sub_admin(profile)
    return profile

@api_router.put("/admin/employees/{user_id}/profile")
async def admin_update_employee_profile(user_id: str, payload: ProfileUpdate, user: dict = Depends(require_manager)):
    await ensure_manages_other(user, user_id)
    emp = await db.users.find_one({"user_id": user_id}, {"_id": 0, "name": 1})
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    updates = clean_profile(payload, user_local_today(user))
    await save_profile_fields(user_id, updates)
    await log_activity(user, "profile_updated", emp.get("name", user_id), ", ".join(updates),
                       entity_type="user", entity_id=user_id, target_user_id=user_id,
                       changes={k: {"after": v} for k, v in updates.items()})
    profile = await load_profile(user_id)
    if user.get("role") != "admin":
        return mask_profile_bank_for_sub_admin(profile)
    return profile

@api_router.get("/admin/bank-requests")
async def admin_bank_requests(user: dict = Depends(require_admin)):
    items = await db.bank_change_requests.find({"status": "pending"}, {"_id": 0}).sort("created_at", 1).to_list(500)
    current = {
        p["user_id"]: p.get("bank") for p in await db.employee_profiles.find(
            {"user_id": {"$in": [i["user_id"] for i in items]}}, {"_id": 0, "user_id": 1, "bank": 1}
        ).to_list(500)
    }
    for i in items:
        i["current_bank"] = current.get(i["user_id"])
    return {"requests": items}

@api_router.post("/admin/bank-requests/{request_id}/decide")
async def admin_decide_bank(request_id: str, payload: BankDecision, user: dict = Depends(require_admin)):
    if payload.status not in ("approved", "rejected"):
        raise HTTPException(status_code=400, detail="Status must be approved or rejected")
    req = await db.bank_change_requests.find_one({"request_id": request_id}, {"_id": 0})
    if not req:
        raise HTTPException(status_code=404, detail="Request not found")
    if req["status"] != "pending":
        raise HTTPException(status_code=400, detail="Already decided")
    now_iso = now_utc().isoformat()
    note = (payload.note or "").strip() or None
    await db.bank_change_requests.update_one({"request_id": request_id}, {"$set": {
        "status": payload.status, "decided_at": now_iso, "decided_by": user.get("name"), "note": note,
    }})
    if payload.status == "approved":
        bank = {k: req[k] for k in ("account_holder", "account_number", "ifsc", "bank_name")}
        await save_profile_fields(req["user_id"], {"bank": {**bank, "approved_at": now_iso, "approved_by": user.get("name")}})
    await log_activity(user, f"bank_{payload.status}", req.get("user_name", ""), f"{req['ifsc']} ••{req['account_number'][-4:]}")
    body = f"Account ••{req['account_number'][-4:]} · {req['ifsc']}" + (f"\nNote: {note}" if note else "")
    spawn_user_push(req["user_id"], {"title": f"Bank details {payload.status}", "body": body, "tag": request_id, "url": PUSH_URL["bank_decision"]})
    return {"ok": True}

# ---------- Employee document vault ----------
# Files live at gtg-attendance/documents/{user_id}/… so /api/files/… already
# requires a session and, for anyone who is not the owner, an admin or an
# in-scope sub-admin. Avatars stay world-readable to signed-in staff.
# Required paperwork is an admin-defined list. The first time that list is
# empty, the three documents staff already upload are inserted and left alone
# after that — existing files are never rewritten or deleted by this migration.
DEFAULT_DOCUMENT_REQUIREMENTS = (
    {"key": "aadhaar", "name": "Aadhaar"},
    {"key": "pan", "name": "PAN"},
    {"key": "offer_letter", "name": "Offer letter"},
)
DOCUMENT_ROLES = ("employee", "sub_admin", "admin")
MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
_DOCUMENT_FIELDS = (
    "document_id", "user_id", "doc_type", "label", "note", "filename",
    "content_type", "size_bytes", "path", "uploaded_by", "uploaded_by_name", "created_at",
)
_REQUIREMENT_FIELDS = ("requirement_id", "key", "name", "roles", "branches", "sort")

def decode_document_b64(file_b64: str) -> bytes:
    raw = (file_b64 or "").strip()
    if raw.startswith("data:"):
        raw = raw.split(",", 1)[-1]
    raw = "".join(raw.split())
    try:
        data = base64.b64decode(raw, validate=True)
    except (ValueError, binascii.Error):
        raise HTTPException(status_code=400, detail="Could not read that file") from None
    if not data:
        raise HTTPException(status_code=400, detail="Choose a file")
    if len(data) > MAX_DOCUMENT_BYTES:
        raise HTTPException(status_code=400, detail="File is too large (max 10 MB)")
    return data

def document_mime(file_b64: str, content_type: Optional[str]) -> str:
    """MIME declared by a data URL, or by the content_type field when there is no header."""
    raw = (file_b64 or "").strip()
    if raw.lower().startswith("data:"):
        header = raw[5:].split(",", 1)[0]
        mime = header.split(";")[0].strip().lower()
        if mime:
            return mime
    return (content_type or "").split(";")[0].strip().lower()

def sniff_document(data: bytes, mime: Optional[str] = None):
    """PDF only. The declared MIME and the %PDF magic bytes both have to match."""
    if not data:
        raise HTTPException(status_code=400, detail="Choose a file")
    if len(data) > MAX_DOCUMENT_BYTES:
        raise HTTPException(status_code=400, detail="File is too large (max 10 MB)")
    declared = (mime or "").split(";")[0].strip().lower()
    if declared != "application/pdf" or not data.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="Upload a PDF file")
    return "pdf", "application/pdf"

def clean_filename(name: Optional[str], ext: str) -> str:
    base = (name or "").replace("\\", "/").split("/")[-1].strip()
    base = re.sub(r"[^\w.\- ()]", "", base, flags=re.UNICODE)[:80].strip(" .")
    if not base:
        return f"document.{ext}"
    return base

def public_document(doc: dict) -> dict:
    return {key: doc.get(key) for key in _DOCUMENT_FIELDS}

def public_requirement(doc: dict) -> dict:
    return {key: doc.get(key) if key not in ("roles", "branches") else list(doc.get(key) or []) for key in _REQUIREMENT_FIELDS}

def requirement_applies(req: dict, person: dict) -> bool:
    """Empty roles or branches means everyone. A set list limits who must upload it."""
    roles = [role for role in (req.get("roles") or []) if role]
    branches = [name for name in (req.get("branches") or []) if name]
    if roles and person.get("role") not in roles:
        return False
    if branches and (person.get("site") or "") not in branches:
        return False
    return True

def _clean_requirement_scope(roles: Optional[List[str]], branches: Optional[List[str]]) -> tuple:
    chosen_roles, seen_roles = [], set()
    for role in roles or []:
        role = (role or "").strip()
        if not role:
            continue
        if role not in DOCUMENT_ROLES:
            raise HTTPException(status_code=400, detail="Role must be employee, sub_admin or admin")
        if role not in seen_roles:
            seen_roles.add(role)
            chosen_roles.append(role)
    chosen_branches, seen_branches = [], set()
    for name in branches or []:
        name = (name or "").strip()
        if not name or name in seen_branches:
            continue
        if len(name) > 80:
            raise HTTPException(status_code=400, detail="Branch name is too long")
        seen_branches.add(name)
        chosen_branches.append(name)
    return chosen_roles, chosen_branches

def _requirement_key(name: str, taken: set) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_")[:32] or "document"
    key, n = base, 2
    while key in taken:
        suffix = f"_{n}"
        key = f"{base[:32 - len(suffix)]}{suffix}"
        n += 1
    return key

async def ensure_document_requirements():
    """Seed Aadhaar, PAN and offer letter once. A later delete stays deleted."""
    if await db.migrations.find_one({"key": "document_requirements_v1"}):
        return
    now = now_utc().isoformat()
    if await db.document_requirements.count_documents({}) == 0:
        try:
            await db.document_requirements.insert_many([
                {
                    "requirement_id": f"req_{item['key']}",
                    "key": item["key"],
                    "name": item["name"],
                    "roles": [],
                    "branches": [],
                    "sort": index,
                    "created_at": now,
                    "updated_at": now,
                }
                for index, item in enumerate(DEFAULT_DOCUMENT_REQUIREMENTS)
            ])
        except DuplicateKeyError:
            pass
    await db.migrations.update_one(
        {"key": "document_requirements_v1"},
        {"$set": {"key": "document_requirements_v1", "at": now}},
        upsert=True,
    )

async def load_document_requirements() -> List[dict]:
    await ensure_document_requirements()
    rows = await db.document_requirements.find({}, {"_id": 0}).sort("sort", 1).to_list(200)
    return rows

async def requirements_for(person: dict) -> List[dict]:
    return [public_requirement(row) for row in await load_document_requirements() if requirement_applies(row, person)]

async def store_employee_document(actor: dict, owner_id: str, payload: DocumentIn) -> dict:
    owner = await db.users.find_one(
        {"user_id": owner_id}, {"_id": 0, "user_id": 1, "name": 1, "role": 1, "site": 1},
    )
    if not owner:
        raise HTTPException(status_code=404, detail="Employee not found")
    key = (payload.doc_type or "").strip()
    match = next((row for row in await load_document_requirements() if row.get("key") == key), None)
    if not match or not requirement_applies(match, owner):
        raise HTTPException(status_code=400, detail="Choose one of the documents listed for this employee")
    mime = document_mime(payload.file_b64, payload.content_type)
    data = decode_document_b64(payload.file_b64)
    ext, ctype = sniff_document(data, mime)
    doc_id = f"doc_{uuid.uuid4().hex[:12]}"
    path = f"{APP_NAME}/documents/{owner_id}/{doc_id}.{ext}"
    await asyncio.to_thread(put_object, path, data, ctype)
    doc = {
        "document_id": doc_id,
        "user_id": owner_id,
        "doc_type": key,
        "label": None,
        "note": None,
        "filename": clean_filename(payload.filename, ext),
        "content_type": ctype,
        "size_bytes": len(data),
        "path": path,
        "uploaded_by": actor["user_id"],
        "uploaded_by_name": actor.get("name"),
        "created_at": now_utc().isoformat(),
    }
    await db.employee_documents.insert_one(dict(doc))
    await log_activity(actor, "document_uploaded", owner.get("name") or owner_id, match.get("name") or key)
    return public_document(doc)

async def list_employee_documents(owner_id: str) -> List[dict]:
    rows = await db.employee_documents.find({"user_id": owner_id}, {"_id": 0}).sort("created_at", -1).to_list(200)
    return [public_document(row) for row in rows]

async def ensure_document_access(actor: dict, owner_id: str):
    """Admin: anyone. Sub-admin: people already in their team scope. Everyone else: themselves only."""
    if actor.get("user_id") == owner_id:
        return
    if actor.get("role") == "admin":
        return
    if actor.get("role") == "sub_admin":
        await ensure_in_scope(actor, owner_id)
        return
    raise HTTPException(status_code=403, detail="Not allowed")

@api_router.get("/profile/me/documents")
async def my_documents(user: dict = Depends(get_current_user)):
    return {
        "documents": await list_employee_documents(user["user_id"]),
        "requirements": await requirements_for(user),
    }

@api_router.post("/profile/me/documents")
async def upload_my_document(payload: DocumentIn, user: dict = Depends(get_current_user)):
    return {"ok": True, "document": await store_employee_document(user, user["user_id"], payload)}

@api_router.get("/admin/employees/{user_id}/documents")
async def admin_employee_documents(user_id: str, user: dict = Depends(require_manager)):
    await ensure_document_access(user, user_id)
    owner = await db.users.find_one({"user_id": user_id}, {"_id": 0, "user_id": 1, "role": 1, "site": 1})
    if not owner:
        raise HTTPException(status_code=404, detail="Employee not found")
    return {"documents": await list_employee_documents(user_id), "requirements": await requirements_for(owner)}

@api_router.post("/admin/employees/{user_id}/documents")
async def admin_upload_employee_document(user_id: str, payload: DocumentIn, user: dict = Depends(require_manager)):
    await ensure_document_access(user, user_id)
    return {"ok": True, "document": await store_employee_document(user, user_id, payload)}

@api_router.delete("/admin/employees/{user_id}/documents/{document_id}")
async def admin_delete_employee_document(user_id: str, document_id: str, user: dict = Depends(require_manager)):
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Only an admin can delete a document")
    doc = await db.employee_documents.find_one({"document_id": document_id, "user_id": user_id}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    await db.employee_documents.delete_one({"document_id": document_id})
    if doc.get("path"):
        scrub_object(doc["path"])
    await log_activity(user, "document_deleted", user_id, doc.get("doc_type") or "")
    return {"ok": True}

async def paperwork_report(actor: dict, branch: Optional[str] = None, with_files: bool = True) -> dict:
    """Who is missing a document from the admin list that applies to their role and branch."""
    requirements = await load_document_requirements()
    ids = await scoped_user_ids(actor)
    people = await db.users.find(
        {**user_filter(ids), "pending_invite": {"$ne": True}, "role": {"$in": ["employee", "sub_admin"]}},
        {"_id": 0, "user_id": 1, "name": 1, "email": 1, "site": 1, "role": 1, "employee_code": 1},
    ).to_list(5000)
    branches = sorted({(p.get("site") or "Unassigned") for p in people}, key=lambda name: (name == "Unassigned", name.lower()))
    if branch == "Unassigned":
        chosen = [p for p in people if not p.get("site")]
    elif branch:
        chosen = [p for p in people if p.get("site") == branch]
    else:
        chosen = people
    uids = [p["user_id"] for p in chosen]
    found = []
    if uids:
        projection = {"_id": 0} if with_files else {"_id": 0, "user_id": 1, "doc_type": 1, "created_at": 1}
        found = await db.employee_documents.find({"user_id": {"$in": uids}}, projection).sort("created_at", -1).to_list(20000)
    by_user: dict = {}
    for row in found:
        by_user.setdefault(row["user_id"], []).append(row)
    applicable_keys = []
    for req in requirements:
        key = req.get("key")
        if key and key not in applicable_keys:
            applicable_keys.append(key)
    employees = []
    by_type = {key: 0 for key in applicable_keys}
    complete = 0
    for person in chosen:
        needed = [req["key"] for req in requirements if req.get("key") and requirement_applies(req, person)]
        have = {row.get("doc_type") for row in by_user.get(person["user_id"], [])}
        missing = [key for key in needed if key not in have]
        if not missing:
            complete += 1
            continue
        for key in missing:
            by_type[key] = by_type.get(key, 0) + 1
        row = {
            "user_id": person["user_id"],
            "name": person.get("name"),
            "email": person.get("email"),
            "site": person.get("site") or "Unassigned",
            "role": person.get("role"),
            "employee_code": person.get("employee_code"),
            "missing": missing,
        }
        if with_files:
            row["documents"] = [public_document(item) for item in by_user.get(person["user_id"], [])]
        employees.append(row)
    employees.sort(key=lambda row: (row["site"] == "Unassigned", row["site"].lower(), (row.get("name") or "").lower()))
    return {
        "requirements": [public_requirement(req) for req in requirements],
        "key_types": [req["key"] for req in requirements if req.get("key")],
        "branches": branches,
        "summary": {"staff": len(chosen), "complete": complete, "missing_any": len(employees), "by_type": by_type},
        "employees": employees,
    }

@api_router.get("/admin/documents/missing")
async def admin_missing_documents(branch: Optional[str] = None, user: dict = Depends(require_manager)):
    return await paperwork_report(user, branch, with_files=True)

@api_router.get("/admin/document-requirements")
async def admin_document_requirements(user: dict = Depends(require_admin)):
    return {"requirements": [public_requirement(row) for row in await load_document_requirements()]}

@api_router.post("/admin/document-requirements")
async def create_document_requirement(payload: DocumentRequirementIn, user: dict = Depends(require_admin)):
    name = payload.name.strip()
    if len(name) < 2:
        raise HTTPException(status_code=400, detail="Give the document a name")
    roles, branches = _clean_requirement_scope(payload.roles, payload.branches)
    existing = await load_document_requirements()
    doc = {
        "requirement_id": f"req_{uuid.uuid4().hex[:10]}",
        "key": _requirement_key(name, {row.get("key") for row in existing}),
        "name": name,
        "roles": roles,
        "branches": branches,
        "sort": len(existing),
        "created_at": now_utc().isoformat(),
        "updated_at": now_utc().isoformat(),
    }
    await db.document_requirements.insert_one(dict(doc))
    await log_activity(user, "document_requirement_created", name, ", ".join(branches) or "all branches",
                       entity_type="document_requirement", entity_id=doc["requirement_id"],
                       changes={"name": name, "roles": roles, "branches": branches})
    return {"ok": True, "requirement": public_requirement(doc)}

@api_router.patch("/admin/document-requirements/{requirement_id}")
async def update_document_requirement(requirement_id: str, payload: DocumentRequirementPatch, user: dict = Depends(require_admin)):
    current = await db.document_requirements.find_one({"requirement_id": requirement_id}, {"_id": 0})
    if not current:
        raise HTTPException(status_code=404, detail="Document not found")
    updates = {"updated_at": now_utc().isoformat()}
    if payload.name is not None:
        name = payload.name.strip()
        if len(name) < 2:
            raise HTTPException(status_code=400, detail="Give the document a name")
        updates["name"] = name
    if payload.roles is not None or payload.branches is not None:
        roles, branches = _clean_requirement_scope(
            current.get("roles") if payload.roles is None else payload.roles,
            current.get("branches") if payload.branches is None else payload.branches,
        )
        updates["roles"] = roles
        updates["branches"] = branches
    await db.document_requirements.update_one({"requirement_id": requirement_id}, {"$set": updates})
    saved = {**current, **updates}
    await log_activity(user, "document_requirement_updated", saved.get("name") or requirement_id, "",
                       entity_type="document_requirement", entity_id=requirement_id,
                       changes={"before": {k: current.get(k) for k in ("name", "roles", "branches")},
                                "after": {k: saved.get(k) for k in ("name", "roles", "branches")}})
    return {"ok": True, "requirement": public_requirement(saved)}

@api_router.delete("/admin/document-requirements/{requirement_id}")
async def delete_document_requirement(requirement_id: str, user: dict = Depends(require_admin)):
    current = await db.document_requirements.find_one({"requirement_id": requirement_id}, {"_id": 0, "name": 1, "key": 1})
    if not current:
        raise HTTPException(status_code=404, detail="Document not found")
    await db.document_requirements.delete_one({"requirement_id": requirement_id})
    await log_activity(user, "document_requirement_deleted", current.get("name") or requirement_id, current.get("key") or "",
                       entity_type="document_requirement", entity_id=requirement_id,
                       changes={"name": current.get("name"), "key": current.get("key")})
    return {"ok": True}

def _this_year_occurrence(d: ddate, year: int) -> ddate:
    return occurrence_in_year(d, year)

CELEBRATION_KINDS = {"dob": "birthday", "wedding_anniversary": "wedding_anniversary", "date_of_joining": "work_anniversary"}
KIND_LABEL = {"birthday": "birthday", "wedding_anniversary": "wedding anniversary", "work_anniversary": "work anniversary"}

async def compute_celebrations(today_d: ddate, days: int, back: int = 0) -> List[dict]:
    profiles = await db.employee_profiles.find(
        {"$or": [{f: {"$ne": None}} for f in PROFILE_DATE_FIELDS]}, {"_id": 0, "user_id": 1, **{f: 1 for f in PROFILE_DATE_FIELDS}}
    ).to_list(5000)
    users = {
        u["user_id"]: u for u in await db.users.find(
            {"user_id": {"$in": [p["user_id"] for p in profiles]}},
            {"_id": 0, "user_id": 1, "name": 1, "avatar_path": 1, "site": 1, "department": 1},
        ).to_list(5000)
    }
    start = today_d - timedelta(days=back)
    out = []
    for p in profiles:
        u = users.get(p["user_id"])
        if not u:
            continue
        for field, kind in CELEBRATION_KINDS.items():
            if not p.get(field):
                continue
            orig = ddate.fromisoformat(p[field])
            nxt = _this_year_occurrence(orig, start.year)
            if nxt < start:
                nxt = _this_year_occurrence(orig, start.year + 1)
            away = (nxt - today_d).days
            if away > days:
                continue
            years = nxt.year - orig.year
            if kind != "birthday" and years < 1:
                continue
            out.append({
                "user_id": u["user_id"], "name": u.get("name"), "avatar_path": u.get("avatar_path"),
                "site": u.get("site"), "department": u.get("department"), "kind": kind,
                "date": nxt.isoformat(), "days_away": away, "years": years if kind != "birthday" else None,
            })
    out.sort(key=lambda x: (x["days_away"], x["name"] or ""))
    return out

def local_today_date(user: Optional[dict] = None) -> ddate:
    t = user_local_today(user or {})
    return ddate.fromisoformat(t) if isinstance(t, str) else t

async def load_visibility_groups() -> List[dict]:
    return await db.branch_visibility_groups.find({}, {"_id": 0}).sort("name", 1).to_list(500)

async def _rename_branch_in_visibility_groups(old_name: str, new_name: str):
    """Keep group membership when a branch is renamed. An empty group is left as-is."""
    groups = await db.branch_visibility_groups.find(
        {"branches": old_name}, {"_id": 0, "group_id": 1, "branches": 1},
    ).to_list(500)
    for group in groups:
        renamed, seen = [], set()
        for branch in group.get("branches") or []:
            name = new_name if branch == old_name else branch
            if isinstance(name, str) and name and name not in seen:
                seen.add(name)
                renamed.append(name)
        await db.branch_visibility_groups.update_one({"group_id": group["group_id"]}, {"$set": {"branches": renamed}})

async def scoped_ids_for_directory(viewer: dict):
    """Sub-admins with no managed branches use the same people as the team scope. Everyone else: None."""
    if viewer.get("role") == "sub_admin" and not managed_branch_names(viewer):
        return await scoped_user_ids(viewer)
    return None

async def viewer_can_see_user(viewer: dict, target: Optional[dict]) -> bool:
    if not target:
        return False
    groups = await load_visibility_groups()
    scoped = await scoped_ids_for_directory(viewer)
    return can_see_person(viewer, target, groups, scoped)

async def filter_celebrations_for(viewer: dict, items: List[dict]) -> List[dict]:
    if viewer.get("role") == "admin" or not items:
        return items
    groups = await load_visibility_groups()
    scoped = await scoped_ids_for_directory(viewer)
    ids = list({item["user_id"] for item in items})
    people = {
        u["user_id"]: u for u in await db.users.find(
            {"user_id": {"$in": ids}},
            {"_id": 0, "user_id": 1, "role": 1, "site": 1, "name": 1},
        ).to_list(len(ids) or 1)
    }
    return celebrations_for_viewer(viewer, items, people, groups, scoped)

DIRECTORY_USER_FIELDS = {
    "_id": 0, "user_id": 1, "name": 1, "avatar_path": 1, "designation": 1, "department": 1,
    "site": 1, "employee_code": 1, "role": 1, "phone": 1, "email": 1,
    "directory_show_phone": 1, "directory_show_email": 1,
    "pending_invite": 1, "chat_disabled": 1, "managed_sites": 1,
}

def _directory_sort_key(person: dict):
    return ((person.get("site") or "").lower(), (person.get("name") or "").lower())

async def _celebrating_by_user(user_ids: List[str], today: ddate) -> dict:
    if not user_ids:
        return {}
    profiles = await db.employee_profiles.find(
        {"user_id": {"$in": user_ids}},
        {"_id": 0, "user_id": 1, "dob": 1, "wedding_anniversary": 1, "date_of_joining": 1},
    ).to_list(len(user_ids))
    out = {}
    for profile in profiles:
        kinds = celebration_kinds_on(profile, today)
        if kinds:
            out[profile["user_id"]] = kinds
    return out

async def visible_directory_people(viewer: dict) -> tuple:
    """People this viewer may see, plus the branch names and groups used to decide."""
    groups = await load_visibility_groups()
    scoped = await scoped_ids_for_directory(viewer)
    people = await db.users.find({}, DIRECTORY_USER_FIELDS).to_list(8000)
    visible = [person for person in people if can_see_person(viewer, person, groups, scoped)]
    visible.sort(key=_directory_sort_key)
    branch_names = visible_branch_names(viewer, groups)
    if branch_names is None:
        sites = await db.sites.find({}, {"_id": 0, "name": 1}).to_list(2000)
        branches = {site.get("name") for site in sites if site.get("name")}
    else:
        branches = set(branch_names)
    for person in visible:
        if person.get("site"):
            branches.add(person["site"])
    departments = sorted({person["department"] for person in visible if person.get("department")})
    return visible, sorted(branches), departments

@api_router.get("/directory")
async def staff_directory(
    q: str = "",
    site: Optional[str] = None,
    department: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    people, branches, departments = await visible_directory_people(user)
    site_q = (site or "").strip()
    dept_q = (department or "").strip()
    matched = [person for person in people if directory_matches(person, q, site_q, dept_q)]
    matched = matched[:DIRECTORY_LIMIT]
    today = local_today_date(user)
    badges = await _celebrating_by_user([person["user_id"] for person in matched if person.get("user_id")], today)
    message_ok = await can_message_map(user, matched)
    return {
        "people": [
            directory_card(person, badges.get(person.get("user_id")), message_ok.get(person.get("user_id"), False))
            for person in matched
        ],
        "branches": branches,
        "departments": departments,
    }

@api_router.get("/directory/{user_id}")
async def staff_directory_person(user_id: str, user: dict = Depends(get_current_user)):
    target = await db.users.find_one({"user_id": user_id}, DIRECTORY_USER_FIELDS)
    # Hidden branches and unknown people share one answer so the caller cannot tell them apart.
    if not target or not await viewer_can_see_user(user, target):
        raise HTTPException(status_code=404, detail="Not found")
    badges = await _celebrating_by_user([user_id], local_today_date(user))
    message_ok = await can_message_map(user, [target])
    return directory_card(target, badges.get(user_id), message_ok.get(user_id, False))

async def _known_branch_names() -> set:
    return {site["name"] for site in await db.sites.find({}, {"_id": 0, "name": 1}).to_list(2000) if site.get("name")}

def _clean_group_branches(names: Optional[List[str]], known: set) -> List[str]:
    cleaned, unknown, seen = [], [], set()
    for raw in names or []:
        if not isinstance(raw, str) or not raw.strip():
            continue
        name = raw.strip()
        if name in seen:
            continue
        seen.add(name)
        if name not in known:
            unknown.append(name)
        else:
            cleaned.append(name)
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown branch: {', '.join(unknown)}")
    return cleaned

def _clean_group_name(name: Optional[str]) -> str:
    text = (name or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Name required")
    if len(text) > 80:
        raise HTTPException(status_code=400, detail="Name is too long")
    return text

@api_router.get("/admin/directory/groups")
async def list_directory_groups(user: dict = Depends(require_admin)):
    return {"groups": await load_visibility_groups()}

@api_router.post("/admin/directory/groups")
async def create_directory_group(payload: VisibilityGroupIn, user: dict = Depends(require_admin)):
    name = _clean_group_name(payload.name)
    branches = _clean_group_branches(payload.branches, await _known_branch_names())
    if len(branches) < 2:
        raise HTTPException(status_code=400, detail="Pick at least two branches")
    if await db.branch_visibility_groups.find_one({"name": name}, {"_id": 1}):
        raise HTTPException(status_code=400, detail="A group with this name already exists")
    doc = {
        "group_id": f"dgrp_{uuid.uuid4().hex[:12]}",
        "name": name,
        "branches": branches,
        "created_at": now_utc().isoformat(),
        "created_by": user["user_id"],
    }
    await db.branch_visibility_groups.insert_one(dict(doc))
    doc.pop("_id", None)
    await log_activity(user, "directory_group_created", name, ", ".join(branches))
    return {"ok": True, "group": doc}

@api_router.patch("/admin/directory/groups/{group_id}")
async def update_directory_group(group_id: str, payload: VisibilityGroupPatch, user: dict = Depends(require_admin)):
    doc = await db.branch_visibility_groups.find_one({"group_id": group_id}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Group not found")
    updates = {}
    if payload.name is not None:
        name = _clean_group_name(payload.name)
        if name != doc.get("name") and await db.branch_visibility_groups.find_one({"name": name}, {"_id": 1}):
            raise HTTPException(status_code=400, detail="A group with this name already exists")
        updates["name"] = name
    if payload.branches is not None:
        updates["branches"] = _clean_group_branches(payload.branches, await _known_branch_names())
    if not updates:
        raise HTTPException(status_code=400, detail="No changes")
    updates["updated_at"] = now_utc().isoformat()
    await db.branch_visibility_groups.update_one({"group_id": group_id}, {"$set": updates})
    saved = await db.branch_visibility_groups.find_one({"group_id": group_id}, {"_id": 0})
    detail = saved.get("name") or doc.get("name") or group_id
    bits = []
    if "name" in updates and updates["name"] != doc.get("name"):
        bits.append(f"renamed from {doc.get('name')}")
    if "branches" in updates:
        bits.append(", ".join(updates["branches"]) or "no branches")
    await log_activity(user, "directory_group_updated", detail, " · ".join(bits) or "updated")
    return {"ok": True, "group": saved}

@api_router.delete("/admin/directory/groups/{group_id}")
async def delete_directory_group(group_id: str, user: dict = Depends(require_admin)):
    doc = await db.branch_visibility_groups.find_one({"group_id": group_id}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Group not found")
    await db.branch_visibility_groups.delete_one({"group_id": group_id})
    await log_activity(user, "directory_group_deleted", doc.get("name") or group_id, ", ".join(doc.get("branches") or []))
    return {"ok": True}

@api_router.get("/celebrations")
async def celebrations(days: int = Query(7, ge=0, le=31), user: dict = Depends(get_current_user)):
    today_d = local_today_date(user)
    items = await filter_celebrations_for(user, await compute_celebrations(today_d, days))
    mine_sent = await db.wishes.find(
        {"from_user_id": user["user_id"], "occasion_date": {"$in": list({c["date"] for c in items})}},
        {"_id": 0, "to_user_id": 1, "kind": 1, "occasion_date": 1, "wish_id": 1},
    ).to_list(500)
    sent = {(w["to_user_id"], w["kind"], w["occasion_date"]): w["wish_id"] for w in mine_sent}
    for c in items:
        c["is_me"] = c["user_id"] == user["user_id"]
        c["my_wish_id"] = sent.get((c["user_id"], c["kind"], c["date"]))
        if c["is_me"]:
            c["wish_count"] = await db.wishes.count_documents(
                {"to_user_id": user["user_id"], "kind": c["kind"], "occasion_date": c["date"]}
            )
    return {"today": today_d.isoformat(), "celebrations": items}

# ---------- Wishes and 1:1 directory chat ----------
import directory_chat

directory_chat.configure({
    "router": api_router,
    "db": db,
    "now_utc": now_utc,
    "put_object": put_object,
    "scrub_object": scrub_object,
    "log_activity": log_activity,
    "push_to_subscriptions": push_to_subscriptions,
    "track": _track,
    "get_current_user": get_current_user,
    "require_admin": require_admin,
    "load_visibility_groups": load_visibility_groups,
    "scoped_ids_for_directory": scoped_ids_for_directory,
    "compute_celebrations": compute_celebrations,
    "local_today_date": local_today_date,
    "KIND_LABEL": KIND_LABEL,
    "APP_NAME": APP_NAME,
    "WishIn": WishIn,
    "WishReply": WishReply,
    "ChatOpenIn": ChatOpenIn,
    "ChatMessageIn": ChatMessageIn,
    "ChatBlockIn": ChatBlockIn,
    "ChatReportIn": ChatReportIn,
    "ChatUserToggle": ChatUserToggle,
    "ChatCompanyToggle": ChatCompanyToggle,
    "ChatReportDecision": ChatReportDecision,
})
can_message_map = directory_chat.can_message_map
authorize_chat_photo = directory_chat.authorize_chat_photo
run_chat_purge = directory_chat.run_chat_purge

# ---------- 1:1 WebRTC calls (signaling only; media is peer-to-peer) ----------
import calls

calls.configure({
    "router": api_router,
    "get_current_user": get_current_user,
    "get_session_user": get_session_user,
    "now_utc": now_utc,
    "spawn_user_push": spawn_user_push,
})

# ---------- Morning celebrations cron ----------
def _cron_authorized(request: Request) -> bool:
    expected = os.environ["WEBHOOK_CRON_SECRET"]
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return False
    return hmac.compare_digest(header[7:].encode(), expected.encode())

directory_chat.mount_cron(api_router, _cron_authorized)

async def run_morning_celebrations(day_key: str):
    today_d = ddate.fromisoformat(day_key)
    items = [c for c in await compute_celebrations(today_d, 0)]
    if not items:
        await db.cron_runs.update_one({"key": f"celebrations-{day_key}"}, {"$set": {"status": "nothing_today", "sent": 0}})
        return
    # celebrations: false stays unsubscribed. A missing flag still receives the push.
    subs = await db.push_subscriptions.find({"celebrations": {"$ne": False}}, {"_id": 0}).to_list(5000)
    by_user: dict = {}
    for sub in subs:
        by_user.setdefault(sub["user_id"], []).append(sub)
    wanted = list(set(by_user) | {item["user_id"] for item in items})
    people = {
        u["user_id"]: u for u in await db.users.find(
            {"user_id": {"$in": wanted}},
            {"_id": 0, "user_id": 1, "name": 1, "role": 1, "site": 1, "managed_sites": 1},
        ).to_list(len(wanted) or 1)
    }
    groups = await load_visibility_groups()
    scoped_for = {}
    for uid, viewer in people.items():
        if uid in by_user and viewer.get("role") == "sub_admin" and not managed_branch_names(viewer):
            scoped_for[uid] = await scoped_user_ids(viewer)
    notices = {
        note["user_id"]: note for note in morning_celebration_notices(
            [people[uid] for uid in by_user if uid in people], items, people, groups, scoped_for,
        )
    }
    sent = 0
    for uid, user_subs in by_user.items():
        note = notices.get(uid)
        if not note:
            continue
        sent += await push_to_subscriptions(user_subs, {
            "title": note["title"], "body": note["body"], "tag": f"celebrations-{day_key}", "url": "/dashboard",
        })
    await db.cron_runs.update_one({"key": f"celebrations-{day_key}"}, {"$set": {"status": "done", "sent": sent, "celebrations": len(items)}})

@api_router.post("/cron/celebrations")
async def cron_celebrations(request: Request):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    if not _cron_authorized(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    try:
        envelope = await request.json()
    except ValueError:
        envelope = None
    if envelope is not None and not isinstance(envelope, dict):
        raise HTTPException(status_code=400, detail="Invalid body")
    run_id = request.headers.get("X-Webhook-Id") or (envelope or {}).get("run_id") or uuid.uuid4().hex
    day_key = datetime.now(ZoneInfo(DEFAULT_TZ)).date().isoformat()
    try:
        await db.cron_runs.insert_one({"key": f"celebrations-{day_key}", "run_id": run_id, "status": "queued", "created_at": now_utc().isoformat()})
    except DuplicateKeyError:
        return {"ok": True, "duplicate": True}
    _track(asyncio.create_task(run_morning_celebrations(day_key)))
    return {"ok": True, "queued": day_key}

# ---------- Missed check-out reminder cron ----------
async def run_checkout_reminders() -> int:
    since = (now_utc() - timedelta(days=1)).date().isoformat()
    opens = await db.attendance.find({"check_out": None, "checkout_reminder_sent": {"$ne": True}, "date": {"$gte": since}}, {"_id": 0}).to_list(5000)
    if not opens:
        return 0
    users = {u["user_id"]: u for u in await db.users.find(
        {"user_id": {"$in": list({o["user_id"] for o in opens})}}, {"_id": 0, "face_descriptor": 0, "password_hash": 0}).to_list(5000)}
    resolve = await load_resolution(users, [o.get("date") for o in opens])
    sent = 0
    for rec in opens:
        u = users.get(rec["user_id"]) or {}
        end_label = u.get("shift_end")
        start_s, end_s = u.get("shift_start"), u.get("shift_end")
        if rec.get("date"):
            timing = resolve(rec["user_id"], ddate.fromisoformat(rec["date"]))
            start_s, end_s = cap_shift(timing, u.get("shift_start"), u.get("shift_end"))
            if timing.uses_schedule and timing.working and timing.end:
                end_label = timing.end
        start, end = parse_hhmm(start_s or ""), parse_hhmm(end_s or "")
        if not start or not end or end <= start or not end_label:
            continue
        tz = ZoneInfo(u.get("timezone") or DEFAULT_TZ)
        local_in = parse_iso(rec["check_in"]).astimezone(tz)
        shift_end_dt = datetime.combine(local_in.date(), end, tz)
        if local_in >= shift_end_dt or now_utc() < shift_end_dt or now_utc().astimezone(tz).date() != local_in.date():
            continue
        # One reminder per employee per local day, even if two sessions stayed open.
        day_already = await db.attendance.find_one({
            "user_id": rec["user_id"], "date": rec.get("date"),
            "checkout_reminder_sent": True, "record_id": {"$ne": rec["record_id"]},
        }, {"_id": 1})
        if day_already:
            await db.attendance.update_one({"record_id": rec["record_id"]}, {"$set": {"checkout_reminder_sent": True}})
            continue
        res = await db.attendance.update_one({"record_id": rec["record_id"], "checkout_reminder_sent": {"$ne": True}},
                                             {"$set": {"checkout_reminder_sent": True, "checkout_reminder_at": now_utc().isoformat()}})
        if not res.modified_count:
            continue
        subs = await db.push_subscriptions.find({"user_id": rec["user_id"], "reminders": {"$ne": False}}, {"_id": 0}).to_list(20)
        if subs:
            await push_to_subscriptions(subs, {
                "title": "Forgot to check out?",
                "body": f"Your shift ended at {end_label}. Tap to check out now — otherwise your hours will be counted only up to {end_label}.",
                "tag": f"checkout_{rec['record_id']}", "url": PUSH_URL["checkout_reminder"],
            })
            sent += 1
    return sent

@api_router.post("/cron/checkout-reminders")
async def cron_checkout_reminders(request: Request):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    if not _cron_authorized(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    try:
        envelope = await request.json()
    except ValueError:
        envelope = None
    if envelope is not None and not isinstance(envelope, dict):
        raise HTTPException(status_code=400, detail="Invalid body")
    _track(asyncio.create_task(run_checkout_reminders()))
    return {"ok": True, "queued": True}

# ---------- Morning missed check-out digest (managers) ----------
def _name_list(names: List[str], limit: int = 4) -> str:
    shown = names[:limit]
    rest = len(names) - len(shown)
    return ", ".join(shown) + (f" and {rest} more" if rest else "")

async def run_missed_checkout_digest(day_key: str):
    await auto_close_stale_sessions()
    yday = (ddate.fromisoformat(day_key) - timedelta(days=1)).isoformat()
    recs = await db.attendance.find({"date": yday, "$or": [
        {"check_out": None}, {"auto_closed": True, "auto_close_reason": {"$regex": "^missed checkout"}}]},
        {"_id": 0, "user_id": 1}).to_list(5000)
    missed = {r["user_id"] for r in recs}
    names = {u["user_id"]: u.get("name") or u.get("email") for u in await db.users.find(
        {"user_id": {"$in": list(missed)}}, {"_id": 0, "user_id": 1, "name": 1, "email": 1}).to_list(5000)}
    subs = await db.push_subscriptions.find({"reminders": {"$ne": False}}, {"_id": 0}).to_list(5000)
    managers = {m["user_id"]: m for m in await db.users.find(
        {"user_id": {"$in": list({x["user_id"] for x in subs})}, "role": {"$in": ["admin", "sub_admin"]}}, {"_id": 0}).to_list(500)}
    label = ddate.fromisoformat(yday).strftime("%a %d %b")
    sent = 0
    for mid, m in managers.items():
        ids = await scoped_user_ids(m)
        team = sorted(names[u] for u in missed if u in names and (ids is None or u in ids) and u != mid)
        if team:
            title = f"{len(team)} missed check-out {label}"
            body = f"{_name_list(team)} didn't check out. Their hours were counted only up to shift end or 23:59."
        else:
            title = f"All clear for {label}"
            body = "Everyone in your team checked out yesterday."
        sent += await push_to_subscriptions([x for x in subs if x["user_id"] == mid],
                                            {"title": title, "body": body, "tag": f"missed-digest-{yday}", "url": PUSH_URL["missed_digest"]})
    await db.cron_runs.update_one({"key": f"missed-digest-{day_key}"}, {"$set": {"status": "done", "sent": sent, "missed": len(missed)}})

@api_router.post("/cron/missed-checkout-digest")
async def cron_missed_checkout_digest(request: Request):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    if not _cron_authorized(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    try:
        envelope = await request.json()
    except ValueError:
        envelope = None
    if envelope is not None and not isinstance(envelope, dict):
        raise HTTPException(status_code=400, detail="Invalid body")
    run_id = request.headers.get("X-Webhook-Id") or (envelope or {}).get("run_id") or uuid.uuid4().hex
    day_key = datetime.now(ZoneInfo(DEFAULT_TZ)).date().isoformat()
    try:
        await db.cron_runs.insert_one({"key": f"missed-digest-{day_key}", "run_id": run_id, "status": "queued", "created_at": now_utc().isoformat()})
    except DuplicateKeyError:
        return {"ok": True, "duplicate": True}
    _track(asyncio.create_task(run_missed_checkout_digest(day_key)))
    return {"ok": True, "queued": day_key}

# ---------- Morning admin digest ----------
def _branch_key(site: Optional[str]) -> str:
    return site or "Unassigned"

def morning_digest_message(digest: dict, role: Optional[str]) -> tuple:
    """Short push title and body. Branch lines stay in when there are only a few."""
    day = ddate.fromisoformat(digest["date"])
    title = f"Morning digest · {day.strftime('%a %d %b')}"
    branches = digest.get("branches") or []
    if branches and len(branches) <= 6:
        body = "; ".join(
            f"{row['branch']}: {row['checked_in']} in, {row['on_leave']} leave, {row['not_checked_in']} not in"
            for row in branches
        )
    else:
        totals = digest.get("totals") or {}
        body = (
            f"{totals.get('checked_in', 0)} checked in, {totals.get('on_leave', 0)} on leave, "
            f"{totals.get('not_checked_in', 0)} not in yet"
        )
    late = digest.get("late") or []
    if late:
        body += ". Late: " + _name_list([f"{row['name']} {row['late_by_minutes']}m" for row in late], 3)
    pending = digest.get("pending") or {}
    bits = []
    if pending.get("leave"):
        bits.append(f"{pending['leave']} leave")
    if pending.get("corrections"):
        n = pending["corrections"]
        bits.append(f"{n} correction" + ("s" if n != 1 else ""))
    if role == "admin" and pending.get("bank"):
        bits.append(f"{pending['bank']} bank")
    if bits:
        body += ". Pending: " + ", ".join(bits)
    if not body.endswith("."):
        body += "."
    return title, body[:300]

async def _late_minutes_for(user: dict, rec: dict, timing: DayTiming) -> Optional[int]:
    """Minutes past the saved work-timing start, or the mapped shift start. Grace is 0."""
    if not rec.get("check_in"):
        return None
    day = ddate.fromisoformat(rec.get("date") or user_local_today(user))
    tz = user.get("timezone") or DEFAULT_TZ
    if timing.uses_schedule:
        return late_minutes(parse_iso(rec["check_in"]), day, timing, tz)
    if user.get("shift_start"):
        return compute_late_minutes(rec["check_in"], user)
    return None

async def build_morning_digest(actor: dict, day: str) -> dict:
    """Branch attendance for one IST day, late arrivals, and approvals still waiting.
    Admin: every branch. Sub-admin: the people their existing team scope already covers.
    Includes every joined user in scope (employees and managers) so the branch
    table matches Overview headcount and check-ins, including Unassigned."""
    ids = await scoped_user_ids(actor)
    uf = user_filter(ids)
    staff = await db.users.find(
        {**uf, "pending_invite": {"$ne": True}},
        {"_id": 0, "user_id": 1, "name": 1, "site": 1, "shift_start": 1, "shift_end": 1, "timezone": 1, "role": 1},
    ).to_list(5000)
    by_id = {person["user_id"]: person for person in staff}
    staff_ids = list(by_id)
    first: dict = {}
    leave_ids = set()
    if staff_ids:
        for rec in await db.attendance.find(
            {"user_id": {"$in": staff_ids}, "date": day},
            {"_id": 0, "user_id": 1, "check_in": 1, "date": 1, "superseded_by": 1},
        ).to_list(8000):
            if rec.get("superseded_by") or not rec.get("check_in"):
                continue
            prev = first.get(rec["user_id"])
            if prev is None or rec["check_in"] < prev["check_in"]:
                first[rec["user_id"]] = rec
        for req in await db.leave_requests.find(
            {"user_id": {"$in": staff_ids}, "status": "approved", "start_date": {"$lte": day}, "end_date": {"$gte": day}},
            {"_id": 0, "user_id": 1},
        ).to_list(5000):
            leave_ids.add(req["user_id"])
    resolve = await load_resolution(by_id, [day])
    day_d = ddate.fromisoformat(day)
    late = []
    for uid, rec in first.items():
        person = by_id[uid]
        minutes = await _late_minutes_for(person, rec, resolve(uid, day_d))
        if minutes:
            late.append({
                "user_id": uid,
                "name": person.get("name"),
                "site": _branch_key(person.get("site")),
                "late_by_minutes": minutes,
                "check_in": rec["check_in"],
            })
    late.sort(key=lambda row: (-row["late_by_minutes"], (row.get("name") or "").lower()))
    present = set(first)
    groups: dict = {}
    for person in staff:
        branch = _branch_key(person.get("site"))
        bucket = groups.setdefault(branch, {
            "branch": branch, "checked_in": 0, "on_leave": 0, "not_checked_in": 0, "headcount": 0,
        })
        bucket["headcount"] += 1
        if person["user_id"] in present:
            bucket["checked_in"] += 1
        elif person["user_id"] in leave_ids:
            bucket["on_leave"] += 1
        else:
            bucket["not_checked_in"] += 1
    branches = sorted(groups.values(), key=lambda row: (row["branch"] == "Unassigned", row["branch"].lower()))
    totals = {key: sum(row[key] for row in branches) for key in ("checked_in", "on_leave", "not_checked_in", "headcount")}
    pending_bank = await db.bank_change_requests.count_documents({"status": "pending"}) if actor.get("role") == "admin" else 0
    return {
        "date": day,
        "branches": branches,
        "totals": totals,
        "late": late,
        "pending": {
            "leave": await db.leave_requests.count_documents({"status": "pending", **uf}),
            "corrections": await db.regularizations.count_documents({"status": "pending", **uf}),
            "bank": pending_bank,
        },
    }

async def build_admin_insights(actor: dict) -> dict:
    """Today's attendance by branch, plus the queues an admin actually acts on."""
    day = user_local_today(actor)
    digest = await build_morning_digest(actor, day)
    late_by_branch: dict = {}
    for row in digest["late"]:
        late_by_branch[row["site"]] = late_by_branch.get(row["site"], 0) + 1
    branches = []
    for row in digest["branches"]:
        late_n = late_by_branch.get(row["branch"], 0)
        branches.append({
            "branch": row["branch"],
            "present": max(0, row["checked_in"] - late_n),
            "late": late_n,
            "absent": row["not_checked_in"],
            "on_leave": row["on_leave"],
            "headcount": row["headcount"],
        })
    totals = {key: sum(row[key] for row in branches) for key in ("present", "late", "absent", "on_leave", "headcount")}
    ids = await scoped_user_ids(actor)
    uf = user_filter(ids)
    face_checks = await db.attendance.count_documents({
        **uf,
        "$or": [
            {"check_in_face_review": True, "check_in_face_review_status": None},
            {"check_out_face_review": True, "check_out_face_review_status": None},
        ],
    })
    visit_rows = await db.visit_logs.find({"date": day, **uf}, {"_id": 0, "user_id": 1}).to_list(5000)
    visit_sites: dict = {}
    if visit_rows:
        people = {
            person["user_id"]: person.get("site") or "Unassigned"
            for person in await db.users.find(
                {"user_id": {"$in": list({row["user_id"] for row in visit_rows})}},
                {"_id": 0, "user_id": 1, "site": 1},
            ).to_list(len(visit_rows))
        }
        for row in visit_rows:
            name = people.get(row["user_id"]) or "Unassigned"
            visit_sites[name] = visit_sites.get(name, 0) + 1
    paperwork = await paperwork_report(actor, with_files=False)
    dept_counts: dict = {}
    for person in await db.users.find(uf, {"_id": 0, "department": 1}).to_list(2000):
        key = person.get("department") or "Unassigned"
        dept_counts[key] = dept_counts.get(key, 0) + 1
    return {
        "date": day,
        "branches": branches,
        "totals": totals,
        "pending": {
            "leave": digest["pending"]["leave"],
            "regularisations": digest["pending"]["corrections"],
            "face_checks": face_checks,
        },
        "top_late": [
            {"user_id": row["user_id"], "name": row.get("name"), "site": row.get("site"), "late_by_minutes": row["late_by_minutes"]}
            for row in digest["late"][:8]
        ],
        "visits": {
            "total": len(visit_rows),
            "by_branch": [{"branch": name, "count": count} for name, count in sorted(visit_sites.items(), key=lambda item: (-item[1], item[0].lower()))],
        },
        "documents": {
            "staff": paperwork["summary"]["staff"],
            "complete": paperwork["summary"]["complete"],
            "missing": paperwork["summary"]["missing_any"],
        },
        "departments": [{"name": name, "count": count} for name, count in sorted(dept_counts.items(), key=lambda item: -item[1])],
    }

async def run_morning_digest(day_key: str):
    subs = await db.push_subscriptions.find({}, {"_id": 0}).to_list(5000)
    by_user: dict = {}
    for sub in subs:
        by_user.setdefault(sub["user_id"], []).append(sub)
    managers = await db.users.find(
        {"user_id": {"$in": list(by_user)}, "role": {"$in": ["admin", "sub_admin"]}},
        {"_id": 0, "password_hash": 0, "face_descriptor": 0},
    ).to_list(500)
    sent = 0
    for manager in managers:
        digest = await build_morning_digest(manager, day_key)
        title, body = morning_digest_message(digest, manager.get("role"))
        sent += await push_to_subscriptions(by_user.get(manager["user_id"], []), {
            "title": title,
            "body": body,
            "tag": f"morning-digest-{day_key}",
            "url": "/admin#overview",
        })
    await db.cron_runs.update_one(
        {"key": f"morning-digest-{day_key}"},
        {"$set": {"status": "done", "sent": sent}},
        upsert=True,
    )

@api_router.get("/admin/insights")
async def admin_insights(user: dict = Depends(require_manager)):
    return await build_admin_insights(user)

@api_router.get("/admin/morning-digest")
async def admin_morning_digest(date: Optional[str] = None, user: dict = Depends(require_manager)):
    if date:
        try:
            ddate.fromisoformat(date)
        except ValueError:
            raise HTTPException(status_code=400, detail="Use a YYYY-MM-DD date") from None
        day = date
    else:
        day = datetime.now(ZoneInfo(DEFAULT_TZ)).date().isoformat()
    return await build_morning_digest(user, day)

@api_router.post("/cron/morning-digest")
async def cron_morning_digest(request: Request):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    if not _cron_authorized(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    try:
        envelope = await request.json()
    except ValueError:
        envelope = None
    if envelope is not None and not isinstance(envelope, dict):
        raise HTTPException(status_code=400, detail="Invalid body")
    run_id = request.headers.get("X-Webhook-Id") or (envelope or {}).get("run_id") or uuid.uuid4().hex
    day_key = datetime.now(ZoneInfo(DEFAULT_TZ)).date().isoformat()
    try:
        await db.cron_runs.insert_one({
            "key": f"morning-digest-{day_key}",
            "run_id": run_id,
            "status": "queued",
            "created_at": now_utc().isoformat(),
        })
    except DuplicateKeyError:
        return {"ok": True, "duplicate": True}
    _track(asyncio.create_task(run_morning_digest(day_key)))
    return {"ok": True, "queued": day_key}

# ---------- Employee calendar ----------
def _month_bounds(month: str):
    y, m = map(int, month.split("-"))
    if not 1 <= m <= 12:
        raise HTTPException(status_code=400, detail="Invalid month")
    first = ddate(y, m, 1)
    return first, ddate(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)

SESSION_KEYS = ("record_id", "check_in", "check_out", "net_work_minutes", "duration_minutes", "total_break_minutes",
                "breaks", "late_by_minutes", "early_by_minutes", "auto_closed", "auto_close_reason", "over_cap", "over_break", "regularized",
                "regularized_by", "regularized_at",
                "check_in_branch", "check_out_branch", "status",
                "check_in_photo_path", "check_out_photo_path", "photos_purged_at",
                "check_in_face_verified", "check_out_face_verified",
                "check_in_face_match_score", "check_out_face_match_score",
                "check_in_face_confidence", "check_out_face_confidence",
                "check_in_face_distance", "check_out_face_distance",
                "check_in_liveness", "check_out_liveness",
                "check_in_low_light", "check_out_low_light",
                "check_in_face_review", "check_out_face_review",
                "check_in_face_review_status", "check_out_face_review_status",
                "check_in_lat", "check_in_lng", "check_in_accuracy",
                "check_out_lat", "check_out_lng", "check_out_accuracy",
                "offline_synced", "synced_at", "client_timestamp",
                "check_out_offline_synced", "check_out_synced_at", "check_out_client_timestamp",
                "proxy_marked", "marked_by_id", "marked_by_name", "marked_by_role",
                "proxy_reason", "proxy_note", "proxy_marked_at",
                "check_in_proxy", "check_out_proxy",
                "check_in_marked_by_id", "check_in_marked_by_name",
                "check_out_marked_by_id", "check_out_marked_by_name",
                "check_in_proxy_reason", "check_out_proxy_reason")

async def build_calendar(u: dict, month: str) -> dict:
    await auto_close_stale_sessions()
    first, last = _month_bounds(month)
    f, t = first.isoformat(), last.isoformat()
    uid = u["user_id"]
    recs = await db.attendance.find({"user_id": uid, "date": {"$gte": f, "$lte": t}}, {"_id": 0}).sort("check_in", 1).to_list(2000)
    by_date: dict = {}
    for r in recs:
        if not r.get("superseded_by"):
            by_date.setdefault(r["date"], []).append({k: r.get(k) for k in SESSION_KEYS})
    hols = {h["date"]: h["name"] for h in await db.holidays.find(
        {"date": {"$gte": f, "$lte": t}, **holiday_scope(u.get("site"))}, {"_id": 0, "date": 1, "name": 1}).to_list(200)}
    leave_by_date: dict = {}
    for lv in await db.leave_requests.find({"user_id": uid, "status": "approved", "start_date": {"$lte": t}, "end_date": {"$gte": f}}, {"_id": 0}).to_list(500):
        cur = max(ddate.fromisoformat(lv["start_date"]), first)
        while cur <= min(ddate.fromisoformat(lv["end_date"]), last):
            leave_by_date[cur.isoformat()] = lv
            cur += timedelta(days=1)
    named_regs = await _reg_with_names(await db.regularizations.find(
        {"user_id": uid, "date": {"$gte": f, "$lte": t}}, {"_id": 0}).sort("created_at", 1).to_list(500))
    regs = {r["date"]: r for r in named_regs}
    visits_by_date: dict = {}
    for visit in await db.visit_logs.find(
        {"user_id": uid, "date": {"$gte": f, "$lte": t}}, {"_id": 0}
    ).sort("visited_at", 1).to_list(1000):
        visits_by_date.setdefault(visit.get("date"), []).append(public_visit(visit))
    prof = await db.employee_profiles.find_one({"user_id": uid}, {"_id": 0, "date_of_joining": 1}) or {}
    jd = prof.get("date_of_joining") or (u.get("created_at") or "")[:10] or None
    has_shift = bool(u.get("shift_start"))
    legacy_half = (shift_minutes(u.get("shift_start"), u.get("shift_end")) or 0) / 2
    today_d = local_today_date(u)
    month_dates = []
    cursor = first
    while cursor <= last:
        month_dates.append(cursor.isoformat())
        cursor += timedelta(days=1)
    resolve = await load_resolution({uid: u}, month_dates)
    days, counts = [], {}
    cur = first
    while cur <= last:
        d = cur.isoformat()
        sess = by_date.get(d, [])
        lv = leave_by_date.get(d)
        net = sum((x.get("net_work_minutes") or 0) for x in sess)
        open_now = any(not x.get("check_out") for x in sess)
        timing = resolve(uid, cur)
        shown = timing_public(timing)
        if timing.uses_schedule and timing.working:
            half = (shift_minutes(timing.start, timing.end) or 0) / 2
        elif timing.uses_schedule:
            half = 0
        else:
            half = legacy_half
        status = day_status(cur, today=today_d, present=bool(sess),
                            late=(has_shift or bool(shown)) and any((x.get("late_by_minutes") or 0) > 0 for x in sess),
                            on_leave=bool(lv), holiday=d in hols, weekly_off=u.get("weekly_off", DEFAULT_WEEKLY_OFF),
                            has_shift=has_shift, joined=ddate.fromisoformat(jd) if jd else None,
                            pending_invite=bool(u.get("pending_invite")))
        if sess and any((x.get("auto_closed") and not x.get("regularized")) or x.get("over_cap") for x in sess):
            status = "punch_error"
        elif sess and not open_now and half and net < half and cur != today_d:
            status = "half_day"
        elif lv and lv.get("half_day"):
            status = "half_day"
        elif cur == today_d and not sess and status == "absent":
            status = "today"
        counts[status] = counts.get(status, 0) + 1
        leave_view = None
        if lv:
            leave_view = {
                "leave_type": lv.get("type_name") or lv.get("leave_type") or lv.get("type_code"),
                "type_code": lv.get("type_code"),
                "half_day": lv.get("half_day"),
                "lop": d in set(lv.get("lop_dates") or []),
            }
        days.append({"date": d, "status": status, "sessions": sess, "net_work_minutes": net,
                     "holiday": hols.get(d), "leave": leave_view,
                     "regularization": regs.get(d), "timing": shown,
                     "visits": visits_by_date.get(d, [])})
        cur += timedelta(days=1)
    summary = await month_summary_for(u, month)
    return {"month": month, "today": today_d.isoformat(), "days": days, "counts": counts,
            "total_work_minutes": sum(x["net_work_minutes"] for x in days),
            "shift": {"start": u.get("shift_start"), "end": u.get("shift_end")},
            "summary": summary}

def public_month_summary(month: str, breakdown: dict) -> dict:
    """Staff-facing month card. Same NDP figures a draft payroll run would store, before any override."""
    return project_month_summary(month, breakdown)

async def nwd_for_user_month(user: dict, month: str):
    from payroll_calc import D, days_in_month, default_settings, normalize_settings, nwd_for
    year, mon = map(int, month.split("-"))
    nwd = D(days_in_month(year, mon))
    if not user.get("site"):
        return nwd
    site = await db.sites.find_one({"name": user["site"]}, {"_id": 0, "unit_id": 1})
    if not site:
        return nwd
    from payroll_api import _settings_for
    pack = await _settings_for(site["unit_id"], month)
    settings = normalize_settings(pack.get("settings") or default_settings())
    if settings.get("proration") != "calendar":
        return nwd_for(year, mon, settings, user.get("weekly_off") or [6])
    return nwd

async def month_summary_for(user: dict, month: str) -> dict:
    from payroll_api import _attendance_for
    _month_bounds(month)
    profile = await db.employee_profiles.find_one({"user_id": user["user_id"]}, {"_id": 0}) or {}
    nwd = await nwd_for_user_month(user, month)
    breakdown = await _attendance_for(user, profile, month, nwd)
    return public_month_summary(month, breakdown)

@api_router.get("/me/calendar")
async def my_calendar(month: str = Query(..., pattern=r"^\d{4}-\d{2}$"), user: dict = Depends(get_current_user)):
    return await build_calendar(user, month)

@api_router.get("/me/month-summary")
async def my_month_summary(month: str = Query(..., pattern=r"^\d{4}-\d{2}$"), user: dict = Depends(get_current_user)):
    return await month_summary_for(user, month)

@api_router.get("/absent-today")
async def absent_today(date: Optional[str] = None, user: dict = Depends(get_current_user)):
    """Names on approved leave that day, grouped by branch. Pending and unplanned absences are omitted."""
    if date:
        try:
            ddate.fromisoformat(date)
        except ValueError:
            raise HTTPException(status_code=400, detail="Use a YYYY-MM-DD date") from None
        day = date
    else:
        day = datetime.now(ZoneInfo(DEFAULT_TZ)).date().isoformat()
    reqs = await db.leave_requests.find(
        {"status": "approved", "start_date": {"$lte": day}, "end_date": {"$gte": day}},
        {"_id": 0, "user_id": 1},
    ).to_list(2000)
    ids = list({r["user_id"] for r in reqs})
    people = []
    if ids:
        for emp in await db.users.find(
            {"user_id": {"$in": ids}},
            {"_id": 0, "user_id": 1, "name": 1, "site": 1, "designation": 1, "picture": 1, "face_photo_path": 1},
        ).to_list(len(ids)):
            people.append({
                "user_id": emp["user_id"],
                "name": emp.get("name") or "Staff",
                "site": emp.get("site") or "Unassigned",
                "designation": emp.get("designation") or "",
                "picture": emp.get("picture"),
                "photo_path": emp.get("face_photo_path"),
            })
    scoped = None
    if user.get("role") == "sub_admin" and not (user.get("managed_sites") or []):
        scoped = await scoped_user_ids(user)
    visible = absent_people_for(user, people, scoped)
    grouped: dict = {}
    for person in visible:
        branch = person.get("site") or "Unassigned"
        grouped.setdefault(branch, []).append({
            "name": person["name"],
            "designation": person.get("designation") or "",
            "picture": person.get("picture"),
            "photo_path": person.get("photo_path"),
        })
    branches = [{"branch": name, "people": sorted(rows, key=lambda row: row["name"].lower())}
                for name, rows in sorted(grouped.items(), key=lambda item: item[0].lower())]
    return {"date": day, "branches": branches}

LATE_TODAY_PUBLIC_KEYS = ("name", "branch", "check_in", "late_minutes", "scheduled_start")

@api_router.get("/late-today")
async def late_today(user: dict = Depends(get_current_user)):
    """Staff who checked in after today's start, with how late they are.

    Recalculates from the punch and the scheduled/shift start so stored grace
    on old timing documents, and late_by_minutes written under the old grace,
    do not hide a late arrival. Employees see their own branch only.
    """
    day = user_local_today(user)
    day_d = ddate.fromisoformat(day)
    staff = await db.users.find(
        {"pending_invite": {"$ne": True}},
        {"_id": 0, "user_id": 1, "name": 1, "site": 1, "shift_start": 1, "shift_end": 1, "timezone": 1, "role": 1},
    ).to_list(5000)
    by_id = {person["user_id"]: person for person in staff}
    first: dict = {}
    if by_id:
        for rec in await db.attendance.find(
            {"user_id": {"$in": list(by_id)}, "date": day},
            {"_id": 0, "user_id": 1, "check_in": 1, "date": 1, "superseded_by": 1},
        ).to_list(8000):
            if rec.get("superseded_by") or not rec.get("check_in"):
                continue
            prev = first.get(rec["user_id"])
            if prev is None or rec["check_in"] < prev["check_in"]:
                first[rec["user_id"]] = rec
    resolve = await load_resolution(by_id, [day])
    people = []
    for uid, rec in first.items():
        person = by_id[uid]
        timing = resolve(uid, day_d)
        minutes = await _late_minutes_for(person, rec, timing)
        if not minutes:
            continue
        start = timing.start if timing.working else person.get("shift_start")
        people.append({
            "user_id": uid,
            "name": person.get("name") or "Staff",
            "site": person.get("site") or "Unassigned",
            "branch": person.get("site") or "Unassigned",
            "check_in": rec["check_in"],
            "late_minutes": minutes,
            "scheduled_start": start,
        })
    scoped = None
    if user.get("role") == "sub_admin" and not (user.get("managed_sites") or []):
        scoped = await scoped_user_ids(user)
    visible = late_people_for(user, people, scoped)
    visible.sort(key=lambda row: (-int(row["late_minutes"]), (row.get("name") or "").lower()))
    public = [{key: row.get(key) for key in LATE_TODAY_PUBLIC_KEYS} for row in visible]
    grouped: dict = {}
    for row in public:
        grouped.setdefault(row["branch"], []).append(row)
    branches = [
        {"branch": name, "people": rows}
        for name, rows in sorted(grouped.items(), key=lambda item: item[0].lower())
    ]
    return {"date": day, "people": public, "branches": branches}

@api_router.get("/me/calendar.csv")
async def my_calendar_csv(request: Request, month: str = Query(..., pattern=r"^\d{4}-\d{2}$")):
    user = await user_from_request(request)
    cal = await build_calendar(user, month)
    tz = ZoneInfo(user.get("timezone") or DEFAULT_TZ)
    fmt = lambda iso: parse_iso(iso).astimezone(tz).strftime("%H:%M") if iso else ""
    rows = [[d["date"], d["status"].replace("_", " ").title(),
             " | ".join(f"{fmt(x['check_in'])}-{fmt(x['check_out'])}" for x in d["sessions"]),
             _hm(d["net_work_minutes"]), sum((x.get("total_break_minutes") or 0) for x in d["sessions"]),
             d["holiday"] or (d["leave"] or {}).get("leave_type") or "", timing_csv(d.get("timing"))] for d in cal["days"]]
    return csv_response(["Date", "Status", "Sessions", "Work (h:mm)", "Break (min)", "Holiday / Leave", "Timing"], rows, f"my_attendance_{month}.csv")

# ---------- Proxy attendance (forgot phone / no smartphone) ----------
def _proxy_hhmm(value: Optional[str], *, required: bool, fallback: Optional[str]) -> Optional[str]:
    try:
        parsed = proxy_attendance.normalize_hhmm(value)
    except ValueError:
        raise HTTPException(status_code=400, detail="Use HH:MM times") from None
    if parsed:
        return parsed
    if fallback:
        return fallback
    if required:
        raise HTTPException(status_code=400, detail="Enter the time to mark")
    return None

def _proxy_marker_fields(actor: dict, reason: str, note: Optional[str], punch: str) -> dict:
    now = now_utc().isoformat()
    name = actor.get("name") or actor.get("email") or actor["user_id"]
    fields = {
        "proxy_marked": True,
        "marked_by_id": actor["user_id"],
        "marked_by_name": name,
        "marked_by_role": actor.get("role"),
        "proxy_reason": reason,
        "proxy_note": (note or "").strip() or None,
        "proxy_marked_at": now,
    }
    if punch in ("check_in", "both"):
        fields.update({
            "check_in_proxy": True,
            "check_in_marked_by_id": actor["user_id"],
            "check_in_marked_by_name": name,
            "check_in_proxy_reason": reason,
        })
    if punch in ("check_out", "both"):
        fields.update({
            "check_out_proxy": True,
            "check_out_marked_by_id": actor["user_id"],
            "check_out_marked_by_name": name,
            "check_out_proxy_reason": reason,
        })
    return fields

async def _proxy_targets(actor: dict) -> list[dict]:
    scoped = await scoped_user_ids(actor) if actor.get("role") == "sub_admin" else None
    query = {} if actor.get("role") == "admin" else {"role": "employee"}
    if actor.get("role") == "sub_admin" and scoped is not None:
        query = {"user_id": {"$in": list(scoped)}}
    people = await db.users.find(query, {"_id": 0, "face_descriptor": 0, "password_hash": 0}).to_list(5000)
    return [p for p in people if proxy_attendance.listable_target(actor, p, scoped)]

async def _ensure_proxy_target(actor: dict, target_user_id: str) -> dict:
    target = await db.users.find_one({"user_id": target_user_id}, {"_id": 0, "face_descriptor": 0, "password_hash": 0})
    if not target:
        raise HTTPException(status_code=404, detail="Employee not found")
    scoped = await scoped_user_ids(actor) if actor.get("role") == "sub_admin" else None
    denied = proxy_attendance.mark_denied_reason(actor, target, scoped)
    if denied:
        raise HTTPException(status_code=403, detail=denied)
    return target

def _latest_session(records: list[dict]) -> Optional[dict]:
    open_ones = [r for r in records if r.get("check_in") and not r.get("check_out")]
    if open_ones:
        return sorted(open_ones, key=lambda r: r.get("check_in") or "")[-1]
    dated = [r for r in records if r.get("check_in")]
    if not dated:
        return None
    return sorted(dated, key=lambda r: r.get("check_in") or "")[-1]

@api_router.get("/proxy-attendance")
async def list_proxy_attendance(date: Optional[str] = None, user: dict = Depends(require_proxy_marker)):
    today = local_today_date(user)
    day_text = date or today.isoformat()
    try:
        day = ddate.fromisoformat(day_text)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date") from None
    window_error = proxy_attendance.date_window_error(day, today)
    if window_error:
        raise HTTPException(status_code=400, detail=window_error)
    people = await _proxy_targets(user)
    ids = [p["user_id"] for p in people]
    records = await db.attendance.find(
        {"date": day_text, "user_id": {"$in": ids or ["__none__"]}}, {"_id": 0}
    ).sort("check_in", 1).to_list(5000) if ids else []
    by_user: dict = {}
    for rec in records:
        by_user.setdefault(rec["user_id"], []).append(rec)
    staff = []
    for person in sorted(people, key=lambda p: (p.get("name") or p.get("email") or "").lower()):
        rec = _latest_session(by_user.get(person["user_id"], []))
        staff.append({
            "user_id": person["user_id"],
            "name": person.get("name") or person.get("email"),
            "email": person.get("email"),
            "site": person.get("site"),
            "department": person.get("department"),
            "role": person.get("role"),
            "face_enrolled": bool(person.get("face_enrolled")),
            "status": proxy_attendance.session_status(rec),
            "record_id": rec.get("record_id") if rec else None,
            "check_in": rec.get("check_in") if rec else None,
            "check_out": rec.get("check_out") if rec else None,
            "late_by_minutes": rec.get("late_by_minutes") if rec else None,
            **(proxy_attendance.proxy_public_fields(rec) if rec else proxy_attendance.proxy_public_fields({})),
        })
    return {
        "date": day_text,
        "today": today.isoformat(),
        "min_date": proxy_attendance.min_mark_date(today).isoformat(),
        "staff": staff,
    }

async def _apply_proxy_mark(actor: dict, emp: dict, day_text: str, action: str,
                            cin_hhmm: Optional[str], cout_hhmm: Optional[str],
                            reason: str, note: Optional[str]) -> dict:
    tz = emp.get("timezone") or DEFAULT_TZ
    day_recs = await db.attendance.find({"user_id": emp["user_id"], "date": day_text}, {"_id": 0}).sort("check_in", 1).to_list(50)
    rec = _latest_session(day_recs)
    before = {"check_in": rec.get("check_in") if rec else None, "check_out": rec.get("check_out") if rec else None}
    day = ddate.fromisoformat(day_text)
    timing = await timing_for_user(emp, day)

    if action == "check_in":
        if not cin_hhmm:
            raise HTTPException(status_code=400, detail="Enter the check-in time")
        cin = _local_iso(day_text, cin_hhmm, tz)
        if parse_iso(cin) > now_utc():
            raise HTTPException(status_code=400, detail="Check-in time can't be in the future")
        if rec and rec.get("check_out") and parse_iso(cin) >= parse_iso(rec["check_out"]):
            raise HTTPException(status_code=400, detail="Check-in must be before check-out")
        late = late_minutes(parse_iso(cin), day, timing, tz) if timing.uses_schedule else compute_late_minutes(cin, emp)
        fields = {
            "check_in": cin,
            "late_by_minutes": late,
            "status": "off_duty" if rec and rec.get("check_out") else "on_duty",
            **_proxy_marker_fields(actor, reason, note, "check_in"),
        }
        if rec and rec.get("check_out"):
            calc = compute_session(cin, rec["check_out"], rec.get("total_break_minutes") or 0, emp.get("shift_start"), emp.get("shift_end"))
            fields.update(calc)
            if timing.uses_schedule:
                fields["early_by_minutes"] = early_minutes(parse_iso(rec["check_out"]), day, timing, tz)
        if rec:
            keep = {} if rec.get("original_check_in") else {"original_check_in": rec.get("check_in")}
            await db.attendance.update_one({"record_id": rec["record_id"]}, {"$set": {**fields, **keep}})
            record_id = rec["record_id"]
        else:
            record_id = f"att_{uuid.uuid4().hex[:12]}"
            await db.attendance.insert_one({
                "record_id": record_id, "user_id": emp["user_id"], "date": day_text,
                "check_out": None, "breaks": [], "total_break_minutes": 0, "on_break": False,
                "check_in_branch": None, **fields,
            })
        after_in, after_out = cin, (rec.get("check_out") if rec else None)

    elif action == "check_out":
        if not rec or not rec.get("check_in"):
            raise HTTPException(status_code=400, detail="This employee has no check-in to close")
        if not cout_hhmm:
            raise HTTPException(status_code=400, detail="Enter the check-out time")
        cout = _local_iso(day_text, cout_hhmm, tz)
        if parse_iso(cout) > now_utc():
            raise HTTPException(status_code=400, detail="Check-out time can't be in the future")
        if parse_iso(cout) <= parse_iso(rec["check_in"]):
            raise HTTPException(status_code=400, detail="Check-out must be after check-in")
        breaks = [dict(b) for b in (rec.get("breaks") or [])]
        break_minutes = int(rec.get("total_break_minutes") or 0)
        if rec.get("on_break") and breaks and not breaks[-1].get("end"):
            started = parse_iso(breaks[-1]["start"])
            extra = max(0, int((parse_iso(cout) - started).total_seconds() // 60))
            breaks[-1]["end"] = cout
            breaks[-1]["duration_minutes"] = extra
            breaks[-1]["closed_without_selfie"] = True
            break_minutes += extra
        calc = compute_session(rec["check_in"], cout, break_minutes, emp.get("shift_start"), emp.get("shift_end"))
        break_max = int(emp.get("break_max_minutes") if emp.get("break_max_minutes") is not None else 60)
        fields = {
            "check_out": cout,
            "status": "off_duty",
            "on_break": False,
            "breaks": breaks,
            "total_break_minutes": break_minutes,
            "over_break": break_minutes > break_max,
            "auto_closed": False,
            "auto_close_reason": None,
            **calc,
            **_proxy_marker_fields(actor, reason, note, "check_out"),
        }
        if timing.uses_schedule:
            fields["early_by_minutes"] = early_minutes(parse_iso(cout), day, timing, tz)
        keep = {} if rec.get("original_check_out") or not rec.get("check_out") else {"original_check_out": rec.get("check_out")}
        await db.attendance.update_one({"record_id": rec["record_id"]}, {"$set": {**fields, **keep}})
        await resolve_alerts({"record_id": rec["record_id"], "resolved_at": None}, cout, "checked out")
        record_id = rec["record_id"]
        after_in, after_out = rec["check_in"], cout

    else:
        if not cin_hhmm or not cout_hhmm:
            raise HTTPException(status_code=400, detail="Enter both check-in and check-out times")
        cin, cout = _local_iso(day_text, cin_hhmm, tz), _local_iso(day_text, cout_hhmm, tz)
        if parse_iso(cout) <= parse_iso(cin):
            raise HTTPException(status_code=400, detail="Check-out must be after check-in on the same day")
        if parse_iso(cin) > now_utc() or parse_iso(cout) > now_utc():
            raise HTTPException(status_code=400, detail="Punch times can't be in the future")
        late = late_minutes(parse_iso(cin), day, timing, tz) if timing.uses_schedule else compute_late_minutes(cin, emp)
        breaks = sum(int(r.get("total_break_minutes") or 0) for r in day_recs)
        calc = compute_session(cin, cout, breaks, emp.get("shift_start"), emp.get("shift_end"))
        break_max = int(emp.get("break_max_minutes") if emp.get("break_max_minutes") is not None else 60)
        fields = {
            "check_in": cin, "check_out": cout, "status": "off_duty", "on_break": False,
            "auto_closed": False, "auto_close_reason": None, "late_by_minutes": late,
            "over_break": breaks > break_max, **calc,
            **_proxy_marker_fields(actor, reason, note, "both"),
        }
        if timing.uses_schedule:
            fields["early_by_minutes"] = early_minutes(parse_iso(cout), day, timing, tz)
        if rec:
            keep = {}
            if not rec.get("original_check_in"):
                keep["original_check_in"] = rec.get("check_in")
            if rec.get("check_out") and not rec.get("original_check_out"):
                keep["original_check_out"] = rec.get("check_out")
            await db.attendance.update_one({"record_id": rec["record_id"]}, {"$set": {**fields, **keep}})
            await resolve_alerts({"record_id": rec["record_id"], "resolved_at": None}, cout, "checked out")
            record_id = rec["record_id"]
        else:
            record_id = f"att_{uuid.uuid4().hex[:12]}"
            await db.attendance.insert_one({
                "record_id": record_id, "user_id": emp["user_id"], "date": day_text,
                "breaks": [], "total_break_minutes": 0, "check_in_branch": None, **fields,
            })
        after_in, after_out = cin, cout

    saved = await db.attendance.find_one({"record_id": record_id}, {"_id": 0})
    return {"record": saved, "before": before, "after": {"check_in": after_in, "check_out": after_out}}

@api_router.post("/proxy-attendance")
async def mark_proxy_attendance(payload: ProxyAttendanceIn, user: dict = Depends(require_proxy_marker)):
    emp = await _ensure_proxy_target(user, payload.user_id)
    today = local_today_date(emp)
    day_text = payload.date or today.isoformat()
    try:
        day = ddate.fromisoformat(day_text)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date") from None
    window_error = proxy_attendance.date_window_error(day, today)
    if window_error:
        raise HTTPException(status_code=400, detail=window_error)
    reason_problem = proxy_attendance.reason_error(payload.reason, payload.note)
    if reason_problem:
        raise HTTPException(status_code=400, detail=reason_problem)
    now_local = user_local_now(emp)
    live_default = proxy_attendance.default_time_for(day, today, now_local)
    need_in = payload.action in ("check_in", "both")
    need_out = payload.action in ("check_out", "both")
    cin = _proxy_hhmm(payload.check_in, required=need_in, fallback=live_default if need_in else None)
    cout = _proxy_hhmm(payload.check_out, required=need_out, fallback=live_default if need_out else None)
    result = await _apply_proxy_mark(user, emp, day_text, payload.action, cin, cout, payload.reason, payload.note)
    rec = result["record"] or {}
    label = proxy_attendance.reason_label(payload.reason)
    note = (payload.note or "").strip()
    summary = f"{day_text} {payload.action.replace('_', ' ')} · {label}" + (f" · {note}" if note else "")
    await log_activity(
        user, "proxy_attendance_marked", emp.get("name") or emp["user_id"], summary,
        entity_type="attendance", entity_id=rec.get("record_id") or "",
        target_user_id=emp["user_id"],
        changes={
            "date": day_text,
            "action": payload.action,
            "reason": payload.reason,
            "note": note or None,
            "check_in": {"before": result["before"]["check_in"], "after": result["after"]["check_in"]},
            "check_out": {"before": result["before"]["check_out"], "after": result["after"]["check_out"]},
        },
    )
    return {"ok": True, "record": rec}

# ---------- Attendance correction (regularization) ----------
def _local_iso(day: str, hhmm: str, tz_name: str) -> str:
    t = parse_hhmm(hhmm)
    if not t:
        raise HTTPException(status_code=400, detail="Use HH:MM times")
    return datetime.combine(ddate.fromisoformat(day), t, ZoneInfo(tz_name)).astimezone(timezone.utc).isoformat()

async def _reg_with_names(items: List[dict]) -> List[dict]:
    ids = {i["user_id"] for i in items} | {i.get("decided_by") for i in items if i.get("decided_by")}
    names = {u["user_id"]: u.get("name") or u.get("email") for u in await db.users.find(
        {"user_id": {"$in": list(ids)}}, {"_id": 0, "user_id": 1, "name": 1, "email": 1}).to_list(1000)}
    return [{**i, "name": names.get(i["user_id"]), "decided_by_name": names.get(i.get("decided_by"))} for i in items]

@api_router.post("/regularizations")
async def create_regularization(payload: RegularizationIn, user: dict = Depends(get_current_user)):
    try:
        day = ddate.fromisoformat(payload.date)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date") from None
    window_error = correction_window_error(day, local_today_date(user))
    if window_error:
        raise HTTPException(status_code=400, detail=window_error)
    tz = user.get("timezone") or DEFAULT_TZ
    cin, cout = _local_iso(payload.date, payload.check_in, tz), _local_iso(payload.date, payload.check_out, tz)
    if cout <= cin:
        raise HTTPException(status_code=400, detail="Check-out must be after check-in on the same day")
    if parse_iso(cout) > now_utc():
        raise HTTPException(status_code=400, detail="Check-out time can't be in the future")
    if len(payload.reason.strip()) < 5:
        raise HTTPException(status_code=400, detail="Please explain the reason (at least a few words)")
    if await db.regularizations.find_one({"user_id": user["user_id"], "date": payload.date, "status": "pending"}):
        raise HTTPException(status_code=400, detail="You already have a pending correction for this day")
    doc = {"request_id": f"reg_{uuid.uuid4().hex[:10]}", "user_id": user["user_id"], "date": payload.date,
           "check_in": payload.check_in, "check_out": payload.check_out, "reason": payload.reason.strip(),
           "status": "pending", "created_at": now_utc().isoformat()}
    await db.regularizations.insert_one(doc)
    await log_activity(user, "regularization_requested", user.get("name") or user["user_id"],
                       f"{payload.date} {payload.check_in}-{payload.check_out}")
    _track(asyncio.create_task(push_correction_filed(user, doc)))
    doc.pop("_id", None)
    return {"ok": True, "request": doc}

@api_router.get("/regularizations/mine")
async def my_regularizations(user: dict = Depends(get_current_user)):
    items = await db.regularizations.find({"user_id": user["user_id"]}, {"_id": 0}).sort("created_at", -1).to_list(100)
    return {"items": await _reg_with_names(items)}

@api_router.post("/regularizations/{request_id}/cancel")
async def cancel_regularization(request_id: str, user: dict = Depends(get_current_user)):
    res = await db.regularizations.update_one({"request_id": request_id, "user_id": user["user_id"], "status": "pending"},
                                              {"$set": {"status": "cancelled", "decided_at": now_utc().isoformat()}})
    if not res.modified_count:
        raise HTTPException(status_code=404, detail="No pending request to cancel")
    return {"ok": True}

@api_router.get("/admin/regularizations")
async def admin_regularizations(status: Optional[str] = "pending", user: dict = Depends(require_manager)):
    q = {**user_filter(await scoped_user_ids(user))}
    if status and status != "all":
        q["status"] = status
    items = await db.regularizations.find(q, {"_id": 0}).sort("created_at", -1).to_list(500)
    return {"items": await _reg_with_names(items)}

async def apply_regularization(reg: dict, emp: dict, approver: dict):
    tz = emp.get("timezone") or DEFAULT_TZ
    cin, cout = _local_iso(reg["date"], reg["check_in"], tz), _local_iso(reg["date"], reg["check_out"], tz)
    day_recs = await db.attendance.find({"user_id": emp["user_id"], "date": reg["date"]}, {"_id": 0}).sort("check_in", 1).to_list(50)
    rec = day_recs[0] if day_recs else None
    breaks = sum(int(r.get("total_break_minutes") or 0) for r in day_recs)
    calc = compute_session(cin, cout, breaks, emp.get("shift_start"), emp.get("shift_end"))
    day = ddate.fromisoformat(reg["date"])
    timing = await timing_for_user(emp, day)
    if timing.uses_schedule:
        late = late_minutes(parse_iso(cin), day, timing, tz)
    else:
        late = compute_late_minutes(cin, emp)
    approved_at = now_utc().isoformat()
    fields = {"check_in": cin, "check_out": cout, "status": "off_duty", "on_break": False, "auto_closed": False,
              "auto_close_reason": None, "regularized": True, "regularization_id": reg["request_id"],
              "regularized_by": approver["user_id"], "regularized_at": approved_at,
              "late_by_minutes": late,
              "over_break": breaks > int(emp.get("break_max_minutes") if emp.get("break_max_minutes") is not None else 60), **calc}
    if timing.uses_schedule:
        fields["early_by_minutes"] = early_minutes(parse_iso(cout), day, timing, tz)
    if rec:
        keep = {} if rec.get("regularized") else {"original_check_in": rec.get("check_in"), "original_check_out": rec.get("check_out")}
        await db.attendance.update_one({"record_id": rec["record_id"]}, {"$set": {**fields, **keep}})
        await resolve_alerts({"record_id": rec["record_id"], "resolved_at": None}, cout, "regularized")
    else:
        await db.attendance.insert_one({"record_id": f"att_{uuid.uuid4().hex[:12]}", "user_id": emp["user_id"], "date": reg["date"],
                                        "breaks": [], "total_break_minutes": 0, "check_in_branch": None, **fields})
    # The corrected span covers the whole day, so other sessions that day stop counting (originals are kept).
    for r in day_recs[1:]:
        keep = {} if r.get("superseded_by") else {"original_net_work_minutes": r.get("net_work_minutes"),
                                                 "original_auto_closed": r.get("auto_closed"), "original_over_cap": r.get("over_cap")}
        await db.attendance.update_one({"record_id": r["record_id"]}, {"$set": {
            **keep, "superseded_by": reg["request_id"], "net_work_minutes": 0, "overtime_minutes": 0,
            "auto_closed": False, "over_cap": False, "late_by_minutes": 0}})

@api_router.post("/admin/regularizations/{request_id}/decide")
async def decide_regularization(request_id: str, payload: RegularizationDecision, user: dict = Depends(require_admin)):
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    reg = await db.regularizations.find_one({"request_id": request_id}, {"_id": 0})
    if not reg:
        raise HTTPException(status_code=404, detail="Not found")
    if reg["user_id"] == user["user_id"]:
        raise HTTPException(status_code=403, detail="You cannot decide your own attendance correction")
    await ensure_in_scope(user, reg["user_id"])
    note = (payload.note or "").strip()
    if payload.decision == "rejected" and not note:
        raise HTTPException(status_code=400, detail="Add a note explaining why it was rejected")
    if payload.decision == "approved" and await db.attendance.find_one({"user_id": reg["user_id"], "date": reg["date"], "check_out": None}):
        raise HTTPException(status_code=400, detail="This employee is still checked in for that day. Approve after they check out.")
    res = await db.regularizations.update_one({"request_id": request_id, "status": "pending"}, {"$set": {
        "status": payload.decision, "manager_note": note or None, "decided_by": user["user_id"], "decided_at": now_utc().isoformat()}})
    if not res.modified_count:
        raise HTTPException(status_code=400, detail="This request was already decided")
    emp = await db.users.find_one({"user_id": reg["user_id"]}, {"_id": 0, "password_hash": 0, "face_descriptor": 0})
    if payload.decision == "approved":
        await apply_regularization(reg, emp, user)
    await log_activity(user, f"regularization_{payload.decision}", emp.get("name") or reg["user_id"],
                       f"{reg['date']} {reg['check_in']}-{reg['check_out']}" + (f" · {note}" if note else ""),
                       entity_type="attendance", entity_id=request_id, target_user_id=reg["user_id"],
                       changes={"status": {"before": "pending", "after": payload.decision},
                                "date": reg["date"], "check_in": reg["check_in"], "check_out": reg["check_out"],
                                "note": note or None})
    nice = ddate.fromisoformat(reg["date"]).strftime("%d %b")
    _track(asyncio.create_task(push_to_user(reg["user_id"], {
        "title": f"Correction {payload.decision} for {nice}",
        "body": note or (f"Your times {reg['check_in']}–{reg['check_out']} were applied." if payload.decision == "approved" else ""),
        "tag": f"reg_{request_id}", "url": PUSH_URL["correction_decision"]})))
    return {"ok": True}

# ---------- Full data export (admin only) ----------
def _export_filename(job: dict) -> str:
    return f"kelasa-export-{parse_iso(job['started_at']).astimezone(ZoneInfo(DEFAULT_TZ)).strftime('%Y-%m-%d-%H%M')}.zip"

def _export_view(job: dict) -> dict:
    return {**{k: job.get(k) for k in ("job_id", "status", "progress", "size_bytes", "error", "stage", "started_at",
                                       "finished_at", "manifest_summary")}, "filename": _export_filename(job)}

@api_router.post("/admin/export/start")
async def export_start(user: dict = Depends(require_admin)):
    try:
        job = export_job.start_export(os.environ["MONGO_URL"], os.environ["DB_NAME"], f"{APP_NAME}/", get_object, user.get("email"))
    except RuntimeError as e:
        raise HTTPException(status_code=409, detail=str(e)) from None
    await log_activity(user, "data_export", user.get("email") or user["user_id"], f"Full data export started at {job['started_at']}")
    return {"job_id": job["job_id"]}

@api_router.get("/admin/export/current")
async def export_current(user: dict = Depends(require_admin)):
    job = export_job.latest_job()
    return {"job": _export_view(job) if job else None}

@api_router.get("/admin/export/status/{job_id}")
async def export_status(job_id: str, user: dict = Depends(require_admin)):
    job = export_job.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Export not found")
    return _export_view(job)

@api_router.get("/admin/export/download/{job_id}")
async def export_download(job_id: str, user: dict = Depends(require_admin)):
    job = export_job.get_job(job_id)
    if not job or job["status"] != "done" or not os.path.exists(job["file"]):
        raise HTTPException(status_code=404, detail="Export file not available")
    return FileResponse(job["file"], media_type="application/zip", filename=_export_filename(job))

# ---------- Monthly payroll summary ----------
def _hm(m: int) -> str:
    return f"{(m or 0) // 60}:{(m or 0) % 60:02d}"

@api_router.get("/admin/reports/payroll-summary")
async def payroll_summary(request: Request, month: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
                          format: Literal["xlsx", "csv"] = "xlsx"):
    u = await manager_from_request(request)
    y, m = map(int, month.split("-"))
    if not 1 <= m <= 12:
        raise HTTPException(status_code=400, detail="Invalid month")
    first = ddate(y, m, 1)
    last = (ddate(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1))
    rows = await build_report(first.isoformat(), last.isoformat(), await scoped_user_ids(u))
    header = ["Employee", "Email", "Department", "Branch", "Days in Month", "Present Days", "Leave Days", "Holidays",
              "Weekly Offs", "No Shift Days", "Not Yet Joined", "Upcoming Days", "Absent Days", "Late Days", "Work Hours (h:mm)", "Work Hours (decimal)",
              "Auto-closed Days (missed checkout)", "Sessions over 16h"]
    data = [[r["name"], r["email"], r.get("department") or "", r.get("site") or "", (last - first).days + 1,
             r["present_days"], r["leave_days"], r["holiday_days"], r["weekly_off_days"], r["no_shift_days"],
             r["not_joined_days"], r["future_days"], r["absent_days"], r["late_days"], _hm(r["total_work_minutes"]), round((r["total_work_minutes"] or 0) / 60, 2),
             r["auto_closed_sessions"], r["over_cap_sessions"]] for r in rows]
    await log_activity(u, "payroll_summary_export", f"Payroll summary {month}", f"{len(data)} employees, {format}")
    fname = f"payroll_summary_{month}"
    if format == "csv":
        return csv_response(header, data, f"{fname}.csv")
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = first.strftime("%b %Y")
    ws.append(header)
    for c in ws[1]:
        c.font = Font(bold=True)
    for row in data:
        ws.append([csv_safe_cell(cell) for cell in row])
    for i, h in enumerate(header, 1):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = max(12, len(h) + 2)
    ws.freeze_panes = "B2"
    out = io.BytesIO()
    wb.save(out)
    return StreamingResponse(iter([out.getvalue()]),
                             media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="{fname}.xlsx"'})

# ---------- Payroll details export ----------
@api_router.get("/admin/reports/payroll-details.csv")
async def payroll_details_csv(request: Request):
    u = await user_from_request(request)
    if u.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    ids = await scoped_user_ids(u)
    users = await db.users.find(
        user_filter(ids),
        {"_id": 0, "user_id": 1, "name": 1, "email": 1, "site": 1, "department": 1, "role": 1},
    ).sort("name", 1).to_list(5000)
    profiles = {p["user_id"]: p for p in await db.employee_profiles.find(
        {"user_id": {"$in": [x["user_id"] for x in users]}}, {"_id": 0}).to_list(5000)}
    pending = {r["user_id"] for r in await db.bank_change_requests.find({"status": "pending"}, {"_id": 0, "user_id": 1}).to_list(5000)}
    rows = []
    for x in users:
        p = profiles.get(x["user_id"], {})
        bank = p.get("bank") or {}
        esi = "Not applicable" if p.get("esi_not_applicable") else (p.get("esi") or "")
        rows.append([
            x["user_id"], x.get("name", ""), x.get("email", ""), x.get("site") or "", x.get("department") or "",
            p.get("date_of_joining") or "", bank.get("account_holder", ""),
            bank.get("account_number", ""), bank.get("ifsc", ""), bank.get("bank_name") or "",
            "Not applicable" if p.get("epf_not_applicable") else (p.get("uan") or ""), esi,
            "Change pending approval" if x["user_id"] in pending else ("Approved" if bank else "Missing"),
        ])
    await log_activity(u, "payroll_export", "Payroll details", f"{len(rows)} employees")
    return csv_response([
        "Employee ID", "Name", "Email", "Branch", "Department", "Joining Date", "Account Holder",
        "Account Number", "IFSC", "Bank Name", "EPF UAN", "ESI Number", "Bank Status",
    ], rows, f"payroll_details_{local_today_date(u).isoformat()}.csv")

@api_router.get("/")
async def root():
    return {"message": "Kelasa API", "status": "ok"}

employee_hub.configure({
    "router": api_router,
    "db": db,
    "get_current_user": get_current_user,
    "require_manager": require_manager,
    "now_utc": now_utc,
    "put_object": put_object,
    "APP_NAME": APP_NAME,
    "user_local_today": user_local_today,
    "load_resolution": load_resolution,
    "parse_iso": parse_iso,
    "compute_late_minutes": compute_late_minutes,
    "leave_balances_for": leave_balances_for,
    "holiday_scope": holiday_scope,
    "to_local": to_local,
    "timing_for_user": timing_for_user,
    "punch_local_date": punch_local_date,
    "log_activity": log_activity,
    "scoped_user_ids": scoped_user_ids,
    "user_filter": user_filter,
    "ensure_in_scope": ensure_in_scope,
})

app.include_router(api_router)
from payroll_api import router as payroll_router, configure_payroll
configure_payroll(
    get_current_user=get_current_user, database=db, log_activity=log_activity,
    push_user=spawn_user_push, put_object=put_object, get_object=get_object,
)
app.include_router(payroll_router)
from admin_tools import router as admin_tools_router, configure_admin_tools, ensure_admin_tool_indexes
configure_admin_tools(get_current_user=get_current_user, database=db, log_activity=log_activity)
app.include_router(admin_tools_router)

def _header_pairs(response: Response):
    """Copy headers except the ones a new body must regenerate. Keeps every set-cookie."""
    pairs = []
    raw = getattr(response.headers, "raw", None)
    items = raw if raw is not None else [(k.encode(), v.encode()) for k, v in response.headers.items()]
    for key, value in items:
        if key.lower() in {b"content-length", b"content-type"}:
            continue
        pairs.append((key.decode("latin-1"), value.decode("latin-1")))
    return pairs


async def _response_bytes(response: Response) -> bytes:
    """BaseHTTPMiddleware streams the body, so response.body is often empty."""
    body = getattr(response, "body", None)
    if body:
        return body
    chunks = []
    iterator = getattr(response, "body_iterator", None)
    if iterator is None:
        return b""
    async for chunk in iterator:
        chunks.append(chunk)
    return b"".join(chunks)


@app.middleware("http")
async def redact_photos_for_non_admins(request: Request, call_next):
    """Strip profile and punch photo fields from JSON unless the caller is a super admin."""
    response = await call_next(request)
    media = (response.media_type or response.headers.get("content-type") or "")
    if "application/json" not in media:
        return response
    body = await _response_bytes(response)
    role = await _viewer_role(request)
    headers = _header_pairs(response)
    if role == "admin" or not body:
        rebuilt = Response(content=body, status_code=response.status_code, media_type=response.media_type, headers=dict(headers))
        return rebuilt
    try:
        payload = json.loads(body)
    except (TypeError, ValueError):
        return Response(content=body, status_code=response.status_code, media_type=response.media_type, headers=dict(headers))
    cleaned = photo_access.redact_stored_photos(payload, None)
    if cleaned == payload:
        return Response(content=body, status_code=response.status_code, media_type=response.media_type, headers=dict(headers))
    return JSONResponse(content=cleaned, status_code=response.status_code, headers=dict(headers))


async def _viewer_role(request: Request) -> Optional[str]:
    try:
        token = session_token_from_request(request)
        if not token:
            return None
        session = await find_stored_session(token)
        if not session:
            return None
        user = await db.users.find_one({"user_id": session.get("user_id")}, {"_id": 0, "role": 1})
    except Exception:
        return None
    return (user or {}).get("role")


@app.middleware("http")
async def reject_disallowed_write_origins(request: Request, call_next):
    """CSRF guard: cookie-authenticated writes must come from an allowed Origin.

    Requests without an Origin header (pytest, cron, server-to-server) are left
    alone. Safe methods are not checked.
    """
    if request.method in WRITE_METHODS:
        origin = request.headers.get("origin")
        if origin and not origin_is_allowed(origin):
            return JSONResponse({"detail": "Origin not allowed"}, status_code=403)
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)

async def migrate_session_expiry_fields():
    """Copy ISO-string expires_at onto expires_at_dt without rewriting expires_at.

    Active sessions keep working: validation still accepts the original ISO
    string, and the TTL index only starts applying after the datetime exists.
    """
    async for doc in db.user_sessions.find({}, {"_id": 1, "expires_at": 1, "expires_at_dt": 1}):
        if isinstance(doc.get("expires_at_dt"), datetime):
            continue
        expires_at = parse_session_expiry(doc.get("expires_at"))
        if expires_at is None:
            continue
        await db.user_sessions.update_one({"_id": doc["_id"]}, {"$set": {"expires_at_dt": expires_at}})


async def purge_expired_sessions():
    now = now_utc()
    await db.user_sessions.delete_many({"expires_at_dt": {"$lte": now}})
    stale_ids = []
    async for doc in db.user_sessions.find(
        {"$or": [{"expires_at_dt": {"$exists": False}}, {"expires_at_dt": None}]},
        {"_id": 1, "expires_at": 1},
    ):
        expires_at = parse_session_expiry(doc.get("expires_at"))
        if expires_at is None or expires_at < now:
            stale_ids.append(doc["_id"])
    if stale_ids:
        await db.user_sessions.delete_many({"_id": {"$in": stale_ids}})


@app.on_event("startup")
async def startup():
    init_storage()
    await ensure_indexes()
    await migrate_session_expiry_fields()
    await purge_expired_sessions()
    await ensure_document_requirements()
    await recalc_attendance_migration()
    _track(asyncio.create_task(run_selfie_purge()))
    _track(asyncio.create_task(auto_close_loop()))
    await seed_admin_password()
    await seed_leave_types()
    from payroll_api import ensure_payroll_indexes
    await ensure_payroll_indexes(db)
    await employee_hub.ensure_indexes()
    await ensure_admin_tool_indexes(db)
    await calls.ensure_indexes()

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()
