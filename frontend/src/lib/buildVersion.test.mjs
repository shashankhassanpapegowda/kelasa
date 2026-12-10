import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import {
  CAPTURE_RELOAD_DELAY_MS,
  CHECK_INTERVAL_MS,
  RELOAD_GUARD_KEY,
  captureInProgress,
  commitReload,
  createBuildUpdateController,
  currentMainScript,
  decideUpdate,
  fetchBuildManifest,
  hashedMainPath,
  manifestMain,
  manifestRequestUrl,
  readManifestResponse,
  shouldCheck,
  startBuildUpdateWatcher,
  writeReloadGuard,
} from "./buildVersion.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const read = (rel) => readFileSync(join(here, rel), "utf8");

const OLD = "/static/js/main.aaaaaaaa.js";
const NEXT = "/static/js/main.bbbbbbbb.js";
const NEWER = "/static/js/main.cccccccc.js";

function memoryStorage(initial = {}) {
  const data = { ...initial };
  return {
    getItem: (key) => (Object.prototype.hasOwnProperty.call(data, key) ? data[key] : null),
    setItem: (key, value) => {
      data[key] = String(value);
    },
  };
}

function manifestFor(main) {
  return { files: { "main.js": main }, entrypoints: [main.slice(1)] };
}

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function setupController(overrides = {}) {
  const fetches = [];
  const reloads = [];
  const swUpdates = [];
  const timers = [];
  let online = true;
  let capturing = false;
  let scripts = [`https://kelasa.example${OLD}`];
  let manifest = manifestFor(OLD);
  let failFetch = null;
  let clock = 1_000_000;
  const storage = overrides.storage || memoryStorage();
  let swError = null;

  const controller = createBuildUpdateController({
    storage,
    now: () => clock,
    getOnline: () => online,
    getCapturing: () => capturing,
    getScripts: () => scripts,
    fetchManifest: async (url) => {
      fetches.push(url);
      if (failFetch) throw failFetch;
      return manifest;
    },
    reload: () => reloads.push(clock),
    updateServiceWorker: async () => {
      swUpdates.push(clock);
      if (swError) throw swError;
    },
    schedule: (fn, ms) => {
      const id = timers.length + 1;
      timers.push({ id, fn, ms, cancelled: false });
      return id;
    },
    cancelSchedule: (id) => {
      const timer = timers.find((item) => item.id === id);
      if (timer) timer.cancelled = true;
    },
    ...overrides.deps,
  });

  return {
    controller,
    fetches,
    reloads,
    swUpdates,
    timers,
    storage,
    async fireTimer(index = 0) {
      const timer = timers[index];
      assert.ok(timer, "expected a scheduled reload");
      assert.equal(timer.cancelled, false);
      await timer.fn();
    },
    set online(value) { online = value; },
    set capturing(value) { capturing = value; },
    set scripts(value) { scripts = value; },
    set manifest(value) { manifest = value; },
    set failFetch(value) { failFetch = value; },
    set clock(value) { clock = value; },
    set swError(value) { swError = value; },
    get clock() { return clock; },
  };
}

test("a hashed production main bundle is recognised and a dev bundle is not", () => {
  assert.equal(CHECK_INTERVAL_MS >= 30_000 && CHECK_INTERVAL_MS <= 60_000, true);
  assert.equal(hashedMainPath(OLD), OLD);
  assert.equal(hashedMainPath(`https://kelasa.example${OLD}?kelasa=1`), OLD);
  assert.equal(hashedMainPath(`static/js/main.aaaaaaaa.js#boot`), OLD);
  assert.equal(hashedMainPath("/static/js/bundle.js"), null);
  assert.equal(hashedMainPath("/static/js/main.abc.js"), null);
  assert.equal(hashedMainPath("/static/js/2.aaaaaaaa.chunk.js"), null);
  assert.equal(hashedMainPath("/static/js/runtime-main.aaaaaaaa.js"), null);
  assert.equal(currentMainScript(["/static/js/2.aaaaaaaa.js", `https://host${OLD}`]), OLD);
  assert.equal(currentMainScript(["/static/js/bundle.js"]), null);
});

