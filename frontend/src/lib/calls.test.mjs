import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import {
  applyCallQuality,
  audioConstraints,
  callStatusKey,
  callsSocketUrl,
  extractDtlsFingerprint,
  formatCallDuration,
  loadCallQuality,
  mediaConstraints,
  mediaLabelKey,
  safetyCode,
  saveCallQuality,
  senderMaxBitrate,
  setSenderMaxBitrate,
  videoConstraints,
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
    "call.quality", "call.audioQuality", "call.videoQuality",
    "call.audioLow", "call.audioStandard", "call.audioHigh",
    "call.videoLow", "call.videoStandard", "call.videoHd",
  ];
  for (const key of keys) {
    const matches = i18n.split(`"${key}":`).length - 1;
    assert.equal(matches, 2, key);
  }
  assert.match(i18n, /"call.e2ee": "End-to-end encrypted"/);
  assert.match(i18n, /"call.e2ee": "ಎಂಡ್-ಟು-ಎಂಡ್ ಎನ್‌ಕ್ರಿಪ್ಟ್ ಆಗಿದೆ"/);
  assert.match(i18n, /"call.videoHd": "HD \/ 720p · ~1.5 Mbps"/);
  assert.match(i18n, /"call.audioLow": "ಕಡಿಮೆ \/ ಡೇಟಾ ಉಳಿತಾಯ · ~24 kbps"/);
});

test("quality presets map to constraints and bitrates", () => {
  assert.equal(senderMaxBitrate("audio", "low", "hd"), 24000);
  assert.equal(senderMaxBitrate("audio", "standard", "low"), 48000);
  assert.equal(senderMaxBitrate("audio", "high", "standard"), 96000);
  assert.equal(senderMaxBitrate("video", "low", "low"), 350000);
  assert.equal(senderMaxBitrate("video", "standard", "standard"), 800000);
  assert.equal(senderMaxBitrate("video", "high", "hd"), 1500000);
  assert.deepEqual(videoConstraints("low"), {
    width: { ideal: 640 }, height: { ideal: 360 }, frameRate: { ideal: 15, max: 15 },
  });
  assert.equal(videoConstraints("hd").height.ideal, 720);
  assert.equal(audioConstraints("low").sampleRate, 16000);
  assert.equal(mediaConstraints("audio", "high", "hd").video, false);
  assert.equal(mediaConstraints("video", "standard", "standard").video.height.ideal, 480);
});

test("quality preference is remembered and unknown values fall back", () => {
  const memory = new Map();
  const storage = {
    getItem: (key) => (memory.has(key) ? memory.get(key) : null),
    setItem: (key, value) => memory.set(key, value),
  };
  assert.deepEqual(loadCallQuality(storage), { audio: "standard", video: "standard" });
  saveCallQuality({ audio: "low", video: "hd" }, storage);
  assert.deepEqual(loadCallQuality(storage), { audio: "low", video: "hd" });
  saveCallQuality({ audio: "nope", video: "cinema" }, storage);
  assert.deepEqual(loadCallQuality(storage), { audio: "standard", video: "standard" });
});

test("live quality updates sender bitrate and track constraints without replacing the sender", async () => {
  const applied = [];
  const sender = {
    track: { kind: "video" },
    params: { encodings: [{}] },
    getParameters() { return this.params; },
    async setParameters(next) { this.params = next; },
  };
  const videoTrack = {
    kind: "video",
    async applyConstraints(constraints) { applied.push(constraints); },
  };
  const stream = {
    getAudioTracks: () => [],
    getVideoTracks: () => [videoTrack],
  };
  const pc = { getSenders: () => [sender] };
  await applyCallQuality({ pc, stream, audioQuality: "standard", videoQuality: "low" });
  assert.equal(sender.params.encodings[0].maxBitrate, 350000);
  assert.equal(applied[0].height.ideal, 360);
  await applyCallQuality({ pc, stream, audioQuality: "high", videoQuality: "hd" });
  assert.equal(sender.params.encodings[0].maxBitrate, 1500000);
  assert.equal(applied[1].frameRate.max, 30);
  assert.equal(await setSenderMaxBitrate(sender, 800000), true);
  assert.equal(sender.params.encodings[0].maxBitrate, 800000);
});
