"""Manager- or delegate-marked attendance for staff without a phone punch.

A proxy mark writes the same attendance fields that hours, late/early,
overview counts, calendars, reports, and payroll already read. It never
stores GPS, a device id, or a face result, so anti-proxy scans do not
treat the marker's phone as the employee's punch.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Optional

PROXY_WINDOW_DAYS = 7
NOTE_MAX = 200

REASON_LABELS = {
    "forgot_phone": "Forgot phone",
    "no_smartphone": "No smartphone",
    "other": "Other",
}

ACTIONS = ("check_in", "check_out", "both")


def normalize_hhmm(value: Optional[str]) -> Optional[str]:
    """Return HH:MM, or None when the value is empty. Raises ValueError if invalid."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    parts = text.split(":")
    if len(parts) < 2:
        raise ValueError("Use HH:MM times")
    try:
        hour = int(parts[0])
        minute = int(parts[1])
    except (TypeError, ValueError) as exc:
        raise ValueError("Use HH:MM times") from exc
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("Use HH:MM times")
    return f"{hour:02d}:{minute:02d}"


def parse_hhmm(value: str) -> time:
    hhmm = normalize_hhmm(value)
    if not hhmm:
        raise ValueError("Use HH:MM times")
    hour, minute = hhmm.split(":")
    return time(int(hour), int(minute))


def date_window_error(day: date, today: date, limit: int = PROXY_WINDOW_DAYS) -> Optional[str]:
    if day > today:
        return "You can't mark attendance for a future day"
    if (today - day).days > limit:
        return f"You can only mark attendance within the last {limit} days"
    return None


def reason_error(reason: Optional[str], note: Optional[str]) -> Optional[str]:
    if reason not in REASON_LABELS:
        return "Pick a reason: Forgot phone, No smartphone, or Other"
    text = (note or "").strip()
    if len(text) > NOTE_MAX:
        return f"Keep the note under {NOTE_MAX} characters"
    return None


def reason_label(reason: Optional[str]) -> str:
    return REASON_LABELS.get(reason or "", "Other")


def session_status(record: Optional[dict]) -> str:
    if not record or not record.get("check_in"):
        return "not_in"
    if record.get("check_out"):
        return "checked_out"
    return "checked_in"


def is_proxy_punch(record: dict, prefix: str) -> bool:
    return bool(record.get(f"{prefix}_proxy") or (
        record.get("proxy_marked") and record.get(f"{prefix}_lat") is None and not record.get(f"{prefix}_device_id")
        and record.get(f"{prefix}_face_verified") is None and not record.get(f"{prefix}_photo_path")
    ))


def proxy_public_fields(record: dict) -> dict:
    return {
        "proxy_marked": bool(record.get("proxy_marked")),
        "marked_by_id": record.get("marked_by_id"),
        "marked_by_name": record.get("marked_by_name"),
        "marked_by_role": record.get("marked_by_role"),
        "proxy_reason": record.get("proxy_reason"),
        "proxy_note": record.get("proxy_note"),
        "proxy_marked_at": record.get("proxy_marked_at"),
        "check_in_proxy": bool(record.get("check_in_proxy")),
        "check_out_proxy": bool(record.get("check_out_proxy")),
        "check_in_marked_by_id": record.get("check_in_marked_by_id"),
        "check_in_marked_by_name": record.get("check_in_marked_by_name"),
        "check_out_marked_by_id": record.get("check_out_marked_by_id"),
        "check_out_marked_by_name": record.get("check_out_marked_by_name"),
        "check_in_proxy_reason": record.get("check_in_proxy_reason"),
        "check_out_proxy_reason": record.get("check_out_proxy_reason"),
    }


def actor_can_use_proxy(actor: dict) -> bool:
    role = actor.get("role")
    if role in ("admin", "sub_admin"):
        return True
    return role == "employee" and bool(actor.get("can_mark_proxy_attendance"))


def delegate_covers(actor: dict, target: dict) -> bool:
    """Delegated employees mark colleagues in their branch, unless admin allowed every branch."""
    if actor.get("proxy_attendance_all_branches"):
        return True
    return (actor.get("site") or None) == (target.get("site") or None)


def mark_denied_reason(actor: dict, target: dict, scoped_ids: Optional[set]) -> Optional[str]:
    """None when this actor may proxy-mark the target. Otherwise a 403 detail."""
    if not actor_can_use_proxy(actor):
        return "You cannot mark attendance for someone else"
    if not target:
        return "Employee not found"
    actor_id = actor.get("user_id")
    target_id = target.get("user_id")
    role = actor.get("role")
    if role != "admin" and target_id == actor_id:
        return "You cannot mark your own attendance this way"
    if role == "admin":
        return None
    if role == "sub_admin":
        if scoped_ids is not None and target_id not in scoped_ids:
            return "This employee is not in your team"
        if target.get("role") in ("admin", "sub_admin"):
            return "Only an admin can manage another admin"
        return None
    # Delegated employee
    if target.get("role") != "employee":
        return "You can only mark attendance for staff in your branch"
    if not delegate_covers(actor, target):
        return "This employee is not in your branch"
    return None


def listable_target(actor: dict, person: dict, scoped_ids: Optional[set]) -> bool:
    return mark_denied_reason(actor, person, scoped_ids) is None


def default_time_for(day: date, today: date, now_local: datetime) -> Optional[str]:
    if day == today:
        return now_local.strftime("%H:%M")
    return None


def min_mark_date(today: date, limit: int = PROXY_WINDOW_DAYS) -> date:
    return today - timedelta(days=limit)
