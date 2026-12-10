/**
 * Same storage rule as backend/punch_photos.py.
 * A clean face check is not saved as a JPEG. Anything flagged, or a punch
 * with no face check, keeps the photo.
 */

export const FACE_CLEAN_DISTANCE = 0.45;
export const FACE_MISMATCH_DISTANCE = 0.55;
export const CLEAN_CONFIDENCE = 0.8;
export const LOW_CONFIDENCE = 0.55;

const LIVE_OK = new Set(["passed", "pass", "ok", "blink", "turn"]);
const LIVE_BAD = new Set(["failed", "fail", "false", "no"]);

function num(value) {
  if (value == null || typeof value === "boolean") return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function confidenceOf(value) {
  const number = num(value);
  if (number == null) return null;
  if (number > 1 && number <= 100) return number / 100;
  return number;
}

function livenessState(face) {
  if (face.liveness_passed === true) return "passed";
  if (face.liveness_passed === false) return "failed";
  const raw = face.liveness;
  if (raw && typeof raw === "object") {
    if (raw.passed === true) return "passed";
    if (raw.passed === false) return "failed";
    return "missing";
  }
  if (raw == null) return "missing";
  const text = String(raw).trim().toLowerCase();
  if (!text) return "missing";
  if (LIVE_OK.has(text)) return "passed";
  if (LIVE_BAD.has(text)) return "failed";
  return "missing";
}

function lowLight(face) {
  if (face.low_light) return true;
  return !!(face.liveness && typeof face.liveness === "object" && face.liveness.low_light);
}

function reasonsFor(face, score, confidence, live, dim) {
  const reasons = [];
  if (face.flagged) reasons.push((face.reason || "").trim() || "flagged");
  else if (face.reason && face.needs_review) reasons.push(String(face.reason).trim());
  if (face.needs_review && !reasons.includes("needs review")) reasons.push("needs review");
  if (dim) reasons.push("low light");
  if (live === "failed") reasons.push("liveness failed");
  else if (live === "missing") reasons.push("liveness missing");
  if (score == null && confidence == null) reasons.push("no match score");
  else {
    if (score != null) {
      if (score > FACE_MISMATCH_DISTANCE) reasons.push("face mismatch");
      else if (score > FACE_CLEAN_DISTANCE) reasons.push("borderline match");
    }
    if (confidence != null) {
      if (confidence < LOW_CONFIDENCE) reasons.push("low confidence");
      else if (confidence < CLEAN_CONFIDENCE) reasons.push("borderline match");
    }
  }
  return reasons.filter((reason, index) => reason && reasons.indexOf(reason) === index);
}

export function assessFace(face) {
  const empty = {
    recorded: false,
    store_photo: true,
    verified: false,
    review: false,
    match_score: null,
    confidence: null,
    liveness: null,
    low_light: false,
    reason: null,
  };
  if (face == null) return empty;
  const score = num(face.match_score) ?? num(face.distance);
  const confidence = confidenceOf(face.confidence);
  const live = livenessState(face);
  const dim = lowLight(face);
  const reasons = reasonsFor(face, score, confidence, live, dim);
  const verified = reasons.length === 0;
  return {
    recorded: true,
    store_photo: !verified,
    verified,
    review: !verified,
    match_score: score,
    confidence,
    liveness: live === "missing" ? null : live,
    low_light: dim,
    reason: reasons.join(", ") || null,
  };
}

/** True when the JPEG should be queued and uploaded. */
export function keepPunchPhoto(face) {
  return assessFace(face).store_photo;
}

export function livenessPassed(value) {
  if (value === true) return true;
  if (typeof value === "string") return LIVE_OK.has(value.trim().toLowerCase());
  return false;
}

/** Match shown on the badge. Confidence wins; otherwise a close distance becomes a percent. */
export function matchPercent(face) {
  if (!face) return null;
  const confidence = confidenceOf(face.confidence);
  if (confidence != null && confidence >= 0 && confidence <= 1) return Math.round(confidence * 100);
  const score = num(face.match_score ?? face.matchScore);
  if (score == null || score < 0 || score > 1) return null;
  return Math.round((1 - score) * 100);
}

export function readFace(record, prefix) {
  if (!record) return null;
  return {
    verified: !!record[`${prefix}_face_verified`],
    confidence: record[`${prefix}_face_confidence`],
    match_score: record[`${prefix}_face_match_score`] ?? record[`${prefix}_face_distance`],
    liveness: record[`${prefix}_liveness`],
    low_light: !!record[`${prefix}_low_light`],
    review: !!record[`${prefix}_face_review`],
  };
}

/** Photo path, or a verified badge when the punch was clean and no file was kept. */
export function faceProof(record, prefix) {
  const face = readFace(record, prefix);
  const path = record?.[`${prefix}_photo_path`] || null;
  return {
    path,
    verified: !!(face && face.verified && !path),
    matchPercent: matchPercent(face),
    liveness: face?.liveness || null,
    live: livenessPassed(face?.liveness),
  };
}
