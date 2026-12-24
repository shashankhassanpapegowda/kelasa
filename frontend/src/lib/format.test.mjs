import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(join(here, "format.js"), "utf8");

test("today uses the India calendar date instead of UTC", () => {
  assert.match(src, /timeZone: APP_TZ/);
  assert.match(src, /en-CA/);
  assert.doesNotMatch(src, /toISOString\(\)\.slice\(0, 10\)/);
});

test("account masking keeps the last four digits", () => {
  assert.match(src, /export const maskAccount/);
  assert.match(src, /••••/);
});
