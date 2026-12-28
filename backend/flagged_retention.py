"""45-day retention for out-of-office snapshots and face-flagged punch photos.

Enrolment photos, avatars, chat photos, documents, and visit photos are not
part of this rule. A face-flagged punch photo is also left out of the
calendar-month selfie purge so it can live for the full 45 days.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import photo_access

logger = logging.getLogger(__name__)

RETAIN_DAYS = 45
DELETABLE_KINDS = frozenset({
    "ooo",
    "flagged",
    "checkin",
    "checkout",
    "break_start",
    "break_end",
})
PUNCH_SLOTS = (
    ("check_in", "check_in", "check_in_photo_path", "check_in_photo_expired"),
    ("check_out", "check_out", "check_out_photo_path", "check_out_photo_expired"),
)
BREAK_SLOTS = (
    ("start", "start", "start_photo_path", "start_photo_expired"),
    ("end", "end", "end_photo_path", "end_photo_expired"),
)


def retention_cutoff(now: datetime | None = None) -> datetime:
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc) - timedelta(days=RETAIN_DAYS)


def _parse(value) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        taken = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if taken.tzinfo is None:
        taken = taken.replace(tzinfo=timezone.utc)
    return taken.astimezone(timezone.utc)


def is_older_than(taken_iso, cutoff: datetime) -> bool:
    taken = _parse(taken_iso)
    if taken is None:
        return False
    return taken < cutoff


def is_face_flagged(doc: dict, prefix: str) -> bool:
    """A stored punch photo that failed or was held back by the face check."""
    if not isinstance(doc, dict):
        return False
    if doc.get(f"{prefix}_face_review") is True:
        return True
    reason = doc.get(f"{prefix}_face_review_reason")
    return doc.get(f"{prefix}_face_verified") is False and bool(reason)


def deletable_path(path, protected: set) -> bool:
    if not isinstance(path, str) or not path or path in protected:
        return False
    return photo_access.kind_of(path) in DELETABLE_KINDS


def _stamp(doc: dict, *keys: str):
    for key in keys:
        if doc.get(key):
            return doc.get(key)
    return None


def collect_expiry(attendance, alerts, anomalies, protected=None, now=None) -> dict:
    """Plan deletions. Does not touch disk or the database.

    ``protected`` paths (enrolment photos and avatars) are never deleted, even
    if a punch row points at one by mistake.
    """
    cutoff = retention_cutoff(now)
    keep_safe = {path for path in (protected or set()) if path}
    paths = set()
    attendance_updates = {}
    alert_updates = {}
    anomaly_updates = {}

    def take(path) -> bool:
        if not deletable_path(path, keep_safe):
            return False
        paths.add(path)
        return True

    def expire_reference(path, taken) -> bool:
        """Clear a link to a photo this job is allowed to delete.

        Punch selfies that are not face-flagged stay on the calendar-month
        purge. This job only removes ooo/ and flagged/ copies, plus punch
        files already chosen above because the face check was flagged.
        """
        if not path:
            return False
        if path in paths:
            return True
        if photo_access.kind_of(path) not in {"ooo", "flagged"}:
            return False
        if not is_older_than(taken, cutoff):
            return False
        return take(path)

    for record in attendance or []:
        if not isinstance(record, dict) or not record.get("record_id"):
            continue
        fields = {}
        for prefix, taken_key, path_key, expired_key in PUNCH_SLOTS:
            path = record.get(path_key)
            if not path or not is_face_flagged(record, prefix):
                continue
            if not is_older_than(record.get(taken_key), cutoff):
                continue
            if take(path):
                fields[path_key] = None
                fields[expired_key] = True
        breaks = []
        breaks_changed = False
        for raw in record.get("breaks") or []:
            if not isinstance(raw, dict):
                breaks.append(raw)
                continue
            brk = dict(raw)
            for prefix, taken_key, path_key, expired_key in BREAK_SLOTS:
                path = brk.get(path_key)
                if not path or not is_face_flagged(brk, prefix):
                    continue
                if not is_older_than(brk.get(taken_key), cutoff):
                    continue
                if take(path):
                    brk[path_key] = None
                    brk[expired_key] = True
                    breaks_changed = True
            breaks.append(brk)
        if breaks_changed:
            fields["breaks"] = breaks
        if fields:
            attendance_updates[record["record_id"]] = fields

    for alert in alerts or []:
        if not isinstance(alert, dict) or not alert.get("alert_id"):
            continue
        path = alert.get("photo_path")
        if not path or alert.get("photo_expired"):
            continue
        taken = _stamp(alert, "photo_captured_at", "created_at")
        if expire_reference(path, taken):
            alert_updates[alert["alert_id"]] = {
                "photo_path": None,
                "photo_expired": True,
                "photo_missing": False,
            }

    for anomaly in anomalies or []:
        if not isinstance(anomaly, dict) or not anomaly.get("alert_id"):
            continue
        fields = {}
        details = dict(anomaly.get("details") or {})
        taken = _stamp(anomaly, "photo_captured_at", "created_at")
        own_path = anomaly.get("photo_path") or details.get("photo_path")
        expire_own = expire_reference(own_path, taken)
        if expire_own:
            fields["photo_path"] = None
            fields["photo_expired"] = True
            fields["photo_missing"] = False
            if "photo_path" in details:
                details["photo_path"] = None
                details["photo_expired"] = True
        events = []
        events_changed = False
        for raw in details.get("events") or []:
            if not isinstance(raw, dict):
                events.append(raw)
                continue
            event = dict(raw)
            path = event.get("photo_path")
            event_taken = _stamp(event, "at") or taken
            if expire_reference(path, event_taken):
                event["photo_path"] = None
                event["photo_expired"] = True
                events_changed = True
            events.append(event)
        if events_changed:
            details["events"] = events
            if not details.get("photo_path"):
                fields["photo_path"] = None
                fields["photo_expired"] = True
        if fields or events_changed:
            if events_changed or "photo_path" in fields:
                fields["details"] = details
            anomaly_updates[anomaly["alert_id"]] = fields

    return {
        "paths": paths,
        "attendance": attendance_updates,
        "alerts": alert_updates,
        "anomalies": anomaly_updates,
        "cutoff": cutoff,
    }


async def purge_stored_photos(db, delete_file, now=None) -> dict:
    """Delete expired OOO and face-flagged files and mark the rows expired."""
    attendance = await db.attendance.find({}, {"_id": 0}).to_list(8000)
    alerts = await db.geofence_alerts.find({}, {"_id": 0}).to_list(8000)
    anomalies = await db.anomaly_alerts.find({}, {"_id": 0}).to_list(8000)
    users = await db.users.find(
        {}, {"_id": 0, "face_photo_path": 1, "avatar_path": 1}
    ).to_list(8000)
    protected = set()
    for user in users:
        if user.get("face_photo_path"):
            protected.add(user["face_photo_path"])
        if user.get("avatar_path"):
            protected.add(user["avatar_path"])
    plan = collect_expiry(attendance, alerts, anomalies, protected, now)
    freed = 0
    deleted = 0
    for path in sorted(plan["paths"]):
        try:
            freed += int(delete_file(path) or 0)
        except Exception:
            logger.warning("Could not delete expired photo %s", path, exc_info=True)
            continue
        deleted += 1
    for record_id, fields in plan["attendance"].items():
        await db.attendance.update_one({"record_id": record_id}, {"$set": fields})
    for alert_id, fields in plan["alerts"].items():
        await db.geofence_alerts.update_one({"alert_id": alert_id}, {"$set": fields})
    for alert_id, fields in plan["anomalies"].items():
        await db.anomaly_alerts.update_one({"alert_id": alert_id}, {"$set": fields})
    summary = {
        "files": deleted,
        "bytes": freed,
        "attendance": len(plan["attendance"]),
        "alerts": len(plan["alerts"]),
        "anomalies": len(plan["anomalies"]),
        "cutoff": plan["cutoff"].isoformat(),
    }
    logger.info(
        "Flagged photo purge: deleted %s file(s), freed %s bytes, "
        "updated %s attendance, %s out-of-office alerts, %s anomalies (before %s)",
        summary["files"], summary["bytes"], summary["attendance"],
        summary["alerts"], summary["anomalies"], summary["cutoff"],
    )
    return summary