test("manifest files['main.js'] is the deployed bundle, with entrypoints as a fallback", () => {
  assert.equal(manifestMain(manifestFor(NEXT)), NEXT);
  assert.equal(manifestMain({ files: { "main.js": "/static/js/bundle.js" } }), null);
  assert.equal(manifestMain({ files: {}, entrypoints: ["static/css/main.aaaaaaaa.css", NEXT.slice(1)] }), NEXT);
  assert.equal(manifestMain(null), null);
  assert.equal(manifestMain({ files: { "main.css": "/static/css/main.aaaaaaaa.css" } }), null);
});

test("the manifest request bypasses the HTTP cache and ignores HTML or a bad body", async () => {
  const now = 1700000000000;
  assert.equal(manifestRequestUrl(now), `/asset-manifest.json?kelasa=${now}`);

  const calls = [];
  const body = manifestFor(NEXT);
  const manifest = await fetchBuildManifest(manifestRequestUrl(now), async (url, options) => {
    calls.push({ url, options });
    return {
      ok: true,
      headers: { get: (name) => (name === "content-type" ? "application/json" : null) },
      json: async () => body,
    };
  });
  assert.equal(calls[0].url, manifestRequestUrl(now));
  assert.equal(calls[0].options.cache, "no-store");
  assert.equal(manifest.files["main.js"], NEXT);

  const html = await readManifestResponse({
    ok: true,
    headers: { get: () => "text/html; charset=utf-8" },
    json: async () => ({ files: { "main.js": NEXT } }),
  });
  assert.equal(html, null);
  assert.equal(await readManifestResponse({ ok: false, headers: { get: () => "application/json" } }), null);
  assert.equal(await readManifestResponse({
    ok: true,
    headers: { get: () => "application/json" },
    json: async () => { throw new Error("not json"); },
  }), null);
});

test("decides to reload only for a different production hash", () => {
  assert.deepEqual(decideUpdate({ current: OLD, remote: NEXT, guard: null, capturing: false }), {
    action: "reload",
    reason: "newer",
    target: NEXT,
  });
  assert.equal(decideUpdate({ current: OLD, remote: OLD, guard: null, capturing: false }).reason, "current");
  assert.equal(decideUpdate({ current: null, remote: NEXT, guard: null, capturing: false }).reason, "not-production");
  assert.equal(decideUpdate({ current: OLD, remote: null, guard: null, capturing: false }).reason, "not-production");
  assert.equal(decideUpdate({ current: OLD, remote: NEXT, guard: NEXT, capturing: false }).reason, "already-reloaded");
  assert.equal(decideUpdate({ current: OLD, remote: NEXT, guard: null, capturing: true }).reason, "capture");
});

test("a newer build reloads once, and the same target never reloads again", async () => {
  const env = setupController();
  env.manifest = manifestFor(NEXT);
  const first = await env.controller.check();
  assert.equal(first.action, "reload");
  assert.equal(first.target, NEXT);
  assert.deepEqual(env.reloads, [env.clock]);
  assert.equal(env.storage.getItem(RELOAD_GUARD_KEY), NEXT);
  assert.equal(env.fetches.length, 1);
  assert.match(env.fetches[0], /^\/asset-manifest\.json\?kelasa=/);

  env.clock += CHECK_INTERVAL_MS;
  const second = await env.controller.check();
  assert.equal(second.reason, "reloading");
  assert.equal(env.reloads.length, 1);

  // The reloaded document is a new controller. If it is still on the old
  // bundle, the stored target blocks another reload. A later build may reload.
  const again = setupController({ storage: env.storage });
  again.manifest = manifestFor(NEXT);
  again.clock = env.clock + CHECK_INTERVAL_MS;
  const guarded = await again.controller.check();
  assert.equal(guarded.reason, "already-reloaded");
  assert.equal(again.reloads.length, 0);

  again.manifest = manifestFor(NEWER);
  again.clock += CHECK_INTERVAL_MS;
  const third = await again.controller.check();
  assert.equal(third.action, "reload");
  assert.equal(third.target, NEWER);
  assert.equal(again.reloads.length, 1);
  assert.equal(again.storage.getItem(RELOAD_GUARD_KEY), NEWER);
});

