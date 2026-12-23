"""Append-only admin audit log.

Every admin or sub-admin write listed in AUDIT_ACTIONS is stored once.
Entries are never updated or deleted through the API. Secrets are stripped
before anything is written or returned.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

REDACTED = "[redacted]"

# Keys whose values must never appear in an audit entry.
_SECRET_KEY = re.compile(
    r"(password|passwd|pwd|secret|token|jwt|authorization|private[_-]?key|"
    r"api[_-]?key|session|hash|credential|vapid|smtp)",
    re.IGNORECASE,
)

# bcrypt / argon hashes and JWT-looking strings.
_SECRET_VALUE = re.compile(
    r"^(\$2[aby]\$\d{2}\$[./A-Za-z0-9]{53}|eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)$"
)

AUDIT_ACTIONS = {
    # Attendance edits and missed-punch regularisation
    "regularization_approved": "attendance",
    "regularization_rejected": "attendance",
    "proxy_attendance_marked": "attendance",
    # Leave decisions
    "leave_approved": "leave",
    "leave_rejected": "leave",
    # Work timing / shift
    "shift_updated": "timing",
    "work_timing_updated": "timing",
    "work_timing_cleared": "timing",
    "work_timing_override": "timing",
    "work_timing_override_cleared": "timing",
    "work_timing_copied": "timing",
    # User management
    "employee_added": "users",
    "employee_removed": "users",
    "employee_assigned": "users",
    "role_changed": "users",
    "password_set": "users",
    "face_reset": "users",
    "profile_updated": "users",
    "field_staff_changed": "users",
    "scope_updated": "users",
    "proxy_attendance_permission": "users",
    "document_requirement_created": "users",
    "document_requirement_updated": "users",
    "document_requirement_deleted": "users",
    # Anomaly acknowledgements
    "anomaly_acknowledged": "anomalies",
}

CATEGORY_LABELS = {
    "attendance": "Attendance",
    "leave": "Leave",
    "timing": "Work timing",
    "users": "User management",
    "anomalies": "Anomalies",
}


def is_secret_key(key: Any) -> bool:
    return bool(_SECRET_KEY.search(str(key or "")))


def redact_value(value: Any, key: Any = None) -> Any:
    """Return a JSON-safe copy with secrets replaced by a marker."""
    if key is not None and is_secret_key(key):
        if isinstance(value, dict):
            return {str(k): REDACTED for k in value}
        if isinstance(value, (list, tuple)):
            return [REDACTED for _ in value]
        return REDACTED
    if isinstance(value, dict):
        return {str(k): redact_value(v, k) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_value(item) for item in value]
    if isinstance(value, str) and _SECRET_VALUE.match(value.strip()):
        return REDACTED
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def redact_changes(changes: Optional[dict]) -> dict:
    if not changes:
        return {}
    cleaned = redact_value(changes)
    return cleaned if isinstance(cleaned, dict) else {"value": cleaned}


def contains_secret(payload: Any) -> bool:
    """True when a stored or returned payload still holds a secret value."""
    if isinstance(payload, dict):
        for key, value in payload.items():
            if is_secret_key(key):
                if isinstance(value, dict):
                    if any(item not in (None, "", REDACTED) for item in value.values()):
                        return True
                    continue
                if value not in (None, "", REDACTED):
                    return True
                continue
            if contains_secret(value):
                return True
        return False
    if isinstance(payload, (list, tuple)):
        return any(contains_secret(item) for item in payload)
    if isinstance(payload, str) and _SECRET_VALUE.match(payload.strip()):
        return True
    return False


def action_category(action: str) -> Optional[str]:
    return AUDIT_ACTIONS.get(action)


def should_audit(actor: Optional[dict], action: str) -> bool:
    if not actor or action not in AUDIT_ACTIONS:
        return False
    role = actor.get("role")
    if role in ("admin", "sub_admin"):
        return True
    # Delegated staff may write only the proxy-mark attendance entry.
    return (
        role == "employee"
        and action == "proxy_attendance_marked"
        and bool(actor.get("can_mark_proxy_attendance"))
    )


def build_entry(
    actor: dict,
    action: str,
    *,
    entity_type: str = "",
    entity_id: str = "",
    target_user_id: str = "",
    target_user_name: str = "",
    summary: str = "",
    changes: Optional[dict] = None,
    timestamp: Optional[str] = None,
) -> dict:
    category = action_category(action) or "other"
    return {
        "audit_id": f"aud_{uuid.uuid4().hex[:12]}",
        "timestamp": timestamp or datetime.now(timezone.utc).isoformat(),
        "actor_id": actor.get("user_id") or "",
        "actor_name": actor.get("name") or actor.get("email") or "",
        "actor_role": actor.get("role") or "",
        "action": action,
        "category": category,
        "entity_type": entity_type or category,
        "entity_id": entity_id or "",
        "target_user_id": target_user_id or "",
        "target_user_name": target_user_name or "",
        "summary": summary or action.replace("_", " "),
        "changes": redact_changes(changes),
    }


def public_entry(doc: dict) -> dict:
    """Read-only view. Secrets stay redacted even if a bad write slipped through."""
    entry = {
        "audit_id": doc.get("audit_id"),
        "timestamp": doc.get("timestamp"),
        "actor_id": doc.get("actor_id"),
        "actor_name": doc.get("actor_name"),
        "actor_role": doc.get("actor_role"),
        "action": doc.get("action"),
        "category": doc.get("category") or action_category(doc.get("action") or "") or "other",
        "entity_type": doc.get("entity_type"),
        "entity_id": doc.get("entity_id"),
        "target_user_id": doc.get("target_user_id"),
        "target_user_name": doc.get("target_user_name"),
        "summary": doc.get("summary"),
        "changes": redact_changes(doc.get("changes") if isinstance(doc.get("changes"), dict) else {}),
    }
    return entry
