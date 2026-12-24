import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import {
  callStatusKey,
  callsSocketUrl,
  extractDtlsFingerprint,
  formatCallDuration,
  mediaLabelKey,
  safetyCode,
} from "./calls.mjs";

const here = dirname(fileURLToPath(import.meta.url));

const LOCAL_SDP = "v=0\r\na=fingerprint:sha-256 AA:BB:CC:DD:EE:FF:00:11:22:33:44:55:66:77:88:99:AA:BB:CC:DD:EE:FF:00:11:22:33:44:55:66:77:88:99\r\n";
const REMOTE_SDP = "v=0\r\na=fingerprint:sha-256 11:22:33:44:55:66:77:88:99:AA:BB:CC:DD:EE:FF:00:11:22:33:44:55:66:77:88:99:AA:BB:CC:DD:EE:FF:00\r\n";

test("duration formats minutes and hours", () => {
  assert.equal(formatCallDuration(0), "0:00");
  assert.equal(formatCallDuration(65), "1:05");
  assert.equal(formatCallDuration(3661), "1:01:01");
});

test("DTLS fingerprints become a stable safety code", () => {
  assert.match(extractDtlsFingerprint(LOCAL_SDP), /^sha-256 AA:BB:/);
  const code = safetyCode(LOCAL_SDP, REMOTE_SDP);
  assert.equal(code, safetyCode(REMOTE_SDP, LOCAL_SDP));
  assert.match(code, /^[0-9A-F]{4} [0-9A-F]{4}$/);
  assert.equal(safetyCode("", REMOTE_SDP), "");
});

test("websocket URL stays same-origin when backend URL is empty", () => {
  assert.equal(
    callsSocketUrl("", { protocol: "https:", host: "kelasa.gtgroups.in" }),
    "wss://kelasa.gtgroups.in/api/calls/ws",
  );
  assert.equal(
    callsSocketUrl("http://localhost:8000", { protocol: "http:", host: "localhost:3000" }),
    "ws://localhost:8000/api/calls/ws",
  );
});

test("status and media keys map to translation ids", () => {
  assert.equal(callStatusKey("missed"), "call.statusMissed");
  assert.equal(mediaLabelKey("video"), "call.video");
  assert.equal(mediaLabelKey("audio"), "call.audio");
});

test("call copy exists in English and Kannada", () => {
  const i18n = readFileSync(join(here, "i18n.jsx"), "utf8");
  const keys = [
    "call.audio", "call.video", "call.incoming", "call.accept", "call.decline",
    "call.end", "call.mute", "call.unmute", "call.cameraOn", "call.cameraOff",
    "call.e2ee", "call.recent", "call.callback", "call.permission", "call.iceFail",
    "call.statusMissed", "call.busy", "call.ringing",
  ];
  for (const key of keys) {
    const matches = i18n.split(`"${key}":`).length - 1;
    assert.equal(matches, 2, key);
  }
  assert.match(i18n, /"call.e2ee": "End-to-end encrypted"/);
  assert.match(i18n, /"call.e2ee": "ಎಂಡ್-ಟು-ಎಂಡ್ ಎನ್‌ಕ್ರಿಪ್ಟ್ ಆಗಿದೆ"/);
});
