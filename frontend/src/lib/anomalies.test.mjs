import assert from "node:assert/strict";
import test from "node:test";
import {
  anomalyDetailLine, anomalyStatusKey, anomalyTypeKey, filterAnomalies, openAnomalies,
} from "./anomalies.mjs";

const rows = [
  { alert_id: "1", type: "face_mismatch", status: "open", site: "Yard", date: "2026-12-21", details: { count: 2, threshold: 2 } },
  { alert_id: "2", type: "out_of_branch", status: "acknowledged", site: "Yard", date: "2026-12-20", details: { distance_m: 420, branch_name: "Yard" } },
  { alert_id: "3", type: "shared_device", status: "open", site: "Mill", date: "2026-12-21", details: { employees: [{ name: "Asha" }, { name: "Ravi" }], sites: ["Mill"] } },
];

test("labels the three anomaly types and statuses", () => {
  assert.equal(anomalyTypeKey("face_mismatch"), "anomaly.type.face");
  assert.equal(anomalyTypeKey("out_of_branch"), "anomaly.type.branch");
  assert.equal(anomalyTypeKey("shared_device"), "anomaly.type.device");
  assert.equal(anomalyStatusKey("open"), "anomaly.status.open");
  assert.equal(anomalyStatusKey("acknowledged"), "anomaly.status.acked");
});

test("open list hides acknowledged incidents", () => {
  assert.deepEqual(openAnomalies(rows).map((row) => row.alert_id), ["1", "3"]);
});

test("detail lines name the distance, branch, and shared employees", () => {
  assert.match(anomalyDetailLine(rows[0]), /2 mismatches/);
  assert.equal(anomalyDetailLine(rows[1]), "420 m outside Yard");
  assert.equal(anomalyDetailLine(rows[2]), "Asha, Ravi");
});

test("filters by type, status, branch, and date", () => {
  assert.deepEqual(filterAnomalies(rows, { type: "shared_device" }).map((row) => row.alert_id), ["3"]);
  assert.deepEqual(filterAnomalies(rows, { status: "acknowledged" }).map((row) => row.alert_id), ["2"]);
  assert.deepEqual(filterAnomalies(rows, { branch: "Yard" }).map((row) => row.alert_id), ["1", "2"]);
  assert.deepEqual(filterAnomalies(rows, { from: "2026-12-21", to: "2026-12-21" }).map((row) => row.alert_id), ["1", "3"]);
});
