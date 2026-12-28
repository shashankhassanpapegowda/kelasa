/** Stored profile and punch photos are visible to the super admin only. */

export const RESTRICTED_PHOTO_KINDS = new Set([
  "avatars",
  "enrollment",
  "checkin",
  "checkout",
  "break_start",
  "break_end",
  "visit",
  "ooo",
  "flagged",
  "faces",
]);

export function canViewStoredPhotos(role) {
  return role === "admin";
}

export function photoKind(path) {
  if (!path || typeof path !== "string" || path.includes("..")) return "";
  const parts = path.split("/").filter(Boolean);
  if (parts.length < 2) return "";
  return parts[0] === "gtg-attendance" ? parts[1] : parts[0];
}

export function isRestrictedPhotoPath(path) {
  return RESTRICTED_PHOTO_KINDS.has(photoKind(path));
}

/** Hide the file, and do not fetch it, unless this signed-in person is a super admin. */
export function storedPhotoHidden(role, path) {
  if (!isRestrictedPhotoPath(path)) return false;
  return !canViewStoredPhotos(role);
}
