import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");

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

test("the map legend sits clear of the map credit on a solid chip", () => {
  const legend = readFileSync(join(root, "components/MapLegend.jsx"), "utf8");
  assert.match(legend, /data-testid="map-legend"/);
  assert.match(legend, /top-2/);
  assert.match(legend, /left-12/);
  assert.match(legend, /bg-white(?!\/)/);
  assert.doesNotMatch(legend, /bottom-2/);
  assert.doesNotMatch(legend, /bg-white\/90/);
  assert.match(legend, /text-\[10px\]/);
});

test("the LIVE control text is dark enough on white and the DUTY badge stays", () => {
  const live = readFileSync(join(root, "components/admin/LiveTab.jsx"), "utf8");
  assert.match(live, /text-\[#047857\]/);
  assert.match(live, /border-\[#047857\]/);
  assert.match(live, /bg-\[#00E676\] text-black/);
  assert.doesNotMatch(live, /text-\[#00E676\]/);
});
