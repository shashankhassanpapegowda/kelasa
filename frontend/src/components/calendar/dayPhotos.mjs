/** Slides for the employee calendar lightbox. Plain data, no markup. */

import { livenessPassed, matchPercent, readFace } from "../../lib/punchPhoto.mjs";

export const PURGED = "Photo deleted after retention period";

const finite = (value) => value != null && value !== "" && Number.isFinite(Number(value));

export function formatShotPlace({ branch, lat, lng, accuracy } = {}) {
  const bits = [];
  if (branch) bits.push(String(branch));
  if (finite(lat) && finite(lng)) bits.push(`${Number(lat).toFixed(5)}, ${Number(lng).toFixed(5)}`);
  if (finite(accuracy)) bits.push(`±${Math.round(Number(accuracy))}m`);
  return bits.join(" · ") || "Location not recorded";
}

const resumeNote = (b) => {
  if (!b?.end) return "Still on break";
  if (!b.end_photo_path && !b.end_photo_purged && b.closed_without_selfie) return "Closed automatically — no resume selfie";
  return "No resume selfie";
};

const slide = ({ id, kind, label, time, path, purged, note, place, face, breakIndex }) => {
  const stored = path || null;
  const faceVerified = !!(face && face.verified && !stored && !purged);
  return {
    id,
    kind,
    label,
    breakIndex: breakIndex || null,
    time: time || null,
    path: stored,
    purged: !!purged,
    faceVerified,
    matchPercent: faceVerified ? matchPercent(face) : null,
    liveness: faceVerified ? (face.liveness || null) : null,
    live: faceVerified ? livenessPassed(face.liveness) : false,
    note: purged ? PURGED : (faceVerified ? "" : (note || "No photo")),
    place,
  };
};

const punchFace = (session, prefix) => readFace(session, prefix);

export function dayPhotoShots(day) {
  const shots = [];
  for (const s of day?.sessions || []) {
    const breaks = Array.isArray(s.breaks) ? s.breaks : [];
    shots.push(slide({
      id: `${s.record_id}-in`,
      kind: "punch_in",
      label: "Punch in",
      time: s.check_in,
      path: s.check_in_photo_path,
      purged: !!s.photos_purged_at && !s.check_in_photo_path,
      face: punchFace(s, "check_in"),
      place: formatShotPlace({
        branch: s.check_in_branch, lat: s.check_in_lat, lng: s.check_in_lng, accuracy: s.check_in_accuracy,
      }),
    }));
    breaks.forEach((b, i) => {
      const many = breaks.length > 1;
      shots.push(slide({
        id: `${s.record_id}-break-${b.break_id || i}-start`,
        kind: "break_start",
        label: many ? `Break ${i + 1} start` : "Break start",
        breakIndex: many ? i + 1 : null,
        time: b.start,
        path: b.start_photo_path,
        purged: !!b.start_photo_purged,
        face: punchFace(b, "start"),
        place: formatShotPlace({ lat: b.start_lat, lng: b.start_lng, accuracy: b.start_accuracy }),
      }));
      shots.push(slide({
        id: `${s.record_id}-break-${b.break_id || i}-resume`,
        kind: "break_resume",
        label: many ? `Break ${i + 1} resume` : "Break resume",
        breakIndex: many ? i + 1 : null,
        time: b.end,
        path: b.end_photo_path,
        purged: !!b.end_photo_purged,
        note: resumeNote(b),
        face: punchFace(b, "end"),
        place: formatShotPlace({ lat: b.end_lat, lng: b.end_lng, accuracy: b.end_accuracy }),
      }));
    });
    shots.push(slide({
      id: `${s.record_id}-out`,
      kind: "punch_out",
      label: "Punch out",
      time: s.check_out,
      path: s.check_out_photo_path,
      purged: !!s.photos_purged_at && !s.check_out_photo_path && !!s.check_out,
      note: s.check_out ? "No photo" : "Not checked out",
      face: punchFace(s, "check_out"),
      place: formatShotPlace({
        branch: s.check_out_branch, lat: s.check_out_lat, lng: s.check_out_lng, accuracy: s.check_out_accuracy,
      }),
    }));
  }
  return shots.map((s, index) => ({ ...s, index }));
}

/** True only when a stored photo or a purged photo frame is worth opening. A clean face check has no camera. */
export function dayHasSelfies(day) {
  return dayPhotoShots(day).some((s) => s.path || s.purged);
}
