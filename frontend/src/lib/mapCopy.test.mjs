import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const src = readFileSync(new URL("./i18n.jsx", import.meta.url), "utf8");

test("new map copy exists in English and Kannada", () => {
  for (const key of [
    "dash.liveFix",
    "dash.gpsWeak",
    "dash.screenOn",
    "map.start",
    "map.end",
    "map.gap",
    "map.accuracy",
    "map.legendTrack",
    "map.legendGap",
    "map.legendAccuracy",
    "map.hidden",
    "map.notDrawn",
  ]) {
    const count = src.split(`"${key}"`).length - 1;
    assert.equal(count, 2, key);
  }
});
