import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { filterLatePeople, lateLabel, lateParts } from "./lateToday.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const t = (key, vars) => {
  const table = {
    "late.mins": `${vars.mins} min late`,
    "late.hours": `${vars.hours}h ${vars.mins}m late`,
  };
  return table[key];
};

test("late labels use minutes under an hour and hours after that", () => {
  assert.deepEqual(lateParts(12), { hours: 0, minutes: 12, padded: "12" });
  assert.equal(lateLabel(12, t), "12 min late");
  assert.equal(lateLabel(65, t), "1h 05m late");
  assert.equal(lateLabel(0, t), "0 min late");
});

test("branch filter keeps only the chosen branch", () => {
  const people = [
    { name: "Ada", branch: "Alpha", late_minutes: 12 },
    { name: "Ben", branch: "Beta", late_minutes: 65 },
  ];
  assert.deepEqual(filterLatePeople(people, "Alpha").map((row) => row.name), ["Ada"]);
  assert.equal(filterLatePeople(people, "").length, 2);
});

test("late today copy exists in English and Kannada and grace copy is gone", () => {
  const i18n = readFileSync(join(here, "i18n.jsx"), "utf8");
  for (const key of ["late.title", "late.empty", "late.mins", "late.hours", "late.loading", "late.checkIn", "late.start", "late.allBranches"]) {
    const matches = i18n.split(`"${key}":`).length - 1;
    assert.equal(matches, 2, key);
  }
  assert.match(i18n, /"late.empty": "Everyone is on time today"/);
  assert.match(i18n, /"late.empty": "ಇಂದು ಎಲ್ಲರೂ ಸಮಯಕ್ಕೆ ಬಂದಿದ್ದಾರೆ"/);
  assert.doesNotMatch(i18n, /late after/);
  assert.doesNotMatch(i18n, /15-minute grace/);
  assert.doesNotMatch(i18n, /plus grace/);

  const dashboard = readFileSync(join(here, "../pages/Dashboard.jsx"), "utf8");
  assert.match(dashboard, /LateToday/);
  assert.doesNotMatch(dashboard, /grace_minutes/);
  assert.doesNotMatch(dashboard, /dash\.lateAfter/);

  const overview = readFileSync(join(here, "../components/admin/OverviewTab.jsx"), "utf8");
  assert.match(overview, /LateToday/);
  assert.doesNotMatch(overview, /15-minute grace/);
  assert.doesNotMatch(overview, /plus grace/);

  const timings = readFileSync(join(here, "../components/admin/TimingsTab.jsx"), "utf8");
  assert.doesNotMatch(timings, /timing-grace/);
  assert.doesNotMatch(timings, /grace_minutes/);
  assert.doesNotMatch(timings, /Late grace/);
});
