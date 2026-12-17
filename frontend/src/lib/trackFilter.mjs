// Field-track filter shared by the route map and the live map.
// Raw pings stay in the database. This only chooses what to draw.
// Keep the thresholds aligned with backend/track_quality.py.

export const ACCURACY_HARD_DROP_M = 500;
export const ACCURACY_TRACK_MAX_M = 50;
export const MAX_SPEED_MPS = 45;
export const GAP_SECONDS = 300;
export const SPIKE_MAX_SPAN_M = 80;
export const SPIKE_MIN_EXTRA_M = 60;
export const SPIKE_MAX_SECONDS = 180;
export const MAX_SMOOTH_M = 12;

const ANCHORS = new Set(["check_in", "check_out"]);
const EARTH_M = 6371000;

export function haversineMeters(a, b) {
  const rad = (d) => (d * Math.PI) / 180;
  const lat1 = rad(Number(a.lat));
  const lat2 = rad(Number(b.lat));
  const dlat = lat2 - lat1;
  const dlng = rad(Number(b.lng) - Number(a.lng));
  const h = Math.sin(dlat / 2) ** 2 + Math.cos(lat1) * Math.cos(lat2) * Math.sin(dlng / 2) ** 2;
  return 2 * EARTH_M * Math.asin(Math.min(1, Math.sqrt(Math.max(0, h))));
}

export function accuracyMeters(point) {
  const raw = point?.accuracy;
  if (raw == null || raw === "") return null;
  const value = Number(raw);
  if (!Number.isFinite(value) || value < 0) return null;
  return value;
}

export function pointTimeMs(point) {
  const raw = point?.timestamp;
  if (typeof raw === "number" && Number.isFinite(raw)) return raw;
  if (typeof raw !== "string" || !raw) return null;
  const parsed = Date.parse(raw);
  return Number.isFinite(parsed) ? parsed : null;
}

export function secondsBetween(a, b) {
  const ta = pointTimeMs(a);
  const tb = pointTimeMs(b);
  if (ta == null || tb == null) return null;
  return (tb - ta) / 1000;
}

export function isAnchor(point) {
  return ANCHORS.has(point?.source);
}

function validCoord(point) {
  const lat = Number(point?.lat);
  const lng = Number(point?.lng);
  return Number.isFinite(lat) && Number.isFinite(lng) && Math.abs(lat) <= 90 && Math.abs(lng) <= 180;
}

export function isCoarse(point) {
  const acc = accuracyMeters(point);
  return acc != null && acc > ACCURACY_TRACK_MAX_M;
}

export function impossibleJump(prev, point, dtSeconds = null, { honorAnchor = true } = {}) {
  if (!prev || !point) return false;
  if (honorAnchor && isAnchor(point)) return false;
  let dt = dtSeconds == null ? secondsBetween(prev, point) : dtSeconds;
  if (dt == null) return false;
  if (dt < 1) dt = 1;
  const excess = haversineMeters(prev, point) - ((accuracyMeters(prev) || 0) + (accuracyMeters(point) || 0));
  return excess > 0 && excess / dt > MAX_SPEED_MPS;
}

function isSpike(a, b, c) {
  if (isAnchor(b)) return false;
  const dt = secondsBetween(a, c);
  if (dt == null || dt < 0 || dt > SPIKE_MAX_SECONDS) return false;
  const ac = haversineMeters(a, c);
  if (ac > SPIKE_MAX_SPAN_M) return false;
  const extra = haversineMeters(a, b) + haversineMeters(b, c) - ac;
  return extra >= SPIKE_MIN_EXTRA_M;
}

function dropSpikes(points) {
  let current = points;
  for (let pass = 0; pass < 3; pass += 1) {
    if (current.length < 3) return current;
    const next = [current[0]];
    for (let i = 1; i < current.length - 1; i += 1) {
      if (isSpike(next[next.length - 1], current[i], current[i + 1])) continue;
      next.push(current[i]);
    }
    next.push(current[current.length - 1]);
    if (next.length === current.length) return next;
    current = next;
  }
  return current;
}

function capMove(raw, target, limit) {
  const dist = haversineMeters(raw, target);
  if (dist <= limit || dist === 0) return { lat: target.lat, lng: target.lng };
  const scale = limit / dist;
  return {
    lat: raw.lat + (target.lat - raw.lat) * scale,
    lng: raw.lng + (target.lng - raw.lng) * scale,
  };
}

function smoothSegment(points) {
  const out = points.map((p) => ({ lat: p.lat, lng: p.lng }));
  if (points.length < 3) return out;
  for (let i = 1; i < points.length - 1; i += 1) {
    const window = points.slice(i - 1, i + 2);
    const weights = window.map((p) => {
      let acc = accuracyMeters(p);
      if (acc == null || acc <= 0) acc = 15;
      return 1 / Math.max(acc, 5) ** 2;
    });
    const total = weights.reduce((sum, w) => sum + w, 0) || 1;
    const lat = window.reduce((sum, p, idx) => sum + p.lat * weights[idx], 0) / total;
    const lng = window.reduce((sum, p, idx) => sum + p.lng * weights[idx], 0) / total;
    out[i] = capMove(points[i], { lat, lng }, MAX_SMOOTH_M);
  }
  return out;
}

function ordered(pings) {
  const rows = (pings || []).filter((p) => p && typeof p === "object");
  if (rows.length && rows.every((p) => pointTimeMs(p) != null)) {
    return [...rows].sort((a, b) => pointTimeMs(a) - pointTimeMs(b));
  }
  return [...rows];
}

export function cleanTrack(pings) {
  const source = ordered(pings);
  const precise = [];
  for (const point of source) {
    if (!validCoord(point)) continue;
    if (isAnchor(point) || !isCoarse(point)) precise.push(point);
  }
  const paced = [];
  for (const point of precise) {
    const prev = paced[paced.length - 1];
    if (prev && impossibleJump(prev, point)) continue;
    paced.push(point);
  }
  const kept = dropSpikes(paced);
  const points = kept.map((point, i) => {
    if (i === 0) return { ...point, gapBefore: false, gapSeconds: 0 };
    const dt = secondsBetween(kept[i - 1], point);
    const jump = impossibleJump(kept[i - 1], point, null, { honorAnchor: false });
    const gap = jump || (dt != null && dt >= GAP_SECONDS);
    return { ...point, gapBefore: gap, gapSeconds: dt || 0 };
  });
  const smoothed = [];
  let start = 0;
  points.forEach((point, i) => {
    if (i > 0 && point.gapBefore) {
      smoothed.push(...smoothSegment(points.slice(start, i)));
      start = i;
    }
  });
  smoothed.push(...smoothSegment(points.slice(start)));
  return { points, smoothed, hidden: source.length - points.length };
}

/** Solid runs and dashed gap connectors, both in [lat, lng] pairs. */
export function trackRuns(cleaned) {
  const runs = [];
  const gaps = [];
  let run = [];
  cleaned.points.forEach((point, i) => {
    const coord = [cleaned.smoothed[i].lat, cleaned.smoothed[i].lng];
    if (point.gapBefore) {
      if (run.length) runs.push(run);
      run = [];
      if (i > 0) {
        gaps.push({
          positions: [
            [cleaned.smoothed[i - 1].lat, cleaned.smoothed[i - 1].lng],
            coord,
          ],
          seconds: point.gapSeconds,
        });
      }
    }
    run.push(coord);
  });
  if (run.length) runs.push(run);
  return { runs, gaps };
}

export function displayAccuracy(meters) {
  const value = Number(meters);
  if (!Number.isFinite(value) || value <= 0) return null;
  return Math.min(value, 250);
}
