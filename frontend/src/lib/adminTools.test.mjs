import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { ADMIN_NAV, visibleAdminNav } from "./adminNav.mjs";
import { approvalKindKey, approvalSummary, currentMonth, hoursLabel, missingKey, payrollPrepQuery } from "./adminTools.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const i18n = readFileSync(join(here, "i18n.jsx"), "utf8");
const panel = readFileSync(join(here, "../pages/AdminPanel.jsx"), "utf8");

const KEYS = [
  "admin.nav.payrollPrep", "admin.nav.approvals", "admin.nav.punctuality", "admin.nav.incomplete",
  "prep.title", "prep.csv", "prep.empty", "prep.allBranches",
  "approvals.title", "approvals.empty", "approvals.approve", "approvals.reject",
  "punctuality.title", "punctuality.latecomers", "punctuality.missed", "punctuality.punctual",
  "incomplete.title", "incomplete.empty", "incomplete.edit",
  "notice.readBy", "notice.wholeCompany", "holiday.applies", "holiday.empty",
  "prep.lateCell", "holiday.daysCount", "common.edit", "common.delete",
];

test("payroll prep is visible to sub-admins and salary slips stay admin only", () => {
  const admin = visibleAdminNav(true).flatMap((section) => section.items.map((item) => item.id));
  const sub = visibleAdminNav(false).flatMap((section) => section.items.map((item) => item.id));
  assert.ok(admin.includes("payrollPrep"));
  assert.ok(sub.includes("payrollPrep"));
  assert.ok(admin.includes("payroll"));
  assert.equal(sub.includes("payroll"), false);
  assert.ok(ADMIN_NAV.find((section) => section.id === "payroll").items.some((item) => item.id === "payrollPrep"));
});

test("admin tools copy exists in English and Kannada", () => {
  for (const key of KEYS) {
    const matches = i18n.split(`"${key}":`).length - 1;
    assert.equal(matches, 2, key);
  }
  assert.match(i18n, /"admin.nav.approvals": "Approvals"/);
  assert.match(i18n, /"admin.nav.approvals": "ಅನುಮೋದನೆಗಳು"/);
});

test("admin panel mounts the five new console views", () => {
  assert.match(panel, /PayrollPrepTab/);
  assert.match(panel, /ApprovalsTab/);
  assert.match(panel, /PunctualityTab/);
  assert.match(panel, /IncompleteProfilesTab/);
  assert.match(panel, /approvals-pending-badge/);
  const prep = readFileSync(join(here, "../components/admin/PayrollPrepTab.jsx"), "utf8");
  assert.match(prep, /min-w-\[760px\]/);
  assert.match(prep, /overflow-x-auto/);
});

test("helpers format months, hours, and query params", () => {
  assert.equal(currentMonth(new Date("2026-11-26T00:00:00")), "2026-11");
  assert.equal(hoursLabel(8), "8");
  assert.equal(hoursLabel(7.5), "7.50");
  assert.equal(approvalKindKey("bank"), "approvals.kind.bank");
  assert.equal(missingKey("face"), "incomplete.face");
  assert.deepEqual(payrollPrepQuery("2026-11", "All"), { month: "2026-11" });
  assert.deepEqual(payrollPrepQuery("2026-11", "GTWAV"), { month: "2026-11", branch: "GTWAV" });
  const t = (key) => (key === "approvals.kind.leave" ? "ರಜೆ" : key);
  assert.equal(
    approvalSummary({ kind: "leave", type_name: "Leave", start_date: "2026-12-24", end_date: "2026-12-24" }, t),
    "ರಜೆ 2026-12-24 → 2026-12-24",
  );
});
