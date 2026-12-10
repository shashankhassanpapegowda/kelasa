/**
 * Whether the signed-in app should stop on the required-setup screen.
 *
 * Face enrolment and a live Kelasa push subscription are both required before
 * the dashboard or a punch. iOS Safari in a normal tab cannot subscribe until
 * the site is on the Home Screen, so that state stays blocked and explains
 * the install steps. An admin on /admin is not locked out when this browser
 * cannot do Web Push at all (unsupported, or the server has no key). Punch
 * views still show the gate. iOS-in-Safari is not that bypass: those admins
 * get the Home Screen steps.
 */

export function iosNeedsInstall({ ios, standalone } = {}) {
  return ios === true && standalone !== true;
}

export function isAdminSurface(path) {
  const value = path || "";
  return value === "/admin" || value.startsWith("/admin/");
}

export function pushIsReady(input = {}) {
  if (iosNeedsInstall(input)) return false;
  return input.permission === "granted" && input.subscribed === true;
}

export function pushStepMode(input = {}) {
  if (iosNeedsInstall(input)) return "ios";
  if (input.pushSupported === false || input.pushConfigured === false) return "unsupported";
  if (input.permission === "denied") return "denied";
  if (pushIsReady(input)) return "ready";
  return "prompt";
}

export function adminBypassesSetup(input = {}) {
  if (input.role !== "admin" || !isAdminSurface(input.path)) return false;
  if (iosNeedsInstall(input)) return false;
  if (input.pushSupported === false) return true;
  if (input.pushConfigured === false) return true;
  return false;
}

export function setupBlocksAccess(input = {}) {
  if (adminBypassesSetup(input)) return false;
  if (input.faceEnrolled !== true) return true;
  return !pushIsReady(input);
}
