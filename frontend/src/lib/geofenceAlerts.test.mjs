import assert from "node:assert/strict";
import test from "node:test";
import { geofenceAlertSignals, hideAcknowledged, pendingGeofenceAlerts } from "./geofenceAlerts.mjs";

const outside = (over = {}) => ({
  alert_id: "gfa_ramya",
  name: "Ramya K S",
  distance_m: 1084,
  nearest_branch: "SVCOE",
  minutes_outside: 225,
  escalation_level: 7,
  needs_attention: true,
  created_at: "2026-12-18T06:00:00+00:00",
  last_seen_at: "2026-12-18T06:05:00+00:00",
  ...over,
});

test("an acknowledged outing stays off the Overview card", () => {
  const acked = outside({ needs_attention: false, acknowledged_at: "2026-12-18T08:00:00+00:00" });
  const fresh = outside({ alert_id: "gfa_next", escalation_level: 0, minutes_outside: 4 });
  assert.deepEqual(pendingGeofenceAlerts([acked, fresh]).map((a) => a.alert_id), ["gfa_next"]);
  assert.deepEqual(pendingGeofenceAlerts([acked]), []);
  assert.deepEqual(pendingGeofenceAlerts(null), []);
});

test("reopening the console does not toast an already acknowledged alert", () => {
  const acked = outside({ needs_attention: false });
  assert.deepEqual(geofenceAlertSignals(null, [acked]), { fresh: [], escalated: [] });
  const seen = new Map([[acked.alert_id, 2]]);
  const later = outside({ needs_attention: false, escalation_level: 8, minutes_outside: 250 });
  assert.deepEqual(geofenceAlertSignals(seen, [later]), { fresh: [], escalated: [] });
});

test("an unacknowledged alert still signals when it is new or escalates", () => {
  const first = outside({ escalation_level: 0, minutes_outside: 4, needs_attention: true });
  assert.deepEqual(geofenceAlertSignals(null, [first]), { fresh: [], escalated: [] });
  const seen = new Map();
  assert.deepEqual(geofenceAlertSignals(seen, [first]).fresh.map((a) => a.alert_id), ["gfa_ramya"]);
  const grown = new Map([[first.alert_id, 0]]);
  const still = outside({ escalation_level: 1, minutes_outside: 31 });
  assert.deepEqual(geofenceAlertSignals(grown, [still]).escalated.map((a) => a.alert_id), ["gfa_ramya"]);
  assert.deepEqual(geofenceAlertSignals(grown, [still]).fresh, []);
});

test("a stale poll cannot paint an alert the admin just acknowledged", () => {
  const stale = [outside({ needs_attention: true })];
  const hidden = hideAcknowledged(stale, new Set(["gfa_ramya"]));
  assert.equal(hidden[0].needs_attention, false);
  assert.equal(pendingGeofenceAlerts(hidden).length, 0);
  const nextBreach = outside({ alert_id: "gfa_later", needs_attention: true, escalation_level: 0 });
  const mixed = hideAcknowledged([stale[0], nextBreach], new Set(["gfa_ramya"]));
  assert.deepEqual(pendingGeofenceAlerts(mixed).map((a) => a.alert_id), ["gfa_later"]);
  assert.equal(hideAcknowledged(stale, new Set())[0].needs_attention, true);
});
