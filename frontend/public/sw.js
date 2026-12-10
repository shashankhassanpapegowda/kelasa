// Take over as soon as a new sw.js is installed. Push subscriptions belong to
// the registration, not this script, and the only Cache Storage this worker
// uses is the face-model cache below. Activating it does not pin an old JS
// bundle or touch the IndexedDB offline punch queue.
self.addEventListener("install", (event) => {
  event.waitUntil(self.skipWaiting());
});
const MODEL_CACHE = "kelasa-face-models-v2";
self.addEventListener("activate", (event) => event.waitUntil((async () => {
  for (const k of await caches.keys()) if (k.startsWith("kelasa-face-models-") && k !== MODEL_CACHE) await caches.delete(k);
  await self.clients.claim();
})()));

// Face models are large and never change, so serve them cache-first.
self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin || !url.pathname.startsWith("/models/")) return;
  event.respondWith(caches.open(MODEL_CACHE).then(async (cache) => {
    const hit = await cache.match(event.request);
    if (hit) return hit;
    const res = await fetch(event.request);
    // Never cache an HTML fallback page as model data.
    if (res.ok && !(res.headers.get("content-type") || "").includes("text/html")) cache.put(event.request, res.clone());
    return res;
  }));
});

// Full-colour notification icon and the Android status-bar badge.
// Absolute same-origin paths. nginx serves them from frontend/public with no auth.
// The fetch handler above only caches /models/, so these are never intercepted.
const PUSH_ICON = "/icons/push-icon-192.png?v=2";
const PUSH_BADGE = "/icons/push-badge-96.png?v=2";

self.addEventListener("push", (event) => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch (_) { /* plain text */ }
  const title = data.title || "Kelasa alert";
  event.waitUntil(self.registration.showNotification(title, {
    body: data.body || "",
    icon: data.icon || PUSH_ICON,
    badge: data.badge || PUSH_BADGE,
    tag: data.tag || "kelasa",
    renotify: true,
    requireInteraction: !data.silent,
    silent: !!data.silent,
    ...(data.silent ? {} : { vibrate: [200, 100, 200] }),
    data: { url: data.url || "/admin#alerts" },
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = new URL(event.notification.data?.url || "/admin", self.location.origin).href;
  event.waitUntil((async () => {
    const wins = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const w of wins) {
      if (w.url.startsWith(self.location.origin) && "focus" in w) {
        await w.focus();
        if ("navigate" in w) await w.navigate(target);
        return;
      }
    }
    if (self.clients.openWindow) await self.clients.openWindow(target);
  })());
});
