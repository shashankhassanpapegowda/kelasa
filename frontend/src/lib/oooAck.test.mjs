import assert from "node:assert/strict";
import test from "node:test";
import { alertPhotoSource, mapModel, photoPanel } from "./oooAck.mjs";

const alert = {
  alert_id: "gfa_1",
  name: "Ramya",
  lat: 12.98,
  lng: 77.6,
  accuracy: 12,
  distance_m: 180,
  nearest_branch: "SVCOE",
  branch_lat: 12.9716,
  branch_lng: 77.5946,
  branch_radius_m: 150,
  branch_address: "Mysuru Road",
  photo_path: "gtg-attendance/ooo/emp/gfa_1.jpg",
  photo_expired: false,
};

test("super admin sees the photo and a sub-admin does not fetch one", () => {
  assert.deepEqual(photoPanel(alert, "admin"), { mode: "photo", path: alert.photo_path });
  assert.deepEqual(photoPanel(alert, "sub_admin"), { mode: "hidden" });
  assert.deepEqual(photoPanel(alert, "employee"), { mode: "hidden" });
});

test("a missing or expired photo has its own admin state", () => {
  assert.equal(photoPanel({ ...alert, photo_path: null }, "admin").mode, "missing");
  assert.equal(photoPanel({ ...alert, photo_path: null, photo_expired: true }, "admin").mode, "expired");
  assert.equal(photoPanel({ photo_expired: true }, "sub_admin").mode, "hidden");
});

test("the map uses the punch pin, the branch circle, and the address", () => {
  const map = mapModel(alert);
  assert.equal(map.hasMap, true);
  assert.deepEqual(map.pin, { lat: 12.98, lng: 77.6 });
  assert.equal(map.branch.radius_m, 150);
  assert.equal(map.branch.name, "SVCOE");
  assert.equal(map.address, "Mysuru Road");
  assert.equal(map.distance_m, 180);
  assert.equal(map.accuracy, 12);
  assert.equal(mapModel({}).hasMap, false);
});

test("an out-of-branch anomaly can use details for the same map", () => {
  const map = mapModel({
    type: "out_of_branch",
    details: { lat: 13, lng: 77, branch_lat: 13.01, branch_lng: 77.01, branch_radius_m: 80, branch_name: "Yard", distance_m: 40 },
  });
  assert.equal(map.pin.lat, 13);
  assert.equal(map.branch.name, "Yard");
  assert.equal(map.branch.radius_m, 80);
});

test("a flagged anomaly photo is taken from the latest event when the row has none", () => {
  const item = alertPhotoSource({
    type: "face_mismatch",
    details: { events: [{ photo_expired: true }, { photo_path: "gtg-attendance/checkin/emp/flag.jpg" }] },
  });
  assert.equal(photoPanel(item, "admin").mode, "photo");
  assert.equal(photoPanel(item, "sub_admin").mode, "hidden");
  const expired = alertPhotoSource({ details: { events: [{ photo_expired: true }] } });
  assert.equal(photoPanel(expired, "admin").mode, "expired");
});
