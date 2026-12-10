/**
 * Detect a newly deployed CRA build and reload once.
 *
 * Installed home-screen PWAs, especially iOS Safari standalone, keep the
 * already-running document alive across backgrounding and login. nginx does
 * not cache index.html, but the open page never asks for it again, so it
 * keeps executing the previous main.<hash>.js. On start and on resume we
 * fetch /asset-manifest.json with the HTTP cache bypassed and compare
 * files["main.js"] to the script tag that is actually running.
 *
 * A target hash is written to sessionStorage before reload, and that write
 * has to be readable again, so one version can only trigger one reload.
 * A dev server (unhashed bundle.js, or an HTML fallback for the manifest)
 * and a failed fetch never reload. An open selfie / enrolment capture is
 * left alone until the camera closes.
 */

export const CHECK_INTERVAL_MS = 45_000;
export const CAPTURE_RELOAD_DELAY_MS = 500;
export const RELOAD_GUARD_KEY = "kelasa.buildReloadTarget";

const HASHED_MAIN = /\/static\/js\/main\.[a-f0-9]{8,}\.js$/;

export function manifestRequestUrl(now) {
  return `/asset-manifest.json?kelasa=${now}`;
}

/** Pathname of a CRA production main bundle, or null for dev and other assets. */
export function hashedMainPath(value) {
  if (typeof value !== "string") return null;
  let pathname = value.trim().split("#")[0].split("?")[0];
  if (!pathname) return null;
  if (/^https?:\/\//i.test(pathname)) {
    try {
      pathname = new URL(pathname).pathname;
    } catch {
      return null;
    }
  }
  if (!pathname.startsWith("/")) pathname = `/${pathname}`;
  return HASHED_MAIN.test(pathname) ? pathname : null;
}

export function scriptSources(doc) {
  const list = doc?.scripts;
  if (!list || typeof list.length !== "number") return [];
  const sources = [];
  for (let i = 0; i < list.length; i += 1) {
    const src = typeof list[i] === "string" ? list[i] : list[i]?.src;
    if (typeof src === "string" && src) sources.push(src);
  }
  return sources;
}

export function currentMainScript(sources) {
  for (const src of sources || []) {
    const hashed = hashedMainPath(src);
    if (hashed) return hashed;
  }
  return null;
}

export function manifestMain(manifest) {
  if (!manifest || typeof manifest !== "object") return null;
  const fromFiles = hashedMainPath(manifest.files?.["main.js"]);
  if (fromFiles) return fromFiles;
  const entries = Array.isArray(manifest.entrypoints) ? manifest.entrypoints : [];
  for (const entry of entries) {
    const hashed = hashedMainPath(entry);
    if (hashed) return hashed;
  }
  return null;
}

export async function readManifestResponse(res) {
  if (!res || res.ok !== true) return null;
  const type = typeof res.headers?.get === "function" ? res.headers.get("content-type") || "" : "";
  if (type.toLowerCase().includes("text/html")) return null;
  try {
    const body = await res.json();
    if (!body || typeof body !== "object") return null;
    return body;
  } catch {
    return null;
  }
}

export async function fetchBuildManifest(url, fetchImpl = globalThis.fetch) {
  const res = await fetchImpl(url, {
    cache: "no-store",
    credentials: "same-origin",
    headers: { Accept: "application/json" },
  });
  return readManifestResponse(res);
}

export function readReloadGuard(storage) {
  if (!storage || typeof storage.getItem !== "function") return null;
  try {
    const value = storage.getItem(RELOAD_GUARD_KEY);
    return typeof value === "string" && value ? value : null;
  } catch {
    return null;
  }
}

/** Returns true only when the target can be read back. A failed write must not reload. */
export function writeReloadGuard(storage, target) {
  if (!storage || typeof storage.setItem !== "function" || !target) return false;
  try {
    storage.setItem(RELOAD_GUARD_KEY, target);
    return storage.getItem(RELOAD_GUARD_KEY) === target;
  } catch {
    return false;
  }
}

export function commitReload(storage, target, reload) {
  if (!writeReloadGuard(storage, target)) return false;
  try {
    reload();
  } catch {
    /* The guard is already stored, so a later check will not reload again. */
  }
  return true;
}

export function captureInProgress(doc) {
  if (!doc) return false;
  const root = doc.documentElement;
  if (root?.dataset?.kelasaCapture === "1") return true;
  if (typeof root?.getAttribute === "function" && root.getAttribute("data-kelasa-capture") === "1") return true;
  if (typeof doc.querySelector === "function" && doc.querySelector("[data-testid='selfie-modal']")) return true;
  if (typeof doc.querySelectorAll !== "function") return false;
  for (const video of doc.querySelectorAll("video")) {
    const tracks = video?.srcObject?.getTracks?.() || [];
    for (const track of tracks) {
      if (track?.kind === "video" && track.readyState === "live") return true;
    }
  }
  return false;
}

export function shouldCheck({
  now,
  lastCheckAt = null,
  online = true,
  inFlight = false,
  intervalMs = CHECK_INTERVAL_MS,
  force = false,
}) {
  if (online === false) return { ok: false, reason: "offline" };
  if (inFlight) return { ok: false, reason: "in-flight" };
  if (!force && lastCheckAt != null && now - lastCheckAt < intervalMs) {
    return { ok: false, reason: "throttled" };
  }
  return { ok: true, reason: "due" };
}

export function decideUpdate({ current, remote, guard, capturing }) {
  if (!current || !remote) return { action: "skip", reason: "not-production" };
  if (current === remote) return { action: "skip", reason: "current" };
  if (guard === remote) return { action: "skip", reason: "already-reloaded" };
  if (capturing) return { action: "defer", reason: "capture", target: remote };
  return { action: "reload", reason: "newer", target: remote };
}

