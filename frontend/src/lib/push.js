import { api } from "@/lib/api";

const DISMISS_KEY = "kelasa.pushPrompt.dismissedAt";
const DISMISS_MS = 7 * 24 * 60 * 60 * 1000;

const toBytes = (v) => {
  const pad = "=".repeat((4 - (v.length % 4)) % 4);
  const raw = atob((v + pad).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from([...raw].map((c) => c.charCodeAt(0)));
};

export const pushSupported = () =>
  "serviceWorker" in navigator && "PushManager" in window && "Notification" in window && window.isSecureContext;

export const isIOS = () => /iphone|ipad|ipod/i.test(navigator.userAgent);

export const isStandalone = () =>
  window.matchMedia?.("(display-mode: standalone)").matches || window.navigator.standalone === true;

// iPhone only delivers web push from a Home Screen app. navigator.standalone is
// false in Safari itself, including when display-mode has not flipped yet.
export const iosNeedsHomeScreen = () => isIOS() && window.navigator.standalone !== true;

export function pushPromptDismissed(now = Date.now()) {
  try {
    const at = Number(localStorage.getItem(DISMISS_KEY));
    return Number.isFinite(at) && now - at < DISMISS_MS;
  } catch {
    return false;
  }
}

export function dismissPushPrompt() {
  try { localStorage.setItem(DISMISS_KEY, String(Date.now())); } catch { /* private mode */ }
}

export async function registerServiceWorker() {
  if (typeof navigator === "undefined" || !("serviceWorker" in navigator)) return null;
  try {
    const reg = await navigator.serviceWorker.register("/sw.js", { scope: "/" });
    await navigator.serviceWorker.ready;
    return reg;
  } catch {
    return null;
  }
}

// Ask the browser to revalidate /sw.js. The new worker activates itself
// (skipWaiting + clients.claim). This does not unsubscribe push or clear caches.
export async function updateServiceWorker() {
  if (typeof navigator === "undefined" || !("serviceWorker" in navigator)) return null;
  try {
    let reg = await navigator.serviceWorker.getRegistration("/");
    if (!reg) reg = await registerServiceWorker();
    if (!reg || typeof reg.update !== "function") return reg;
    await reg.update();
    return reg;
  } catch {
    return null;
  }
}

export async function currentSubscription() {
  if (!pushSupported()) return null;
  const reg = await navigator.serviceWorker.getRegistration("/");
  return reg ? reg.pushManager.getSubscription() : null;
}

let syncInFlight = null;

async function syncPushSubscriptionNow() {
  const reg = await registerServiceWorker();
  if (!reg) return null;
  let sub = await reg.pushManager.getSubscription();
  if (sub) {
    try {
      const { data } = await api.get("/push/status", { params: { endpoint: sub.endpoint } });
      if (data.this_device) return sub;
    } catch { /* the post below re-saves this endpoint */ }
    try { await api.post("/push/subscribe", sub.toJSON()); } catch { return sub; }
    return sub;
  }
  try {
    const { data } = await api.get("/push/public-key");
    if (!data?.public_key) return null;
    sub = await reg.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: toBytes(data.public_key),
    });
    await api.post("/push/subscribe", sub.toJSON());
    return sub;
  } catch {
    return null;
  }
}

// Permission already granted: make sure this browser's subscription is the one
// the server has, without asking the person again. Concurrent callers share one run.
export function syncPushSubscription() {
  if (typeof window === "undefined" || !pushSupported() || Notification.permission !== "granted") {
    return Promise.resolve(null);
  }
  if (!syncInFlight) {
    syncInFlight = syncPushSubscriptionNow().finally(() => { syncInFlight = null; });
  }
  return syncInFlight;
}

export async function enablePush() {
  const permission = await Notification.requestPermission();
  if (permission !== "granted") throw new Error("Notifications are blocked. Allow them in your browser settings.");
  const reg = await registerServiceWorker();
  if (!reg) throw new Error("Couldn't register the notification service on this device.");
  const old = await reg.pushManager.getSubscription();
  if (old) await old.unsubscribe();
  const { data } = await api.get("/push/public-key");
  const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: toBytes(data.public_key) });
  await api.post("/push/subscribe", sub.toJSON());
  return sub;
}

export async function updateDevice(settings) {
  const sub = await currentSubscription();
  if (!sub) throw new Error("This phone isn't subscribed");
  await api.patch("/push/subscribe", { endpoint: sub.endpoint, ...settings });
}

export async function disablePush() {
  const sub = await currentSubscription();
  if (!sub) return;
  await api.delete("/push/subscribe", { params: { endpoint: sub.endpoint } }).catch(() => {});
  await sub.unsubscribe();
}
