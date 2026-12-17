import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import {
  ACCURACY_HARD_DROP_M,
  ACCURACY_TRACK_MAX_M,
  cleanTrack,
  haversineMeters,
  trackRuns,
} from "./trackFilter.mjs";
import { decideSample, LIVE_WATCH_OPTIONS, MIN_MOVING_MS, STATIONARY_MS } from "./trackSample.mjs";
import { startDutyWakeLock } from "./wakeLock.mjs";

const ORIGIN = [12.9716, 77.5946];

function ts(seconds) {
  return new Date(Date.UTC(2026, 5, 1, 9, 0, seconds)).toISOString();
}

function at(north, east, extra = {}) {
  const lat = ORIGIN[0] + north / 111320;
  const lng = ORIGIN[1] + east / (111320 * Math.cos((ORIGIN[0] * Math.PI) / 180));
  return { lat, lng, ...extra };
}

test("thresholds match the server", () => {
  assert.equal(ACCURACY_HARD_DROP_M, 500);
  assert.equal(ACCURACY_TRACK_MAX_M, 50);
});

test("filtering copies the track and leaves the raw list alone", () => {
  const raw = [
    at(0, 0, { accuracy: 10, timestamp: ts(0), ping_id: "a" }),
    at(0, 800, { accuracy: 120, timestamp: ts(30), ping_id: "b" }),
    at(0, 40, { accuracy: 12, timestamp: ts(60), ping_id: "c" }),
  ];
  const snapshot = structuredClone(raw);
  const cleaned = cleanTrack(raw);
  assert.deepEqual(raw, snapshot);
  assert.deepEqual(cleaned.points.map((p) => p.ping_id), ["a", "c"]);
  assert.equal(cleaned.hidden, 1);
});

test("an impossible jump is hidden and the return fix is kept", () => {
  const raw = [
    at(0, 0, { accuracy: 10, timestamp: ts(0) }),
    at(0, 2000, { accuracy: 10, timestamp: ts(10) }),
    at(0, 15, { accuracy: 10, timestamp: ts(40) }),
  ];
  const kept = cleanTrack(raw).points;
  assert.equal(kept.length, 2);
  assert.ok(haversineMeters(kept[0], raw[0]) < 1);
  assert.ok(haversineMeters(kept[1], raw[2]) < 1);
});

test("a quick out-and-back is dropped and a real corner is kept", () => {
  const bounce = [
    at(0, 0, { accuracy: 8, timestamp: ts(0) }),
    at(100, 0, { accuracy: 8, timestamp: ts(20) }),
    at(0, 5, { accuracy: 8, timestamp: ts(40) }),
    at(100, 0, { accuracy: 8, timestamp: ts(60) }),
    at(0, 8, { accuracy: 8, timestamp: ts(80) }),
  ];
  const kept = cleanTrack(bounce).points;
  assert.equal(kept.length, 3);
  for (const point of kept) assert.ok(haversineMeters(point, bounce[0]) < 20);

  const corner = [
    at(0, 0, { accuracy: 8, timestamp: ts(0) }),
    at(200, 0, { accuracy: 8, timestamp: ts(60) }),
    at(200, 200, { accuracy: 8, timestamp: ts(120) }),
  ];
  assert.equal(cleanTrack(corner).points.length, 3);
});

test("a silence splits the line and smoothing does not cross the gap", () => {
  const raw = [
    at(0, 0, { accuracy: 8, timestamp: ts(0) }),
    at(20, 40, { accuracy: 8, timestamp: ts(30) }),
    at(0, 80, { accuracy: 8, timestamp: ts(60) }),
    at(0, 2500, { accuracy: 8, timestamp: ts(660) }),
    at(20, 2540, { accuracy: 8, timestamp: ts(690) }),
    at(0, 2580, { accuracy: 8, timestamp: ts(720) }),
  ];
  const cleaned = cleanTrack(raw);
  assert.equal(cleaned.points[3].gapBefore, true);
  assert.ok(cleaned.points[3].gapSeconds >= 600);
  assert.ok(haversineMeters(cleaned.smoothed[2], cleaned.points[2]) < 1);
  assert.ok(haversineMeters(cleaned.smoothed[1], cleaned.points[1]) > 5);
  const { runs, gaps } = trackRuns(cleaned);
  assert.equal(runs.length, 2);
  assert.equal(gaps.length, 1);
  assert.ok(gaps[0].seconds >= 600);
});

