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


EMBEDDING_DIM = 512
# Cosine similarity of normalised ArcFace embeddings. Higher is closer.
# These cutoffs stay on the stored buffalo_sc template. A probe is compared
# with the enrolment vector already in MongoDB; nothing here rewrites it.
CLEAN_SIMILARITY = 0.45
BORDERLINE_SIMILARITY = 0.30
# A clear face in poor mobile light can still be the enrolled person.
STRONG_SIMILARITY = 0.55
STRONG_DET_SCORE = 0.75
# Past this yaw, a weak score is an angle problem rather than a match.
ANGLED_YAW = 40.0
ANGLED_SIMILARITY = 0.62


def _as_embedding(value):
    if not isinstance(value, (list, tuple)) or len(value) != EMBEDDING_DIM:
        return None
    try:
        vec = [float(x) for x in value]
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(x) for x in vec):
        return None
    norm = math.sqrt(sum(x * x for x in vec))
    if norm == 0:
        return None
    return [x / norm for x in vec]


def insightface_embedding(value):
    """Normalised 512-d InsightFace embedding, or None.

    A missing value, a legacy 128-d list, non-numeric data, or a zero vector
    is not an enrolment. Punch checks and profile responses must use this
    rather than the stored ``face_enrolled`` flag: that flag is still true
    for people who enrolled before buffalo_sc.
    """
    return _as_embedding(value)


def cosine_similarity(left, right) -> Optional[float]:
    a, b = _as_embedding(left), _as_embedding(right)
    if a is None or b is None:
        return None
    return sum(x * y for x, y in zip(a, b))


def match_similarity(observation: Optional[dict], descriptor) -> Optional[float]:
    """Best cosine against the stored template.

    One probe keeps today's score, so an existing 512-d enrolment matches
    exactly as it did before. A second probe (a lighting-corrected look at the
    same face) may lift a borderline score to a clean one. It cannot turn a
    mismatch into a match: that is how a flattering crop is stopped from
    accepting someone else.
    """
    obs = observation or {}
    if int(obs.get("face_count") or 0) != 1:
        return None
    primary = cosine_similarity(obs.get("embedding"), descriptor)
    scores = []
    if primary is not None:
        scores.append(primary)
    for extra in obs.get("alternates") or []:
        score = cosine_similarity(extra, descriptor)
        if score is not None:
            scores.append(score)
    if not scores:
        return None
    if len(scores) == 1:
        return scores[0]
    best = max(scores)
    if primary is None:
        return best
    if primary < BORDERLINE_SIMILARITY:
        return primary
    if best >= CLEAN_SIMILARITY and primary >= BORDERLINE_SIMILARITY:
        return best
    return primary


def _as_float(value) -> Optional[float]:
    number = _num(value)
    return number


def decide_observation(observation: Optional[dict], descriptor) -> dict:
    """Turn one InsightFace look at a punch into a store-or-discard decision.

    A clean result is a single clear face and a cosine similarity at or above
    CLEAN_SIMILARITY against the stored enrolment. A strong match in dim light
    is accepted. A weak match in dim light, a steep angle, or a poor detection
    is kept for a person to review. ``match_score`` is a 0–100 percent.
    ``similarity`` is the raw cosine.
    """
    obs = observation or {}
    low_light = bool(obs.get("low_light"))
    count = int(obs.get("face_count") or 0)
    similarity = match_similarity(obs, descriptor)
    percent = None if similarity is None else round(max(0.0, min(1.0, similarity)) * 100, 1)
    reasons = []
    if obs.get("unreadable"):
        reasons.append("unreadable photo")
    if count == 0:
        reasons.append("no face")
    elif count > 1:
        reasons.append("multiple faces")
    det = _as_float(obs.get("det_score")) if count == 1 else None
    strong_light = (
        similarity is not None
        and similarity >= STRONG_SIMILARITY
        and det is not None
        and det >= STRONG_DET_SCORE
    )
    if low_light and not strong_light:
        reasons.append("low light")
    if count == 1 and det is not None and det < 0.5:
        reasons.append("unclear face")
    yaw = _as_float(obs.get("yaw")) if count == 1 else None
    if yaw is not None and abs(yaw) > ANGLED_YAW and (similarity is None or similarity < ANGLED_SIMILARITY):
        reasons.append("angled face")
    if count == 1 and similarity is None:
        reasons.append("no match score")
    elif similarity is not None and similarity < CLEAN_SIMILARITY:
        reasons.append("borderline match" if similarity >= BORDERLINE_SIMILARITY else "face mismatch")
    verified = not reasons
    return {
        "recorded": True,
        "store_photo": not verified,
        "verified": verified,
        "review": not verified,
        "match_score": percent,
        "confidence": similarity,
        "similarity": similarity,
        "liveness": None,
        "low_light": low_light,
        "reason": ", ".join(reasons) or None,
        "review_status": "verified" if verified else "pending",
    }


def enrollment_problem(observation: Optional[dict]) -> Optional[str]:
    """A person-facing reason to reject an enrolment photo, or None when it is usable."""
    obs = observation or {}
    if obs.get("unreadable"):
        return "That photo could not be read. Take another selfie and try again."
    count = int(obs.get("face_count") or 0)
    if count == 0:
        return "No face found. Look straight at the camera in good light and try again."
    if count > 1:
        return "More than one face is in the photo. Only you should be in the frame."
    if obs.get("low_light"):
        return "The photo is too dark. Move somewhere brighter and try again."
    det = obs.get("det_score")
    if det is not None:
        try:
            if float(det) < 0.5:
                return "The face is not clear enough. Hold the phone steady and try again."
        except (TypeError, ValueError):
            return "The face is not clear enough. Hold the phone steady and try again."
    if _as_embedding(obs.get("embedding")) is None:
        return "Could not read a clear face. Hold the phone at eye level and try again."
    return None


def verification_fields(prefix: str, decision: dict) -> dict:
    """Attendance fields for one punch. Empty when no face check was recorded."""
    if not decision.get("recorded"):
        return {}
    similarity = decision.get("similarity")
    score = decision.get("match_score")
    fields = {
        f"{prefix}_face_distance": similarity if similarity is not None else score,
        f"{prefix}_face_match_score": score,
        f"{prefix}_face_confidence": decision.get("confidence"),
        f"{prefix}_liveness": decision.get("liveness"),
        f"{prefix}_face_verified": bool(decision.get("verified")),
        f"{prefix}_low_light": bool(decision.get("low_light")),
        f"{prefix}_face_review": bool(decision.get("review")),
        f"{prefix}_face_review_reason": decision.get("reason"),
    }
    if decision.get("review_status"):
        fields[f"{prefix}_face_review_status"] = decision["review_status"]
    return fields