test("the same loaded bundle does not reload, including absolute and query-string forms", async () => {
  const env = setupController();
  env.scripts = [`https://kelasa.example${OLD}?v=1`];
  env.manifest = { files: { "main.js": `static/js/main.aaaaaaaa.js` } };
  const result = await env.controller.check();
  assert.equal(result.reason, "current");
  assert.equal(env.reloads.length, 0);
  assert.equal(env.swUpdates.length, 1);
});

test("local dev, a missing manifest, and a fetch error do not reload", async () => {
  const dev = setupController();
  dev.scripts = ["/static/js/bundle.js"];
  dev.manifest = { files: { "main.js": "/static/js/bundle.js" } };
  const devResult = await dev.controller.check();
  assert.equal(devResult.reason, "not-production");
  assert.equal(dev.reloads.length, 0);
  assert.equal(dev.swUpdates.length, 1);

  const missing = setupController();
  missing.manifest = null;
  const missingResult = await missing.controller.check();
  assert.equal(missingResult.reason, "not-production");
  assert.equal(missing.reloads.length, 0);

  const broken = setupController();
  broken.failFetch = new Error("network");
  broken.manifest = manifestFor(NEXT);
  const brokenResult = await broken.controller.check();
  assert.equal(brokenResult.reason, "fetch-error");
  assert.equal(broken.reloads.length, 0);
  assert.equal(broken.swUpdates.length, 1);
  assert.equal(broken.storage.getItem(RELOAD_GUARD_KEY), null);
});

test("offline and overlapping checks do not hit the network", async () => {
  const offline = setupController();
  offline.online = false;
  offline.manifest = manifestFor(NEXT);
  const skipped = await offline.controller.check();
  assert.deepEqual(skipped, { checked: false, reason: "offline" });
  assert.equal(offline.fetches.length, 0);
  assert.equal(offline.swUpdates.length, 0);
  assert.equal(offline.reloads.length, 0);

  const gate = deferred();
  const seen = [];
  const overlapping = setupController({
    deps: {
      fetchManifest: () => {
        seen.push("once");
        return gate.promise;
      },
    },
  });
  const first = overlapping.controller.check();
  const second = await overlapping.controller.check();
  assert.equal(second.reason, "in-flight");
  assert.equal(seen.length, 1);
  gate.resolve(manifestFor(OLD));
  await first;
  assert.equal(overlapping.reloads.length, 0);
});

test("resume checks are throttled to one per interval", async () => {
  const env = setupController();
  assert.equal((await env.controller.check()).checked, true);
  env.clock += CHECK_INTERVAL_MS - 1;
  assert.equal((await env.controller.check()).reason, "throttled");
  assert.equal(env.fetches.length, 1);
  env.clock += 1;
  assert.equal((await env.controller.check()).checked, true);
  assert.equal(env.fetches.length, 2);

  assert.equal(shouldCheck({ now: 100, lastCheckAt: 100, online: true }).reason, "throttled");
  assert.equal(shouldCheck({ now: 100, lastCheckAt: null, online: false }).reason, "offline");
  assert.equal(shouldCheck({ now: 100 + CHECK_INTERVAL_MS, lastCheckAt: 100, force: true }).ok, true);
});

test("a failed guard write does not reload", async () => {
  const storage = {
    getItem() { throw new Error("sessionStorage blocked"); },
    setItem() { throw new Error("sessionStorage blocked"); },
  };
  assert.equal(writeReloadGuard(storage, NEXT), false);
  const env = setupController({ storage });
  env.manifest = manifestFor(NEXT);
  const result = await env.controller.check();
  assert.equal(result.reason, "guard-unavailable");
  assert.equal(env.reloads.length, 0);
  assert.equal(commitReload(storage, NEXT, () => { throw new Error("should not run"); }), false);
});

