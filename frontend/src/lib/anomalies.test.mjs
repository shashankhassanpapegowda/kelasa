import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import {
  anomalyDetailLine, anomalyQueryParams, anomalyStatusKey, anomalyTypeKey,
  clearAnomalyDates, defaultAnomalyFilters, filterAnomalies, hasAnomalyDateFilter, openAnomalies,
} from "./anomalies.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const rows = [
  { alert_id: "1", type: "face_mismatch", status: "open", site: "Yard", date: "2026-12-21", details: { count: 2, threshold: 2 } },
  { alert_id: "2", type: "out_of_branch", status: "acknowledged", site: "Yard", date: "2026-12-20", details: { distance_m: 420, branch_name: "Yard" } },
  { alert_id: "3", type: "shared_device", status: "open", site: "Mill", date: "2026-12-21", details: { employees: [{ name: "Asha" }, { name: "Ravi" }], sites: ["Mill"] } },
  { alert_id: "4", type: "face_mismatch", status: "open", site: "Yard", date: "2026-12-18", details: { count: 3, threshold: 2 } },
];

test("labels the three anomaly types and statuses", () => {
  assert.equal(anomalyTypeKey("face_mismatch"), "anomaly.type.face");
  assert.equal(anomalyTypeKey("out_of_branch"), "anomaly.type.branch");
  assert.equal(anomalyTypeKey("shared_device"), "anomaly.type.device");
  assert.equal(anomalyStatusKey("open"), "anomaly.status.open");
  assert.equal(anomalyStatusKey("acknowledged"), "anomaly.status.acked");
});

test("open list hides acknowledged incidents", () => {
  assert.deepEqual(openAnomalies(rows).map((row) => row.alert_id), ["1", "3", "4"]);
});

test("detail lines name the distance, branch, and shared employees", () => {
  assert.match(anomalyDetailLine(rows[0]), /2 mismatches/);
  assert.equal(anomalyDetailLine(rows[1]), "420 m outside Yard");
  assert.equal(anomalyDetailLine(rows[2]), "Asha, Ravi");
});

test("filters by type, status, branch, and date", () => {
  assert.deepEqual(filterAnomalies(rows, { type: "shared_device" }).map((row) => row.alert_id), ["3"]);
  assert.deepEqual(filterAnomalies(rows, { status: "acknowledged" }).map((row) => row.alert_id), ["2"]);
  assert.deepEqual(filterAnomalies(rows, { branch: "Yard" }).map((row) => row.alert_id), ["1", "2", "4"]);
  assert.deepEqual(filterAnomalies(rows, { from: "2026-12-21", to: "2026-12-21" }).map((row) => row.alert_id), ["1", "3"]);
});

test("default open filters list every open anomaly across dates", () => {
  const defaults = defaultAnomalyFilters();
  assert.deepEqual(defaults, { type: "", status: "open", branch: "", from: "", to: "" });
  assert.deepEqual(anomalyQueryParams(defaults), { status: "open" });
  assert.equal(hasAnomalyDateFilter(defaults), false);
  assert.deepEqual(
    filterAnomalies(rows, defaults).map((row) => row.alert_id),
    ["1", "3", "4"],
  );
  assert.deepEqual(
    filterAnomalies(rows, { ...defaults, from: "2026-12-24", to: "2026-12-24" }).map((row) => row.alert_id),
    [],
  );
  const narrowed = { ...defaults, from: "2026-12-21", to: "2026-12-21" };
  assert.equal(hasAnomalyDateFilter(narrowed), true);
  assert.deepEqual(anomalyQueryParams(narrowed), { status: "open", from: "2026-12-21", to: "2026-12-21" });
  assert.deepEqual(clearAnomalyDates(narrowed), defaults);
});

test("Anomalies page defaults dates empty and keeps English and Kannada labels", () => {
  const tab = readFileSync(join(here, "../components/admin/AnomaliesTab.jsx"), "utf8");
  const i18n = readFileSync(join(here, "i18n.jsx"), "utf8");
  assert.match(tab, /defaultAnomalyFilters/);
  assert.match(tab, /anomalyQueryParams/);
  assert.match(tab, /anomalies-clear-dates/);
  assert.doesNotMatch(tab, /from: today\(\)/);
  assert.doesNotMatch(tab, /to: today\(\)/);
  for (const key of ["anomaly.from", "anomaly.to", "anomaly.clearDates", "anomaly.allTypes", "anomaly.status.open"]) {
    assert.equal(i18n.split(`"${key}":`).length - 1, 2, key);
  }
  assert.match(i18n, /"anomaly.clearDates": "Clear dates"/);
  assert.match(i18n, /"anomaly.clearDates": "ದಿನಾಂಕಗಳನ್ನು ತೆರವುಗೊಳಿಸಿ"/);
});
