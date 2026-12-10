"""Web push delivery rules: click URLs, TTL, urgency, preferences, dead subscriptions.

Nothing here talks to the database or reads VAPID keys, so the rules can be
tested on their own. A preference field that is missing means ON. That keeps
documents saved before the key existed opted in.
"""
from __future__ import annotations

import json
from urllib.parse import urlparse

# How long a push service should keep a message for a phone that is offline.
PUSH_TTL_NORMAL = 24 * 60 * 60
# Live geofence alerts go stale. Half an hour still covers a short offline gap
# and lines up with the default escalation interval.
PUSH_TTL_LIVE = 30 * 60

# Same-origin static files in frontend/public. Not under /api (auth) or /models (the only
# path the service worker caches). The ?v= query busts browser and PWA caches.
PUSH_ICON = "/icons/push-icon-192.png?v=2"
PUSH_BADGE = "/icons/push-badge-96.png?v=2"

PREF_LEAVE = "leave_updates"
PREF_ANNOUNCEMENTS = "announcements"
PREF_CELEBRATIONS = "celebrations"
PREF_REMINDERS = "reminders"
PREF_PAYSLIPS = "payslips"
PREF_BANK = "bank_updates"
PREF_CORRECTIONS = "attendance_corrections"
PREF_MESSAGES = "messages"

PUSH_PREF_KEYS = (
    PREF_LEAVE,
    PREF_ANNOUNCEMENTS,
    PREF_CELEBRATIONS,
    PREF_REMINDERS,
    PREF_PAYSLIPS,
    PREF_BANK,
    PREF_CORRECTIONS,
    PREF_MESSAGES,
)

# Paths and admin tab hashes that exist in the React app
# (frontend/src/App.js and frontend/src/pages/AdminPanel.jsx).
APP_PATHS = frozenset({
    "/",
    "/reset-password",
    "/change-password",
    "/calendar",
    "/dashboard",
    "/leave",
    "/profile",
    "/wishes",
    "/salary",
    "/admin",
    "/admin/reports",
})
ADMIN_TABS = frozenset({
    "overview", "live", "team", "timings", "leave", "calendar", "notices",
    "documents", "alerts", "corrections", "selfies", "branches", "org", "activity",
    "settings", "payroll",
})

# Every click target the backend puts on a notification. "/" is the signed-in
# home redirect; announcements are shown on both My Day and the admin console.
PUSH_URL = {
    "geofence_live": "/admin#live",
    "geofence_alerts": "/admin#alerts",
    "leave_decision": "/leave",
    "announcement": "/",
    "leave_filed": "/admin#leave",
    "correction_filed": "/admin#corrections",
    "over_break": "/admin#live",
    "bank_filed": "/admin#team",
    "bank_decision": "/profile",
    "wish": "/wishes",
    "celebration": "/dashboard",
    "checkout_reminder": "/dashboard",
    "missed_digest": "/admin/reports",
    "correction_decision": "/calendar",
    "payslip": "/salary",
    "test_manager": "/admin#alerts",
    "test_employee": "/leave",
}

# Employee-facing decision pushes. The URL picks the preference so existing
# callers (including payroll) do not need a second argument. Unknown URLs stay
# on leave updates, which is what push_to_user did before these keys existed.
URL_PREFERENCE = {
    PUSH_URL["payslip"]: PREF_PAYSLIPS,
    PUSH_URL["bank_decision"]: PREF_BANK,
    PUSH_URL["correction_decision"]: PREF_CORRECTIONS,
    PUSH_URL["leave_decision"]: PREF_LEAVE,
}

_URGENCY = {"very-low", "low", "normal", "high"}

# The push service is rejecting our VAPID/auth setup, not this device.
_AUTH_MARKERS = (
    "badjwttoken",
    "invalidprovidertoken",
    "expiredprovidertoken",
    "missingprovidertoken",
    "badcertificateenvironment",
    "badcertificate",
    "vapidpkhashmismatch",
    "mismatchsenderid",
    "senderidmismatch",
    "invalidvapid",
    "invalidjwt",
    "jwtsignature",
    "vapid",
    "unauthorized",
    "authenticationerror",
)

# The message was rejected. The subscription can still be valid.
_MESSAGE_MARKERS = (
    "badexpirationdate",
    "badcollapseid",
    "badmessageid",
    "badpriority",
    "badtopic",
    "payloadtoolarge",
    "payloadempty",
    "duplicatemessage",
    "topicdisallowed",
    "invalidpushtype",
    "missingtopic",
    "idletimeout",
)

# The endpoint will not accept pushes again.
_INVALID_MARKERS = (
    "baddevicetoken",
    "unregistered",
    "devicetokennotfortopic",
    "expiredtoken",
    "invalidregistration",
    "notregistered",
    "invalidtoken",
    "nosuchsubscription",
    "pushsubscriptionhasunsubscribed",
    "subscriptionhasunsubscribedorexpired",
    "expiredsubscription",
    "invalidsubscription",
    "endpointisnolongervalid",
)


