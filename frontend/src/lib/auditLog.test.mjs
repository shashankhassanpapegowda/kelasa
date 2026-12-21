import assert from "node:assert/strict";
import test from "node:test";
import { auditCategoryKey, auditPageCount, changeLines, formatAuditTime } from "./auditLog.mjs";

test("maps known audit categories", () => {
  assert.equal(auditCategoryKey("attendance"), "audit.cat.attendance");
  assert.equal(auditCategoryKey("users"), "audit.cat.users");
  assert.equal(auditCategoryKey("mystery"), "audit.cat.other");
});

test("formats before and after change lines", () => {
  assert.deepEqual(
    changeLines({ status: { before: "pending", after: "approved" }, password: "[redacted]" }),
    ["status: pending → approved", "password: [redacted]"],
  );
});

test("pages the audit list", () => {
  assert.equal(auditPageCount(0, 25), 1);
  assert.equal(auditPageCount(26, 25), 2);
});

test("formats a UTC timestamp", () => {
  const text = formatAuditTime("2026-12-21T08:30:00+00:00", "en-GB");
  assert.match(text, /2026/);
});
