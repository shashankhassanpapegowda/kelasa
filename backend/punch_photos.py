"""Decide whether a punch selfie is written to disk.

A clean face check — good match, liveness passed, not low-light, not flagged,
not waiting for a person to review — is stored as verification metadata only.
The JPEG is not uploaded. A borderline match, failed liveness, low light, an
explicit flag, or a check that still needs a person to look at it keeps the
JPEG, the same way every punch did before.

A punch with no face check at all still keeps the JPEG. That is the current
selfie-only path and the fallback when nothing was verified.

Enrolment photos are not decided here. The calendar-month purge still deletes
only the JPEG paths this module chooses to store, plus older photos already
on disk.
"""

from __future__ import annotations

import math
from typing import Optional

# Face-api distance: lower is closer. At or under CLEAN is a confident match.
# Between CLEAN and MISMATCH is a borderline match a person should see.
FACE_CLEAN_DISTANCE = 0.45
FACE_MISMATCH_DISTANCE = 0.55
# Confidence is 0..1, higher is better. 80% and above is a clean match.
CLEAN_CONFIDENCE = 0.80
LOW_CONFIDENCE = 0.55

_LIVE_OK = {"passed", "pass", "ok", "blink", "turn"}
_LIVE_BAD = {"failed", "fail", "false", "no"}

KIND_PREFIX = {
    "checkin": "check_in",
    "checkout": "check_out",
    "break_start": "start",
    "break_end": "end",
}


def face_payload(face) -> Optional[dict]:
    """Normalise a FaceCheck model or a plain dict. None means no face check."""
    if face is None:
        return None
    if hasattr(face, "model_dump"):
        return face.model_dump()
    if isinstance(face, dict):
        return dict(face)
    return None


def _num(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _confidence(value):
    """0..1. A value from 1 to 100 is treated as a percentage."""
    number = _num(value)
    if number is None:
        return None
    if 1 < number <= 100:
        return number / 100
    return number


def _liveness_state(face: dict) -> str:
    """'passed', 'failed', or 'missing'."""
    if face.get("liveness_passed") is True:
        return "passed"
    if face.get("liveness_passed") is False:
        return "failed"
    raw = face.get("liveness")
    if isinstance(raw, dict):
        if raw.get("passed") is True:
            return "passed"
        if raw.get("passed") is False:
            return "failed"
        return "missing"
    if raw is None:
        return "missing"
    text = str(raw).strip().lower()
    if not text:
        return "missing"
    if text in _LIVE_OK:
        return "passed"
    if text in _LIVE_BAD:
        return "failed"
    return "missing"


def _low_light(face: dict) -> bool:
    if face.get("low_light"):
        return True
    raw = face.get("liveness")
    return bool(isinstance(raw, dict) and raw.get("low_light"))


def _reasons(face: dict, score, confidence: Optional[float], live: str, low_light: bool) -> list:
    reasons = []
    if face.get("flagged"):
        reasons.append((face.get("reason") or "").strip() or "flagged")
    elif face.get("reason") and face.get("needs_review"):
        reasons.append(str(face.get("reason")).strip())
    if face.get("needs_review") and "needs review" not in reasons:
        reasons.append("needs review")
    if low_light:
        reasons.append("low light")
    if live == "failed":
        reasons.append("liveness failed")
    elif live == "missing":
        reasons.append("liveness missing")
    if score is None and confidence is None:
        reasons.append("no match score")
    else:
        if score is not None:
            if score > FACE_MISMATCH_DISTANCE:
                reasons.append("face mismatch")
            elif score > FACE_CLEAN_DISTANCE:
                reasons.append("borderline match")
        if confidence is not None:
            if confidence < LOW_CONFIDENCE:
                reasons.append("low confidence")
            elif confidence < CLEAN_CONFIDENCE:
                reasons.append("borderline match")
    seen = []
    for reason in reasons:
        if reason and reason not in seen:
            seen.append(reason)
    return seen


def assess_face(face) -> dict:
    """Return the storage decision and the metadata worth keeping.

    ``recorded`` is false when the punch carried no face check. Those punches
    still store the JPEG and do not pretend the face was verified.
    """
    payload = face_payload(face)
    empty = {
        "recorded": False,
        "store_photo": True,
        "verified": False,
        "review": False,
        "match_score": None,
        "confidence": None,
        "liveness": None,
        "low_light": False,
        "reason": None,
    }
    if payload is None:
        return empty
    score = _num(payload.get("match_score"))
    if score is None:
        score = _num(payload.get("distance"))
    confidence = _confidence(payload.get("confidence"))
    live = _liveness_state(payload)
    low_light = _low_light(payload)
    reasons = _reasons(payload, score, confidence, live, low_light)
    verified = not reasons
    return {
        "recorded": True,
        "store_photo": not verified,
        "verified": verified,
        "review": not verified,
        "match_score": score,
        "confidence": confidence,
        "liveness": None if live == "missing" else live,
        "low_light": low_light,
        "reason": ", ".join(reasons) or None,
    }


def verification_fields(prefix: str, decision: dict) -> dict:
    """Attendance fields for one punch. Empty when no face check was recorded."""
    if not decision.get("recorded"):
        return {}
    return {
        f"{prefix}_face_distance": decision.get("match_score"),
        f"{prefix}_face_match_score": decision.get("match_score"),
        f"{prefix}_face_confidence": decision.get("confidence"),
        f"{prefix}_liveness": decision.get("liveness"),
        f"{prefix}_face_verified": bool(decision.get("verified")),
        f"{prefix}_low_light": bool(decision.get("low_light")),
        f"{prefix}_face_review": bool(decision.get("review")),
        f"{prefix}_face_review_reason": decision.get("reason"),
    }
