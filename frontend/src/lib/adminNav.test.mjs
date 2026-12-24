import assert from "node:assert/strict";
import test from "node:test";
import { ADMIN_NAV, visibleAdminNav } from "./adminNav.mjs";

test("the console is grouped and payroll is admin only", () => {
  assert.deepEqual(ADMIN_NAV.map((section) => section.id), [
    "attendance", "people", "payroll", "documents", "settings",
  ]);
  const admin = visibleAdminNav(true).flatMap((section) => section.items.map((item) => item.id));
  const sub = visibleAdminNav(false).flatMap((section) => section.items.map((item) => item.id));
  assert.ok(admin.includes("payroll"));
  assert.ok(admin.includes("payrollPrep"));
  assert.ok(admin.includes("approvals"));
  assert.ok(admin.includes("punctuality"));
  assert.ok(admin.includes("incomplete"));
  assert.ok(admin.includes("corrections"));
  assert.ok(admin.includes("mark"));
  assert.ok(admin.includes("documents"));
  assert.ok(admin.includes("anomalies"));
  assert.ok(admin.includes("audit"));
  assert.equal(admin.includes("selfies"), false);
  assert.equal(sub.includes("selfies"), false);
  assert.equal(sub.includes("payroll"), false);
  assert.equal(sub.includes("chats"), false);
  assert.equal(sub.includes("settings"), false);
  assert.equal(sub.includes("branches"), false);
  assert.equal(sub.includes("audit"), false);
  assert.ok(sub.includes("corrections"));
  assert.ok(sub.includes("mark"));
  assert.ok(sub.includes("documents"));
  assert.ok(sub.includes("leave"));
  assert.ok(sub.includes("anomalies"));
  assert.ok(sub.includes("payrollPrep"));
  assert.ok(sub.includes("approvals"));
  assert.ok(sub.includes("punctuality"));
  assert.ok(sub.includes("incomplete"));
  assert.deepEqual(visibleAdminNav(false).map((section) => section.id), [
    "attendance", "people", "payroll", "documents",
  ]);
});
