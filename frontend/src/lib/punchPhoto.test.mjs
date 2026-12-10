import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { assessFace, keepPunchPhoto, matchPercent } from "./punchPhoto.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const clean = { match_score: 0.22, confidence: 0.93, liveness_passed: true };

test("a clean face check is not stored as a JPEG", () => {
  const decision = assessFace(clean);
  assert.equal(decision.verified, true);
  assert.equal(decision.store_photo, false);
  assert.equal(keepPunchPhoto(clean), false);
  assert.equal(decision.liveness, "passed");
  assert.equal(matchPercent(clean), 93);
});

test("borderline, failed liveness, low light and needs-review keep the JPEG", () => {
  for (const face of [
    { match_score: 0.5, liveness_passed: true },
    { match_score: 0.2, liveness_passed: false },
    { match_score: 0.2, liveness_passed: true, low_light: true },
    { match_score: 0.2, liveness: "passed", needs_review: true },
    { match_score: 0.2, liveness_passed: true, flagged: true, reason: "close to another employee" },
    { liveness_passed: true },
  ]) {
    const decision = assessFace(face);
    assert.equal(decision.store_photo, true, JSON.stringify(face));
    assert.equal(decision.verified, false);
    assert.equal(keepPunchPhoto(face), true);
  }
  assert.match(assessFace({ match_score: 0.5, liveness_passed: true }).reason, /borderline match/);
  assert.match(assessFace({ match_score: 0.2, liveness_passed: false }).reason, /liveness failed/);
  assert.match(assessFace({ match_score: 0.2, liveness_passed: true, low_light: true }).reason, /low light/);
  assert.match(assessFace({ match_score: 0.9, liveness_passed: true }).reason, /face mismatch/);
});

test("a punch with no face check still keeps the photo", () => {
  assert.equal(keepPunchPhoto(null), true);
  assert.equal(keepPunchPhoto(undefined), true);
  assert.equal(assessFace(null).recorded, false);
});

test("the offline queue skips the JPEG only for a clean check", () => {
  const src = readFileSync(join(here, "offlinePunch.jsx"), "utf8");
  assert.match(src, /keepPunchPhoto/);
  assert.match(src, /if \(keepPhoto\) queued\.image_b64 = image_b64/);
  assert.match(src, /if \(keepPunchPhoto\(item\.face\)\) body\.image_b64 = item\.image_b64/);
  const i18n = readFileSync(join(here, "i18n.jsx"), "utf8");
  assert.match(i18n, /"face\.verified": "Face verified"/);
  assert.match(i18n, /"face\.verified": "ಮುಖ ದೃಢಪಟ್ಟಿದೆ"/);
});