test("an open camera defers the reload until capture ends, then reloads once", async () => {
  const env = setupController();
  env.capturing = true;
  env.manifest = manifestFor(NEXT);
  const deferredUpdate = await env.controller.check();
  assert.equal(deferredUpdate.reason, "capture");
  assert.equal(env.reloads.length, 0);
  assert.equal(env.storage.getItem(RELOAD_GUARD_KEY), null);
  assert.equal(env.swUpdates.length, 1);

  env.clock += 1_000;
  env.controller.notifyCapture(false);
  assert.equal(env.timers.length, 1);
  assert.equal(env.timers[0].ms, CAPTURE_RELOAD_DELAY_MS);
  env.capturing = false;
  await env.fireTimer();
  assert.equal(env.reloads.length, 1);
  assert.equal(env.storage.getItem(RELOAD_GUARD_KEY), NEXT);

  env.clock += CHECK_INTERVAL_MS;
  await env.controller.check();
  assert.equal(env.reloads.length, 1);
});

test("closing and reopening the camera cancels the deferred reload", async () => {
  const env = setupController();
  env.capturing = true;
  env.manifest = manifestFor(NEXT);
  await env.controller.check();
  env.controller.notifyCapture(false);
  env.controller.notifyCapture(true);
  assert.equal(env.timers[0].cancelled, true);
  env.timers[0].cancelled = false;
  env.capturing = true;
  await env.fireTimer();
  assert.equal(env.reloads.length, 0);
});

test("capture that ends while the manifest request is in flight still reloads once", async () => {
  const gate = deferred();
  const env = setupController({
    deps: {
      fetchManifest: () => gate.promise,
    },
  });
  env.capturing = true;
  const pending = env.controller.check();
  env.capturing = false;
  env.controller.notifyCapture(false);
  gate.resolve(manifestFor(NEXT));
  const result = await pending;
  assert.equal(result.reason, "capture");
  assert.equal(env.reloads.length, 0);
  assert.equal(env.storage.getItem(RELOAD_GUARD_KEY), null);
  await env.fireTimer();
  assert.equal(env.reloads.length, 1);
  assert.equal(env.storage.getItem(RELOAD_GUARD_KEY), NEXT);
});

test("a service worker update failure does not reload or reject the check", async () => {
  const env = setupController();
  env.swError = new Error("update failed");
  const result = await env.controller.check();
  assert.equal(result.reason, "current");
  assert.equal(env.reloads.length, 0);
  assert.equal(env.swUpdates.length, 1);
});

test("start, visibility, focus, and pageshow check, and a hidden page does not", async () => {
  const fetches = [];
  const reloads = [];
  const swUpdates = [];
  let clock = 5_000;
  let online = true;
  let visibilityState = "visible";
  const listeners = { document: new Map(), window: new Map() };
  const add = (bucket) => (type, fn) => {
    if (!listeners[bucket].has(type)) listeners[bucket].set(type, new Set());
    listeners[bucket].get(type).add(fn);
  };
  const remove = (bucket) => (type, fn) => listeners[bucket].get(type)?.delete(fn);
  const doc = {
    get visibilityState() { return visibilityState; },
    documentElement: { dataset: {} },
    scripts: [{ src: `https://kelasa.example${OLD}` }],
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener: add("document"),
    removeEventListener: remove("document"),
  };
  const win = {
    navigator: { get onLine() { return online; } },
    sessionStorage: memoryStorage(),
    location: { reload() { reloads.push(clock); } },
    addEventListener: add("window"),
    removeEventListener: remove("window"),
  };
  const fire = async (bucket, type, event) => {
    for (const fn of listeners[bucket].get(type) || []) await fn(event);
  };

  const stop = startBuildUpdateWatcher({
    window: win,
    document: doc,
    now: () => clock,
    fetchManifest: async (url) => {
      fetches.push(url);
      return manifestFor(OLD);
    },
    updateServiceWorker: async () => { swUpdates.push(clock); },
    reload: () => reloads.push(clock),
    schedule: (fn) => fn(),
    cancelSchedule: () => {},
  });
  await stop.ready;

  assert.equal(fetches.length, 1);
  assert.equal(swUpdates.length, 1);
  await fire("window", "pageshow", { persisted: false });
  await fire("window", "focus");
  visibilityState = "hidden";
  await fire("document", "visibilitychange");
  visibilityState = "visible";
  await fire("document", "visibilitychange");
  assert.equal(fetches.length, 1, "events inside the interval share the start check");

  clock += CHECK_INTERVAL_MS;
  visibilityState = "visible";
  await fire("document", "visibilitychange");
  assert.equal(fetches.length, 2);

  clock += CHECK_INTERVAL_MS;
  await fire("window", "focus");
  assert.equal(fetches.length, 3);

  clock += CHECK_INTERVAL_MS;
  await fire("window", "pageshow", { persisted: true });
  assert.equal(fetches.length, 4);
  assert.equal(reloads.length, 0);

  stop();
  clock += CHECK_INTERVAL_MS;
  await fire("window", "focus");
  await fire("document", "visibilitychange");
  await fire("window", "pageshow", { persisted: true });
  assert.equal(fetches.length, 4);
});

