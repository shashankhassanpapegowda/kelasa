import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";

const src = readFileSync(new URL("./i18n.jsx", import.meta.url), "utf8");

test("anomaly and audit copy exists in English and Kannada", () => {
  for (const key of [
    "nav.anomalies",
    "nav.audit",
    "anomaly.title",
    "anomaly.rules",
    "anomaly.type.face",
    "anomaly.type.branch",
    "anomaly.type.device",
    "anomaly.ack",
    "anomaly.from",
    "anomaly.to",
    "anomaly.clearDates",
    "audit.title",
    "audit.readonly",
    "audit.search",
    "nav.markAttendance",
    "proxy.title",
    "proxy.grant",
    "proxy.reason.forgot",
    "proxy.badge",
  ]) {
    const count = src.split(`"${key}"`).length - 1;
    assert.equal(count, 2, key);
  }
});
