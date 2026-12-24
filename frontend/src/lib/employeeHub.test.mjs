import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import {
  canRequestCorrection, formatHours, gpsPayload, maskAccount, missedPunchVisible,
  nextHolidayLabel, unreadPinned, visitNoteOk,
} from "./employeeHub.mjs";

const i18nSrc = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "i18n.jsx"), "utf8");

test("formats month hours and masks a bank account", () => {
  assert.equal(formatHours(125), "2h 5m");
  assert.equal(maskAccount("123456789012"), "••••9012");
  assert.equal(maskAccount(""), "");
});

test("shows a missed punch banner until the correction is approved", () => {
  assert.equal(missedPunchVisible(null), false);
  assert.equal(missedPunchVisible({ date: "2026-12-23", show_banner: true, status: null }), true);
  assert.equal(canRequestCorrection({ date: "2026-12-23", show_banner: true, show_action: true, status: null }), true);
  assert.equal(canRequestCorrection({ date: "2026-12-23", show_banner: true, show_action: false, status: "pending" }), false);
  assert.equal(missedPunchVisible({ date: "2026-12-23", show_banner: false, status: "approved" }), false);
});

test("keeps only unread notices and optional GPS", () => {
  assert.deepEqual(unreadPinned([{ unread: true, id: 1 }, { unread: false, id: 2 }]).map((n) => n.id), [1]);
  assert.deepEqual(gpsPayload(null), {});
  assert.deepEqual(gpsPayload({ lat: 12.9, lng: 77.6, accuracy: 8 }), { lat: 12.9, lng: 77.6, accuracy: 8 });
  assert.equal(visitNoteOk("A"), false);
  assert.equal(visitNoteOk("Site A"), true);
});

test("labels the next holiday and ships English and Kannada hub strings", () => {
  assert.match(nextHolidayLabel({ date: "2026-12-25", name: "Christmas" }, "en-IN"), /Christmas/);
  for (const key of ["hub.monthTitle", "hub.missedCta", "hub.payslipsTitle", "hub.visitTitle", "notice.ack"]) {
    const hits = i18nSrc.split(`"${key}"`).length - 1;
    assert.equal(hits, 2, `${key} should exist in EN and KN`);
  }
  assert.match(i18nSrc, /"hub.monthTitle": "My month at a glance"/);
  assert.match(i18nSrc, /"hub.monthTitle": "ಈ ತಿಂಗಳ ಸಾರಾಂಶ"/);
});
