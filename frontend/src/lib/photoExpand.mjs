import { canViewStoredPhotos, isRestrictedPhotoPath } from "./photoAccess.mjs";

/** A stored profile or punch photo opens full size only for the super admin. */
export function canExpandStoredPhoto(role, path, expandable = true) {
  if (expandable === false || !path) return false;
  return canViewStoredPhotos(role) && isRestrictedPhotoPath(path);
}

export function lightboxCopy({ title, caption, alt } = {}) {
  const heading = (title || alt || "").trim();
  const detail = (caption || "").trim();
  return {
    title: heading,
    caption: detail && detail !== heading ? detail : "",
  };
}
