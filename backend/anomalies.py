"""Attendance anomaly detection for anti-proxy and punch integrity.

Defaults (also shown in the admin console):

* Repeated face mismatches — 2 or more mismatch / failed face checks for the
  same employee on the same local calendar day. A mismatch is a punch or
  break whose review reason includes ``face mismatch``, ``no face``,
  ``multiple faces``, or ``unreadable photo``.
* Out-of-branch punches — a punch more than 150 metres outside the
  employee's assigned branch geofence, after the same GPS slack the punch
  gate uses (accuracy capped at 50 m).
* Shared device — the same persisted device id punches for two or more
  different employees on the same local calendar day.

Each incident has a stable ``incident_key``. Acknowledging it keeps that
key closed; later events on the same incident update the details and do
not reopen the alert.
"""

from __future__ import annotations

import math
import re
import uuid
from datetime import datetime, timezone
from typing import Iterable, Optional

FACE_MISMATCH_THRESHOLD = 2
OUT_OF_BRANCH_METERS = 150
GEOFENCE_ACCURACY_TOLERANCE_M = 50
SCAN_DAYS = 7

FACE_MISMATCH_MARKERS = (
    "face mismatch",
    "no face",
    "multiple faces",
    "unreadable photo",
)

ANOMALY_TYPES = ("face_mismatch", "out_of_branch", "shared_device")

