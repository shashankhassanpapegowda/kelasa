import { canViewStoredPhotos } from "./photoAccess.mjs";

/** What the acknowledge dialog may show. Sub-admins get the map and no photo. */
export function photoPanel(alert, role) {
  if (!canViewStoredPhotos(role)) return { mode: "hidden" };
  if (alert?.photo_expired) return { mode: "expired" };
  if (!alert?.photo_path) return { mode: "missing" };
  return { mode: "photo", path: alert.photo_path };
}

export function mapModel(alert) {
  const source = alert || {};
  const details = source.details || {};
  const lat = source.lat ?? details.lat;
  const lng = source.lng ?? details.lng;
  const branchLat = source.branch_lat ?? details.branch_lat;
  const branchLng = source.branch_lng ?? details.branch_lng;
  const pin = lat != null && lng != null ? { lat: Number(lat), lng: Number(lng) } : null;
  const branch = branchLat != null && branchLng != null ? {
    lat: Number(branchLat),
    lng: Number(branchLng),
    radius_m: Number(source.branch_radius_m ?? details.branch_radius_m ?? 0),
    name: source.nearest_branch || details.branch_name || source.site || "",
    address: source.branch_address || details.branch_address || "",
  } : null;
  return {
    pin,
    branch,
    distance_m: source.distance_m ?? details.distance_m ?? null,
    accuracy: source.accuracy ?? details.accuracy ?? null,
    address: source.branch_address || details.branch_address || "",
    hasMap: Boolean(pin || branch),
  };
}

/** Prefer a photo that is still on file. An expired marker is the fallback. */
export function alertPhotoSource(item) {
  if (!item) return {};
  if (item.photo_path) return { ...item, photo_expired: false };
  const events = item.details?.events || [];
  const withPhoto = events.find((event) => event?.photo_path);
  if (withPhoto) return { ...item, photo_path: withPhoto.photo_path, photo_expired: false };
  if (item.photo_expired || events.some((event) => event?.photo_expired)) {
    return { ...item, photo_path: null, photo_expired: true };
  }
  return item;
}