test("check-in stays when coarse and a teleported checkout is a gap", () => {
  const raw = [
    at(0, 0, { accuracy: 90, timestamp: ts(0), source: "check_in" }),
    at(0, 30, { accuracy: 12, timestamp: ts(60), source: "ping" }),
    at(0, 2000, { accuracy: 10, timestamp: ts(65), source: "check_out" }),
  ];
  const kept = cleanTrack(raw).points;
  assert.deepEqual(kept.map((p) => p.source), ["check_in", "ping", "check_out"]);
  assert.equal(kept[2].gapBefore, true);
});

test("accuracy of 50 m is drawn and 50.1 m is not", () => {
  const raw = [
    at(0, 0, { accuracy: 50, timestamp: ts(0) }),
    at(0, 20, { accuracy: 50.1, timestamp: ts(30) }),
    at(0, 40, { accuracy: 49, timestamp: ts(60) }),
  ];
  assert.deepEqual(cleanTrack(raw).points.map((p) => p.accuracy), [50, 49]);
});

test("sampling is faster while moving and sparse while still", () => {
  const here = at(0, 0, { accuracy: 8, timestamp: 1_000 });
  assert.deepEqual(decideSample(here, null, 1_000), { action: "send", reason: "first" });
  assert.equal(decideSample(at(0, 0, { accuracy: 80, timestamp: 2_000 }), here, 2_000).reason, "low_accuracy");
  assert.equal(decideSample(at(0, 0, { accuracy: null }), here, 2_000).reason, "low_accuracy");

  const still = at(0, 5, { accuracy: 8, timestamp: 1_000 + 10_000 });
  assert.equal(decideSample(still, { ...here, at: 1_000 }, 1_000 + 10_000).reason, "throttle");

  const moved = at(0, 80, { accuracy: 8, timestamp: 1_000 + MIN_MOVING_MS + 1000 });
  assert.equal(decideSample(moved, { ...here, at: 1_000 }, 1_000 + MIN_MOVING_MS + 1000).reason, "moving");

  const heartbeat = at(0, 4, { accuracy: 8, timestamp: 1_000 + STATIONARY_MS + 1000 });
  assert.equal(decideSample(heartbeat, { ...here, at: 1_000 }, 1_000 + STATIONARY_MS + 1000).reason, "stationary");

  const jump = at(0, 2000, { accuracy: 8, timestamp: 1_000 + 10_000 });
  assert.equal(decideSample(jump, { ...here, at: 1_000 }, 1_000 + 10_000).reason, "impossible_jump");
});

test("the live watch asks for a fresh high-accuracy fix", () => {
  assert.equal(LIVE_WATCH_OPTIONS.enableHighAccuracy, true);
  assert.equal(LIVE_WATCH_OPTIONS.maximumAge, 0);
  assert.ok(LIVE_WATCH_OPTIONS.timeout >= 10_000 && LIVE_WATCH_OPTIONS.timeout <= 30_000);
  const src = readFileSync(new URL("./geo.js", import.meta.url), "utf8");
  assert.match(src, /LIVE_WATCH_OPTIONS/);
});

test("wake lock degrades when the browser has no Wake Lock API", () => {
  let held = null;
  const stop = startDutyWakeLock((value) => { held = value; });
  assert.equal(typeof stop, "function");
  stop();
  assert.notEqual(held, true);
});