_DEVICE_ID = re.compile(r"^[A-Za-z0-9._:-]{8,80}$")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_device_id(value: Optional[str]) -> Optional[str]:
    """Accept a client device id, or None when an older client omitted it."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or not _DEVICE_ID.match(text):
        return None
    return text


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    radius = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


def is_face_mismatch(reason: Optional[str], verified: Optional[bool] = None) -> bool:
    text = (reason or "").strip().lower()
    if any(marker in text for marker in FACE_MISMATCH_MARKERS):
        return True
    return verified is False and "mismatch" in text


def _reason_of(record: dict, prefix: str) -> tuple[Optional[str], Optional[bool]]:
    return record.get(f"{prefix}_face_review_reason"), record.get(f"{prefix}_face_verified")


def _proxy_punch(record: dict, prefix: str) -> bool:
    return bool(record.get(f"{prefix}_proxy"))


def _slot_photo(container: dict, prefix: str) -> tuple[Optional[str], bool]:
    return container.get(f"{prefix}_photo_path"), bool(container.get(f"{prefix}_photo_expired"))


def face_mismatch_events(records: Iterable[dict]) -> list[dict]:
    events = []
    for record in records:
        for prefix, kind in (("check_in", "check_in"), ("check_out", "check_out")):
            if _proxy_punch(record, prefix):
                continue
            reason, verified = _reason_of(record, prefix)
            if is_face_mismatch(reason, verified):
                photo, expired = _slot_photo(record, prefix)
                events.append({
                    "record_id": record.get("record_id"),
                    "kind": kind,
                    "reason": reason,
                    "at": record.get(kind) or record.get("check_in"),
                    "photo_path": photo,
                    "photo_expired": expired and not photo,
                })
        for brk in record.get("breaks") or []:
            if not isinstance(brk, dict):
                continue
            for prefix, kind in (("start", "break_start"), ("end", "break_end")):
                reason, verified = _reason_of(brk, prefix)
                if is_face_mismatch(reason, verified):
                    photo, expired = _slot_photo(brk, prefix)
                    events.append({
                        "record_id": record.get("record_id"),
                        "kind": kind,
                        "reason": reason,
                        "at": brk.get("start" if prefix == "start" else "end"),
                        "photo_path": photo,
                        "photo_expired": expired and not photo,
                    })
    return events


def metres_outside_branch(branch: dict, lat: float, lng: float, accuracy: Optional[float]) -> Optional[float]:
    if branch.get("lat") is None or branch.get("lng") is None:
        return None
    radius = float(branch.get("radius_m") or 0)
    if radius <= 0:
        return None
    slack = min(float(accuracy or 0), GEOFENCE_ACCURACY_TOLERANCE_M)
    gap = haversine_m(lat, lng, float(branch["lat"]), float(branch["lng"])) - radius - slack
    return gap


def is_out_of_branch(branch: Optional[dict], lat, lng, accuracy: Optional[float]) -> Optional[float]:
    if not branch or lat is None or lng is None:
        return None
    try:
        gap = metres_outside_branch(branch, float(lat), float(lng), accuracy)
    except (TypeError, ValueError):
        return None
    if gap is None or gap <= OUT_OF_BRANCH_METERS:
        return None
    return gap


def record_device_ids(record: dict) -> list[str]:
    ids = []
    if not record.get("check_in_proxy"):
        device_id = normalize_device_id(record.get("check_in_device_id"))
        if device_id:
            ids.append(device_id)
    if not record.get("check_out_proxy"):
        device_id = normalize_device_id(record.get("check_out_device_id"))
        if device_id:
            ids.append(device_id)
    for brk in record.get("breaks") or []:
        if not isinstance(brk, dict):
            continue
        for key in ("start_device_id", "end_device_id"):
            device_id = normalize_device_id(brk.get(key))
            if device_id:
                ids.append(device_id)
    return ids


def punch_points(record: dict) -> list[dict]:
    points = []
    if not record.get("check_in_proxy") and record.get("check_in_lat") is not None and record.get("check_in_lng") is not None:
        photo, expired = _slot_photo(record, "check_in")
        points.append({
            "kind": "check_in",
            "lat": record.get("check_in_lat"),
            "lng": record.get("check_in_lng"),
            "accuracy": record.get("check_in_accuracy"),
            "device_id": record.get("check_in_device_id"),
            "at": record.get("check_in"),
            "photo_path": photo,
            "photo_expired": expired and not photo,
        })
    if not record.get("check_out_proxy") and record.get("check_out") and record.get("check_out_lat") is not None and record.get("check_out_lng") is not None:
        photo, expired = _slot_photo(record, "check_out")
        points.append({
            "kind": "check_out",
            "lat": record.get("check_out_lat"),
            "lng": record.get("check_out_lng"),
            "accuracy": record.get("check_out_accuracy"),
            "device_id": record.get("check_out_device_id"),
            "at": record.get("check_out"),
            "photo_path": photo,
            "photo_expired": expired and not photo,
        })
    for brk in record.get("breaks") or []:
        if not isinstance(brk, dict):
            continue
        if brk.get("start_lat") is not None and brk.get("start_lng") is not None:
            photo, expired = _slot_photo(brk, "start")
            points.append({
                "kind": "break_start",
                "lat": brk.get("start_lat"),
                "lng": brk.get("start_lng"),
                "accuracy": brk.get("start_accuracy"),
                "device_id": brk.get("start_device_id"),
                "at": brk.get("start"),
                "photo_path": photo,
                "photo_expired": expired and not photo,
            })
        if brk.get("end") and brk.get("end_lat") is not None and brk.get("end_lng") is not None:
            photo, expired = _slot_photo(brk, "end")
            points.append({
                "kind": "break_end",
                "lat": brk.get("end_lat"),
                "lng": brk.get("end_lng"),
                "accuracy": brk.get("end_accuracy"),
                "device_id": brk.get("end_device_id"),
                "at": brk.get("end"),
                "photo_path": photo,
                "photo_expired": expired and not photo,
            })
    return points


def incident_key(kind: str, *parts: str) -> str:
    return ":".join([kind, *[str(p) for p in parts if p is not None]])


def _first(doc: dict, details: dict, *keys):
    for key in keys:
        if doc.get(key) is not None:
            return doc.get(key)
        if details.get(key) is not None:
            return details.get(key)
    return None


def public_alert(doc: dict) -> dict:
    status = "acknowledged" if doc.get("acknowledged_at") or doc.get("status") == "acknowledged" else "open"
    details = doc.get("details") or {}
    photo = _first(doc, details, "photo_path")
    expired = bool(doc.get("photo_expired") or details.get("photo_expired")) and not photo
    return {
        "alert_id": doc.get("alert_id"),
        "type": doc.get("type"),
        "status": status,
        "incident_key": doc.get("incident_key"),
        "user_id": doc.get("user_id"),
        "user_name": doc.get("user_name"),
        "site": doc.get("site"),
        "date": doc.get("date"),
        "summary": doc.get("summary"),
        "details": details,
        "created_at": doc.get("created_at"),
        "updated_at": doc.get("updated_at"),
        "acknowledged_at": doc.get("acknowledged_at"),
        "acknowledged_by": doc.get("acknowledged_by"),
        "acknowledged_by_name": doc.get("acknowledged_by_name"),
        "involved_user_ids": doc.get("involved_user_ids") or ([doc["user_id"]] if doc.get("user_id") else []),
        "lat": _first(doc, details, "lat"),
        "lng": _first(doc, details, "lng"),
        "accuracy": _first(doc, details, "accuracy"),
        "distance_m": _first(doc, details, "distance_m"),
        "nearest_branch": _first(doc, details, "nearest_branch", "branch_name") or doc.get("site"),
        "branch_lat": _first(doc, details, "branch_lat"),
        "branch_lng": _first(doc, details, "branch_lng"),
        "branch_radius_m": _first(doc, details, "branch_radius_m"),
        "branch_address": _first(doc, details, "branch_address"),
        "photo_path": photo,
        "photo_expired": expired,
        "photo_missing": not photo and not expired,
    }


async def upsert_incident(db, doc: dict) -> dict:
    """Insert an open incident, or refresh details without reopening an acknowledgement."""
    existing = await db.anomaly_alerts.find_one({"incident_key": doc["incident_key"]}, {"_id": 0})
    now = now_iso()
    if existing:
        updates = {
            "details": doc.get("details") or existing.get("details") or {},
            "summary": doc.get("summary") or existing.get("summary"),
            "user_name": doc.get("user_name") or existing.get("user_name"),
            "site": doc.get("site") if doc.get("site") is not None else existing.get("site"),
            "involved_user_ids": doc.get("involved_user_ids") or existing.get("involved_user_ids") or [],
            "updated_at": now,
        }
        for key in ("photo_path", "photo_expired", "photo_missing", "photo_captured_at", "lat", "lng"):
            if key in doc:
                updates[key] = doc[key]
        # Acknowledgement is sticky for this incident key.
        if existing.get("acknowledged_at") or existing.get("status") == "acknowledged":
            updates["status"] = "acknowledged"
        await db.anomaly_alerts.update_one({"incident_key": doc["incident_key"]}, {"$set": updates})
        saved = await db.anomaly_alerts.find_one({"incident_key": doc["incident_key"]}, {"_id": 0})
        return saved or {**existing, **updates}
    row = {
        "alert_id": f"anm_{uuid.uuid4().hex[:12]}",
        "status": "open",
        "acknowledged_at": None,
        "acknowledged_by": None,
        "acknowledged_by_name": None,
        "created_at": now,
        "updated_at": now,
        **doc,
    }
    await db.anomaly_alerts.insert_one(row)
    row.pop("_id", None)
    return row


async def _assigned_branch(db, user: dict) -> Optional[dict]:
    site = (user or {}).get("site")
    if not site:
        return None
    return await db.sites.find_one(
        {"name": site, "lat": {"$ne": None}, "lng": {"$ne": None}, "radius_m": {"$gt": 0}},
        {"_id": 0},
    )


async def evaluate_face_mismatches(db, user: dict, date: str) -> Optional[dict]:
    records = await db.attendance.find(
        {"user_id": user["user_id"], "date": date}, {"_id": 0}
    ).to_list(100)
    events = face_mismatch_events(records)
    if len(events) < FACE_MISMATCH_THRESHOLD:
        return None
    photo = next((event.get("photo_path") for event in reversed(events) if event.get("photo_path")), None)
    expired = any(event.get("photo_expired") for event in events) and not photo
    return await upsert_incident(db, {
        "type": "face_mismatch",
        "incident_key": incident_key("face_mismatch", user["user_id"], date),
        "user_id": user["user_id"],
        "user_name": user.get("name") or user.get("email") or user["user_id"],
        "site": user.get("site"),
        "date": date,
        "involved_user_ids": [user["user_id"]],
        "summary": (
            f"{user.get('name') or user['user_id']} had {len(events)} face mismatches on {date} "
            f"(flag at {FACE_MISMATCH_THRESHOLD} on the same day)"
        ),
        "photo_path": photo,
        "photo_expired": expired,
        "photo_missing": not photo and not expired,
        "details": {
            "count": len(events),
            "threshold": FACE_MISMATCH_THRESHOLD,
            "window": "same_day",
            "events": events,
        },
    })


async def evaluate_out_of_branch(db, user: dict, record: dict) -> list[dict]:
    branch = await _assigned_branch(db, user)
    if not branch:
        return []
    created = []
    for point in punch_points(record):
        gap = is_out_of_branch(branch, point["lat"], point["lng"], point.get("accuracy"))
        if gap is None:
            continue
        distance = int(round(gap))
        created.append(await upsert_incident(db, {
            "type": "out_of_branch",
            "incident_key": incident_key("out_of_branch", record.get("record_id"), point["kind"]),
            "user_id": user["user_id"],
            "user_name": user.get("name") or user.get("email") or user["user_id"],
            "site": user.get("site") or branch.get("name"),
            "date": record.get("date"),
            "involved_user_ids": [user["user_id"]],
            "summary": (
                f"{user.get('name') or user['user_id']} punched {point['kind'].replace('_', ' ')} "
                f"{distance} m outside {branch.get('name')}"
            ),
            "details": {
                "distance_m": distance,
                "threshold_m": OUT_OF_BRANCH_METERS,
                "branch_name": branch.get("name"),
                "branch_lat": branch.get("lat"),
                "branch_lng": branch.get("lng"),
                "branch_radius_m": branch.get("radius_m"),
                "branch_address": branch.get("address"),
                "kind": point["kind"],
                "record_id": record.get("record_id"),
                "lat": point["lat"],
                "lng": point["lng"],
                "accuracy": point.get("accuracy"),
                "photo_path": point.get("photo_path"),
                "photo_expired": bool(point.get("photo_expired")),
            },
            "lat": point["lat"],
            "lng": point["lng"],
            "photo_path": point.get("photo_path"),
            "photo_expired": bool(point.get("photo_expired")),
            "photo_missing": not point.get("photo_path") and not point.get("photo_expired"),
        }))
    return created


async def evaluate_shared_device(db, device_id: Optional[str], date: str) -> Optional[dict]:
    device_id = normalize_device_id(device_id)
    if not device_id or not date:
        return None
    records = await db.attendance.find(
        {"date": date, "$or": [
            {"check_in_device_id": device_id},
            {"check_out_device_id": device_id},
            {"breaks": {"$elemMatch": {"start_device_id": device_id}}},
            {"breaks": {"$elemMatch": {"end_device_id": device_id}}},
        ]},
        {"_id": 0, "user_id": 1, "record_id": 1, "check_in": 1, "check_out": 1},
    ).to_list(500)
    user_ids = sorted({r["user_id"] for r in records if r.get("user_id")})
    if len(user_ids) < 2:
        return None
    users = await db.users.find(
        {"user_id": {"$in": user_ids}},
        {"_id": 0, "user_id": 1, "name": 1, "email": 1, "site": 1},
    ).to_list(50)
    names = [u.get("name") or u.get("email") or u["user_id"] for u in users]
    sites = sorted({u.get("site") for u in users if u.get("site")})
    primary = users[0] if users else {"user_id": user_ids[0]}
    return await upsert_incident(db, {
        "type": "shared_device",
        "incident_key": incident_key("shared_device", device_id, date),
        "user_id": primary.get("user_id") or user_ids[0],
        "user_name": ", ".join(names) if names else ", ".join(user_ids),
        "site": sites[0] if len(sites) == 1 else (sites[0] if sites else None),
        "date": date,
        "involved_user_ids": user_ids,
        "summary": (
            f"The same device punched for {len(user_ids)} employees on {date}: "
            + ", ".join(names or user_ids)
        ),
        "details": {
            "device_id": device_id,
            "employee_count": len(user_ids),
            "employees": [
                {"user_id": u["user_id"], "name": u.get("name") or u.get("email"), "site": u.get("site")}
                for u in users
            ],
            "sites": sites,
            "window": "same_day",
        },
    })


async def evaluate_record(db, user: dict, record: dict) -> None:
    date = record.get("date")
    if not date:
        return
    await evaluate_face_mismatches(db, user, date)
    await evaluate_out_of_branch(db, user, record)
    for device_id in record_device_ids(record):
        await evaluate_shared_device(db, device_id, date)


async def scan_recent(db, days: int = SCAN_DAYS) -> int:
    """Re-evaluate recent punches so a list view stays current after deploys."""
    from datetime import timedelta
    start = (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()
    records = await db.attendance.find({"date": {"$gte": start}}, {"_id": 0}).to_list(8000)
    users = {
        u["user_id"]: u
        for u in await db.users.find(
            {"user_id": {"$in": list({r["user_id"] for r in records})}},
            {"_id": 0, "user_id": 1, "name": 1, "email": 1, "site": 1},
        ).to_list(5000)
    }
    seen_face = set()
    seen_device = set()
    evaluated = 0
    for record in records:
        user = users.get(record.get("user_id"))
        if not user:
            continue
        date = record.get("date")
        face_key = (user["user_id"], date)
        if face_key not in seen_face:
            await evaluate_face_mismatches(db, user, date)
            seen_face.add(face_key)
        await evaluate_out_of_branch(db, user, record)
        for device_id in record_device_ids(record):
            device_key = (device_id, date)
            if device_key not in seen_device:
                await evaluate_shared_device(db, device_id, date)
                seen_device.add(device_key)
        evaluated += 1
    return evaluated
