// How often a duty session posts a GPS fix.
// Moving: about every 15s once the phone has actually shifted.
// Standing still: one heartbeat every 2 minutes, so a locked phone that
// stops reporting shows up as a gap instead of a straight line.
// Thresholds line up with backend/track_quality.py.

import {
  ACCURACY_TRACK_MAX_M,
  accuracyMeters,
  haversineMeters,
  impossibleJump,
} from "./trackFilter.mjs";

export const MOVE_METERS = 30;
export const MIN_MOVING_MS = 15_000;
export const STATIONARY_MS = 120_000;

// Fresh high-accuracy watch. maximumAge 0 avoids a cached cell fix
// being mixed with the next GPS fix, which is what draws a jump.
export const LIVE_WATCH_OPTIONS = {
  enableHighAccuracy: true,
  timeout: 20000,
  maximumAge: 0,
};

function elapsedMs(last, reading, now) {
  const a = Number(last?.timestamp);
  const b = Number(reading?.timestamp);
  if (Number.isFinite(a) && Number.isFinite(b) && b >= a) return b - a;
  const at = Number(last?.at);
  if (Number.isFinite(at)) return Math.max(0, now - at);
  return 0;
}

export function decideSample(reading, lastSent, now = Date.now()) {
  const accuracy = accuracyMeters(reading);
  if (accuracy == null || accuracy > ACCURACY_TRACK_MAX_M) {
    return { action: "skip", reason: "low_accuracy" };
  }
  if (!lastSent) return { action: "send", reason: "first" };
  const dt = elapsedMs(lastSent, reading, now);
  if (impossibleJump(lastSent, reading, dt / 1000)) {
    return { action: "skip", reason: "impossible_jump" };
  }
  const slack = (accuracyMeters(lastSent) || 0) + accuracy;
  const moved = haversineMeters(lastSent, reading) - slack;
  if (moved >= MOVE_METERS && dt >= MIN_MOVING_MS) return { action: "send", reason: "moving" };
  if (dt >= STATIONARY_MS) return { action: "send", reason: "stationary" };
  return { action: "skip", reason: "throttle" };
}
