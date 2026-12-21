/** Stable phone/browser id used to detect shared-device punches. */

export const DEVICE_ID_KEY = "kelasa_device_id";

const DEVICE_ID_RE = /^[A-Za-z0-9._:-]{8,80}$/;

export function isDeviceId(value) {
  return typeof value === "string" && DEVICE_ID_RE.test(value);
}

function randomId() {
  if (typeof crypto !== "undefined" && crypto.randomUUID) return crypto.randomUUID();
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (ch) => {
    const n = Math.floor(Math.random() * 16);
    return (ch === "x" ? n : ((n & 0x3) | 0x8)).toString(16);
  });
}

/**
 * Read or create the id in localStorage so two logins on the same phone
 * share one device. Returns null when storage is unavailable; punches then
 * omit the field and stay compatible with older servers.
 */
export function getDeviceId(storage) {
  const store = storage === undefined
    ? (typeof localStorage === "undefined" ? null : localStorage)
    : storage;
  if (!store || typeof store.getItem !== "function") return null;
  try {
    const existing = store.getItem(DEVICE_ID_KEY);
    if (isDeviceId(existing)) return existing;
    const created = randomId();
    store.setItem(DEVICE_ID_KEY, created);
    return created;
  } catch {
    return null;
  }
}