function watcherHarness({ scripts, manifest, online = true, storage = memoryStorage() }) {
  const reloads = [];
  const fetches = [];
  const listeners = { document: new Map(), window: new Map() };
  const add = (bucket) => (type, fn) => {
    if (!listeners[bucket].has(type)) listeners[bucket].set(type, new Set());
    listeners[bucket].get(type).add(fn);
  };
  let visibilityState = "visible";
  let line = online;
  let currentScripts = scripts;
  let currentManifest = manifest;
  const doc = {
    get visibilityState() { return visibilityState; },
    documentElement: { dataset: {} },
    get scripts() { return currentScripts.map((src) => ({ src })); },
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener: add("document"),
    removeEventListener: () => {},
  };
  const win = {
    navigator: { get onLine() { return line; } },
    sessionStorage: storage,
    addEventListener: add("window"),
    removeEventListener: () => {},
    location: { reload() { reloads.push("location"); } },
  };
  let clock = 0;
  const timers = [];
  const stop = startBuildUpdateWatcher({
    window: win,
    document: doc,
    storage,
    now: () => clock,
    fetchManifest: async (url) => {
      fetches.push(url);
      return currentManifest;
    },
    updateServiceWorker: async () => {},
    schedule: (fn, ms) => {
      const id = timers.length + 1;
      timers.push({ id, fn, ms });
      return id;
    },
    cancelSchedule: (id) => {
      const timer = timers.find((item) => item.id === id);
      if (timer) timer.cancelled = true;
    },
  });
  return {
    reloads,
    fetches,
    storage,
    doc,
    listeners,
    stop,
    set visibilityState(value) { visibilityState = value; },
    set online(value) { line = value; },
    set scripts(value) { currentScripts = value; },
    set manifest(value) { currentManifest = value; },
    set clock(value) { clock = value; },
    async fire(bucket, type, event) {
      for (const fn of listeners[bucket].get(type) || []) await fn(event);
    },
    async fireTimer() {
      const timer = timers.find((item) => !item.cancelled && !item.ran);
      assert.ok(timer, "expected a deferred reload");
      timer.ran = true;
      await timer.fn();
    },
  };
}

test("the watcher reloads onto a new production bundle and will not repeat that target", async () => {
  const harness = watcherHarness({
    scripts: [`https://kelasa.example${OLD}`],
    manifest: manifestFor(NEXT),
  });
  await harness.stop.ready;
  assert.deepEqual(harness.reloads, ["location"]);
  assert.equal(harness.storage.getItem(RELOAD_GUARD_KEY), NEXT);

  const stuck = watcherHarness({
    scripts: [`https://kelasa.example${OLD}`],
    manifest: manifestFor(NEXT),
    storage: harness.storage,
  });
  await stuck.stop.ready;
  assert.deepEqual(stuck.reloads, []);
  assert.equal(stuck.fetches.length, 1);
});

