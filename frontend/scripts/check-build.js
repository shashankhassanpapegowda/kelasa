#!/usr/bin/env node
/**
 * Fail the build if the production bundle contains "undefined/api".
 *
 * That string is what `${process.env.REACT_APP_BACKEND_URL}/api` becomes
 * when REACT_APP_BACKEND_URL is unset at build time. The app then calls
 * a host named "undefined" on every device.
 */
const fs = require("fs");
const path = require("path");

const dir = path.join(__dirname, "..", "build", "static", "js");
const needle = "undefined/api";

if (!fs.existsSync(dir)) {
  console.error(`check-build: missing ${dir}`);
  process.exit(1);
}

const hits = [];
for (const name of fs.readdirSync(dir)) {
  const file = path.join(dir, name);
  if (!fs.statSync(file).isFile()) continue;
  if (fs.readFileSync(file).includes(needle)) hits.push(name);
}

if (hits.length) {
  console.error(
    `check-build: '${needle}' found in build/static/js (${hits.join(", ")}). ` +
      "REACT_APP_BACKEND_URL was unset at build time and baked into the bundle."
  );
  process.exit(1);
}

console.log("check-build: no 'undefined/api' in build/static/js");