export function createBuildUpdateController(deps) {
  const intervalMs = deps.intervalMs ?? CHECK_INTERVAL_MS;
  const captureReloadDelayMs = deps.captureReloadDelayMs ?? CAPTURE_RELOAD_DELAY_MS;
  const schedule = deps.schedule || ((fn, ms) => setTimeout(fn, ms));
  const cancelSchedule = deps.cancelSchedule || ((id) => clearTimeout(id));

  let lastCheckAt = null;
  let inFlight = false;
  let pendingTarget = null;
  let reloading = false;
  let rerun = false;
  let captureTimer = null;

  function scheduleReloadIfIdle() {
    if (reloading || captureTimer != null) return null;
    if (!pendingTarget && !inFlight) return null;
    let ran = false;
    const callback = () => {
      ran = true;
      captureTimer = null;
      if (reloading || deps.getCapturing() === true) return null;
      return check({ force: true });
    };
    const scheduled = schedule(callback, captureReloadDelayMs);
    captureTimer = ran ? null : scheduled;
    return scheduled;
  }

  function notifyCapture(active) {
    if (captureTimer != null) {
      cancelSchedule(captureTimer);
      captureTimer = null;
    }
    if (active) return null;
    return scheduleReloadIfIdle();
  }

  async function check(opts = {}) {
    const depth = opts.depth || 0;
    if (reloading || depth > 3) return { checked: false, reason: reloading ? "reloading" : "depth" };

    const now = deps.now();
    const gate = shouldCheck({
      now,
      lastCheckAt,
      online: deps.getOnline() !== false,
      inFlight,
      intervalMs,
      force: opts.force === true,
    });
    if (!gate.ok) {
      if (opts.force && gate.reason === "in-flight") rerun = true;
      return { checked: false, reason: gate.reason };
    }

    lastCheckAt = now;
    inFlight = true;
    // Remember a capture that was open when this check started. The manifest
    // response can arrive after the person confirms, and reloading in that
    // same turn would drop the request that is still finishing.
    const capturingAtStart = deps.getCapturing() === true;
    let decision = { action: "skip", reason: "fetch-error" };
    try {
      const manifest = await deps.fetchManifest(manifestRequestUrl(now));
      decision = decideUpdate({
        current: currentMainScript(deps.getScripts()),
        remote: manifestMain(manifest),
        guard: readReloadGuard(deps.storage),
        capturing: capturingAtStart || deps.getCapturing() === true,
      });
      if (decision.action === "defer") {
        pendingTarget = decision.target;
      } else if (decision.action === "reload") {
        pendingTarget = null;
        if (commitReload(deps.storage, decision.target, deps.reload)) {
          reloading = true;
        } else {
          decision = { action: "skip", reason: "guard-unavailable", target: decision.target };
        }
      } else if (decision.reason !== "fetch-error") {
        pendingTarget = null;
      }
    } catch {
      decision = { action: "skip", reason: "fetch-error" };
    }

    if (deps.updateServiceWorker) {
      try {
        const updating = deps.updateServiceWorker();
        if (updating && typeof updating.then === "function") {
          if (reloading) updating.catch(() => {});
          else await updating;
        }
      } catch {
        /* A failed worker update must not block or reload the page. */
      }
    }

    inFlight = false;
    const again = rerun;
    rerun = false;
    if (!reloading && again) return check({ force: true, depth: depth + 1 });
    if (!reloading && decision.action === "defer" && deps.getCapturing() !== true) {
      scheduleReloadIfIdle();
    }
    return { checked: true, checkedAt: now, ...decision };
  }

  return { check, notifyCapture };
}

export function startBuildUpdateWatcher(deps = {}) {
  const win = deps.window || (typeof window !== "undefined" ? window : null);
  const doc = deps.document || (typeof document !== "undefined" ? document : null);
  if (!win || !doc) return () => {};

  let storage = deps.storage;
  if (storage === undefined) {
    try {
      storage = win.sessionStorage;
    } catch {
      storage = null;
    }
  }

  const controller = deps.controller || createBuildUpdateController({
    storage,
    now: deps.now || (() => Date.now()),
    intervalMs: deps.intervalMs,
    captureReloadDelayMs: deps.captureReloadDelayMs,
    schedule: deps.schedule,
    cancelSchedule: deps.cancelSchedule,
    getOnline: deps.getOnline || (() => win.navigator?.onLine !== false),
    getCapturing: deps.getCapturing || (() => captureInProgress(doc)),
    getScripts: deps.getScripts || (() => scriptSources(doc)),
    fetchManifest: deps.fetchManifest || ((url) => fetchBuildManifest(url, deps.fetch || win.fetch?.bind(win))),
    reload: deps.reload || (() => win.location.reload()),
    updateServiceWorker: deps.updateServiceWorker,
  });

  const onVisibility = () => {
    if (doc.visibilityState === "visible") return controller.check();
    return null;
  };
  const onFocus = () => controller.check();
  const onPageShow = () => controller.check();
  const onCapture = (event) => controller.notifyCapture(event?.detail?.active === true);

  doc.addEventListener("visibilitychange", onVisibility);
  win.addEventListener("focus", onFocus);
  win.addEventListener("pageshow", onPageShow);
  win.addEventListener("kelasa-capture", onCapture);
  const ready = controller.check().catch(() => ({ checked: false, reason: "fetch-error" }));

  const stop = () => {
    doc.removeEventListener("visibilitychange", onVisibility);
    win.removeEventListener("focus", onFocus);
    win.removeEventListener("pageshow", onPageShow);
    win.removeEventListener("kelasa-capture", onCapture);
  };
  stop.ready = ready;
  return stop;
}