test("an offline resume does not fetch, and a live capture delays the reload", async () => {
  const harness = watcherHarness({
    scripts: [`https://kelasa.example${OLD}`],
    manifest: manifestFor(OLD),
  });
  await harness.stop.ready;
  assert.equal(harness.fetches.length, 1);
  assert.deepEqual(harness.reloads, []);

  harness.online = false;
  harness.manifest = manifestFor(NEXT);
  harness.clock = CHECK_INTERVAL_MS;
  await harness.fire("window", "focus");
  assert.equal(harness.fetches.length, 1);
  assert.deepEqual(harness.reloads, []);

  harness.online = true;
  harness.clock = CHECK_INTERVAL_MS * 2;
  harness.doc.documentElement.dataset.kelasaCapture = "1";
  await harness.fire("document", "visibilitychange");
  assert.equal(harness.fetches.length, 2);
  assert.deepEqual(harness.reloads, []);

  delete harness.doc.documentElement.dataset.kelasaCapture;
  await harness.fire("window", "kelasa-capture", { detail: { active: false } });
  await harness.fireTimer();
  assert.deepEqual(harness.reloads, ["location"]);
  assert.equal(harness.storage.getItem(RELOAD_GUARD_KEY), NEXT);
});

test("capture detection sees the selfie flag, the modal, and a live camera track", () => {
  assert.equal(captureInProgress(null), false);
  assert.equal(captureInProgress({ documentElement: { dataset: { kelasaCapture: "1" } } }), true);
  assert.equal(captureInProgress({
    documentElement: { dataset: {} },
    querySelector: (selector) => (selector === "[data-testid='selfie-modal']" ? {} : null),
  }), true);
  assert.equal(captureInProgress({
    documentElement: { dataset: {} },
    querySelector: () => null,
    querySelectorAll: () => [{
      srcObject: { getTracks: () => [{ kind: "video", readyState: "live" }] },
    }],
  }), true);
  assert.equal(captureInProgress({
    documentElement: { dataset: {} },
    querySelector: () => null,
    querySelectorAll: () => [{
      srcObject: { getTracks: () => [{ kind: "video", readyState: "ended" }] },
    }],
  }), false);
});

test("the app wires the watcher, the service worker update, and capture marking", () => {
  const index = read("../index.js");
  assert.match(index, /startBuildUpdateWatcher\(\{ updateServiceWorker \}\)/);
  assert.match(index, /registerServiceWorker\(\)/);

  const watcher = read("./buildVersion.mjs");
  assert.match(watcher, /visibilitychange/);
  assert.match(watcher, /pageshow/);
  assert.match(watcher, /"focus"/);
  assert.match(watcher, /kelasa-capture/);
  assert.match(watcher, /cache: "no-store"/);

  const push = read("./push.js");
  const updateStart = push.indexOf("export async function updateServiceWorker");
  const updateFn = push.slice(updateStart, push.indexOf("export async function currentSubscription"));
  assert.match(updateFn, /reg\.update\(\)/);
  assert.match(updateFn, /getRegistration\("\/"\)/);
  assert.doesNotMatch(updateFn, /unregister\(|unsubscribe\(/);

  const sw = read("../../public/sw.js");
  assert.match(sw, /skipWaiting\(\)/);
  assert.match(sw, /clients\.claim\(\)/);
  assert.match(sw, /startsWith\("\/models\/"\)/);
  assert.match(sw, /data\.icon \|\|/);
  assert.match(sw, /data\.badge \|\|/);
  assert.doesNotMatch(sw, /caches\.open\([^)]*shell|precache|workbox/i);

  const selfie = read("../components/SelfieCapture.jsx");
  assert.match(selfie, /dataset\.kelasaCapture = "1"/);
  assert.match(selfie, /kelasa-capture/);
  assert.match(selfie, /data-testid="selfie-modal"/);
});
