import assert from "node:assert/strict";
import test from "node:test";
import {
  canOpenMarkAttendance, dateAllowed, defaultAction, filterStaff, hmInZone, minMarkDate,
  proxyBadgeText, sessionStatus,
} from "./proxyAttendance.mjs";

const t = (key, vars) => {
  if (key === "proxy.badge") return `Marked by ${vars.name} · ${vars.reason}`;
  if (key === "proxy.reason.noPhone") return "No smartphone";
  if (key === "proxy.reason.forgot") return "Forgot phone";
  return key;
};

test("filters staff by search, status, and branch", () => {
  const staff = [
    { name: "Asha", email: "asha@x", site: "Yard", status: "not_in" },
    { name: "Ravi", email: "ravi@x", site: "Mill", status: "checked_in" },
  ];
  assert.equal(filterStaff(staff, { query: "asha" }).length, 1);
  assert.equal(filterStaff(staff, { status: "checked_in" })[0].name, "Ravi");
  assert.equal(filterStaff(staff, { branch: "Yard" })[0].name, "Asha");
});

test("defaults the action from the current punch state", () => {
  assert.equal(defaultAction("checked_in", "2026-12-23", "2026-12-23"), "check_out");
  assert.equal(defaultAction("not_in", "2026-12-22", "2026-12-23"), "both");
  assert.equal(defaultAction("not_in", "2026-12-23", "2026-12-23"), "check_in");
});

test("rejects future and too-old dates", () => {
  assert.equal(dateAllowed("2026-12-23", "2026-12-23"), true);
  assert.equal(dateAllowed("2026-12-24", "2026-12-23"), false);
  assert.equal(dateAllowed(minMarkDate("2026-12-23"), "2026-12-23"), true);
  assert.equal(dateAllowed("2026-12-01", "2026-12-23"), false);
});

test("builds the marked-by badge and session status", () => {
  assert.equal(sessionStatus({ check_in: "x" }), "checked_in");
  assert.equal(sessionStatus({ check_in: "x", check_out: "y" }), "checked_out");
  assert.equal(
    proxyBadgeText({ proxy_marked: true, marked_by_name: "Meera", proxy_reason: "no_smartphone" }, t),
    "Marked by Meera · No smartphone",
  );
});

test("formats punch times in India time rather than the browser zone", () => {
  assert.equal(hmInZone("2026-12-23T03:35:00+00:00", "Asia/Kolkata"), "09:05");
});

test("only managers and delegated staff can open mark attendance", () => {
  assert.equal(canOpenMarkAttendance({ role: "admin" }), true);
  assert.equal(canOpenMarkAttendance({ role: "sub_admin" }), true);
  assert.equal(canOpenMarkAttendance({ role: "employee", can_mark_proxy_attendance: true }), true);
  assert.equal(canOpenMarkAttendance({ role: "employee" }), false);
});