def url_is_app_route(url: str) -> bool:
    raw = url or ""
    path, _, fragment = raw.partition("#")
    if path not in APP_PATHS:
        return False
    if fragment and path != "/admin":
        return False
    if fragment and fragment not in ADMIN_TABS:
        return False
    return True


def preference_flags(doc: dict | None) -> dict:
    """Toggle values for one device. A missing key is ON."""
    mine = doc or {}
    return {key: mine.get(key, True) is not False for key in PUSH_PREF_KEYS}


def preference_for_user_push(payload: dict) -> str:
    """Which subscription flag gates this employee-facing push.

    A missing flag is treated as ON by the query (`$ne: False`).
    """
    explicit = payload.get("_preference")
    if isinstance(explicit, str) and explicit in PUSH_PREF_KEYS:
        return explicit
    return URL_PREFERENCE.get(payload.get("url") or "", PREF_LEAVE)


def delivery_for(payload: dict) -> tuple:
    """Return (ttl_seconds, urgency).

    Live geofence alerts stay short and high urgency. Check-out reminders and
    over-break alerts are high urgency but kept for 24 hours so an offline
    phone still receives them. Everything else is normal urgency for 24 hours.
    """
    tag = str(payload.get("tag") or "")
    url = payload.get("url") or ""
    if tag.startswith("over-break-") or tag.startswith("checkout_"):
        ttl, urgency = PUSH_TTL_NORMAL, "high"
    elif tag != "kelasa-test" and url in (PUSH_URL["geofence_live"], PUSH_URL["geofence_alerts"]):
        ttl, urgency = PUSH_TTL_LIVE, "high"
    else:
        ttl, urgency = PUSH_TTL_NORMAL, "normal"
    if "_ttl" in payload:
        ttl = payload.get("_ttl")
    if payload.get("_urgency"):
        urgency = payload.get("_urgency")
    try:
        ttl = int(ttl)
    except (TypeError, ValueError):
        ttl = PUSH_TTL_NORMAL
    if ttl < 0:
        ttl = PUSH_TTL_NORMAL
    if urgency not in _URGENCY:
        urgency = "normal"
    return ttl, urgency


def public_payload(payload: dict, silent: bool) -> dict:
    """Notification JSON. Delivery hints (keys starting with _) stay on the server."""
    body = {key: value for key, value in payload.items() if not str(key).startswith("_")}
    body["silent"] = bool(silent)
    body.setdefault("icon", PUSH_ICON)
    body.setdefault("badge", PUSH_BADGE)
    return body


def _alnum(text: str) -> str:
    return "".join(ch for ch in (text or "").lower() if ch.isalnum())


def reason_text(body: str) -> str:
    raw = body or ""
    extra = ""
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        data = None
    if isinstance(data, dict):
        reason = data.get("reason") or data.get("error") or data.get("message") or ""
        if isinstance(reason, dict):
            reason = reason.get("message") or reason.get("status") or reason.get("code") or ""
            details = data.get("error") if isinstance(data.get("error"), dict) else data
            nested = details.get("details") if isinstance(details, dict) else None
            if isinstance(nested, list):
                for item in nested:
                    if isinstance(item, dict) and item.get("errorCode"):
                        reason = f"{reason} {item.get('errorCode')}"
        if not isinstance(reason, str):
            reason = str(reason)
        extra = reason
    return f"{extra} {raw}"


def _has(blob: str, markers: tuple) -> bool:
    compact = _alnum(blob)
    return any(marker in compact for marker in markers)


def is_apple_push_endpoint(endpoint: str) -> bool:
    host = (urlparse(endpoint or "").hostname or "").lower()
    return host == "web.push.apple.com" or host.endswith(".push.apple.com")


def subscription_is_dead(endpoint: str, status_code, body: str) -> bool:
    """True when this subscription should be deleted.

    404 and 410 are gone. 403 is gone unless the body is a VAPID or auth
    failure (BadJwtToken is the usual Apple case). A 400 from Apple
    (web.push.apple.com) is gone unless it is an auth error or a message-format
    error. Other 400s are dropped only when the body clearly names an invalid
    subscription. Auth and config failures are kept so a bad VAPID key cannot
    wipe every device.
    """
    if status_code is None:
        return False
    try:
        code = int(status_code)
    except (TypeError, ValueError):
        return False
    blob = reason_text(body or "")
    if blob.strip() and _has(blob, _AUTH_MARKERS):
        return False
    if code in (404, 410, 403):
        return True
    if code != 400:
        return False
    if _has(blob, _MESSAGE_MARKERS):
        return False
    if is_apple_push_endpoint(endpoint):
        return True
    return _has(blob, _INVALID_MARKERS)


def push_exception_body(exc: BaseException) -> str:
    resp = getattr(exc, "response", None)
    if resp is None:
        return str(getattr(exc, "message", "") or exc)
    text = getattr(resp, "text", None)
    if isinstance(text, str) and text.strip():
        return text
    content = getattr(resp, "content", b"") or b""
    if isinstance(content, bytes):
        return content.decode("utf-8", "replace")
    return str(content)


def log_snippet(body: str, limit: int = 180) -> str:
    text = " ".join((body or "").split())
    if not text:
        return "no body"
    if len(text) > limit:
        return text[:limit] + "…"
    return text
