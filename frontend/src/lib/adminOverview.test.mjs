import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { ADMIN_NAV, visibleAdminNav } from "./adminNav.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const i18n = readFileSync(join(here, "i18n.jsx"), "utf8");
const overview = readFileSync(join(here, "../components/admin/OverviewTab.jsx"), "utf8");
const digest = readFileSync(join(here, "../components/admin/MorningDigest.jsx"), "utf8");
const panel = readFileSync(join(here, "../pages/AdminPanel.jsx"), "utf8");

const KEYS = [
  "admin.console", "admin.collapse", "admin.section.attendance", "admin.section.people",
  "admin.nav.overview", "admin.nav.live", "admin.nav.corrections", "admin.nav.alerts",
  "admin.nav.calendar", "admin.nav.team", "admin.nav.timings", "admin.nav.leave",
  "admin.nav.notices", "admin.nav.chats",
  "overview.headcount", "overview.onDutyNow", "overview.checkins", "overview.lateToday",
  "overview.onLeave", "overview.leavePending", "overview.workHrsToday",
  "digest.title", "digest.branch", "digest.checkedIn", "digest.onLeave", "digest.notInYet",
  "digest.lateArrivals", "digest.pending",
];

test("admin console no longer exposes a Selfies tab", () => {
  const ids = ADMIN_NAV.flatMap((section) => section.items.map((item) => item.id));
  assert.equal(ids.includes("selfies"), false);
  assert.equal(visibleAdminNav(true).flatMap((section) => section.items.map((item) => item.id)).includes("selfies"), false);
  assert.doesNotMatch(panel, /SelfiesTab/);
  assert.doesNotMatch(panel, /tab === "selfies"/);
  assert.doesNotMatch(overview, /#selfies/);
  assert.doesNotMatch(overview, /href="#selfies"/);
});

test("admin sidebar and overview copy exists in English and Kannada", () => {
  for (const key of KEYS) {
    const matches = i18n.split(`"${key}":`).length - 1;
    assert.equal(matches, 2, key);
  }
  assert.match(i18n, /"admin.nav.overview": "Overview"/);
  assert.match(i18n, /"admin.nav.overview": "ಅವಲೋಕನ"/);
  assert.match(i18n, /"overview.workHrsToday": "Work Hrs Today"/);
  assert.match(i18n, /"digest.title": "Morning digest"/);
  assert.match(i18n, /"digest.title": "ಬೆಳಗಿನ ಸಾರಾಂಶ"/);
});

test("overview and digest screens read translated labels", () => {
  assert.match(overview, /t\("overview.headcount"\)/);
  assert.match(overview, /t\("overview.workHrsToday"\)/);
  assert.match(overview, /stat-value-fit/);
  assert.match(panel, /currentTab/);
  assert.match(digest, /t\("digest.title"\)/);
  assert.match(digest, /t\("digest.lateArrivals"\)/);
  assert.match(panel, /t\(`admin.nav.\$\{item.id\}`\)/);
  assert.match(panel, /t\("admin.console"\)/);
});
