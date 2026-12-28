import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import {
  applyCallQuality,
  audioConstraints,
  bindStreamToElement,
  callStatusKey,
  callsSocketUrl,
  connectionStatusKey,
  extractDtlsFingerprint,
  formatCallDuration,
  iceCandidateNeedsQueue,
  loadCallQuality,
  mediaConstraints,
  mediaLabelKey,
  mergeRemoteTrack,
  nextFacingMode,
  playMediaElement,
  reconnectDelayMs,
  replaceLocalVideoTrack,
  safetyCode,
  saveCallQuality,
  senderMaxBitrate,
  setSenderMaxBitrate,
  shouldMirrorLocalPreview,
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
    "call.switchCamera", "call.connecting", "call.connected", "call.reconnecting",
    "call.enableAudio", "call.cameraSwitchFail",
  ];
  for (const key of keys) {
    const matches = i18n.split(`"${key}":`).length - 1;
    assert.equal(matches, 2, key);
  }
  assert.match(i18n, /"call.e2ee": "Encrypted \(DTLS-SRTP\)"/);
  assert.match(i18n, /"call.e2ee": "ಎನ್‌ಕ್ರಿಪ್ಟ್ ಆಗಿದೆ \(DTLS-SRTP\)"/);
  assert.match(i18n, /"call.videoHd": "HD \/ 720p · ~1.5 Mbps"/);
  assert.match(i18n, /"call.audioLow": "ಕಡಿಮೆ \/ ಡೇಟಾ ಉಳಿತಾಯ · ~24 kbps"/);
  assert.match(i18n, /"call.switchCamera": "Switch camera"/);
  assert.match(i18n, /"call.switchCamera": "ಕ್ಯಾಮೆರಾ ಬದಲಿಸಿ"/);
});

test("quality presets map to constraints and bitrates", () => {
  assert.equal(senderMaxBitrate("audio", "low", "hd"), 24000);
  assert.equal(senderMaxBitrate("audio", "standard", "low"), 48000);
  assert.equal(senderMaxBitrate("audio", "high", "standard"), 96000);
  assert.equal(senderMaxBitrate("video", "low", "low"), 350000);
  assert.equal(senderMaxBitrate("video", "standard", "standard"), 800000);
  assert.equal(senderMaxBitrate("video", "high", "hd"), 1500000);
  assert.deepEqual(videoConstraints("low"), {
    width: { ideal: 640 }, height: { ideal: 360 }, frameRate: { ideal: 15 },
  });
  assert.equal(videoConstraints("hd").height.ideal, 720);
  assert.deepEqual(videoConstraints("standard", "environment").facingMode, { ideal: "environment" });
  assert.equal(audioConstraints("low").sampleRate.ideal, 16000);
  assert.equal(mediaConstraints("audio", "high", "hd").video, false);
  assert.equal(mediaConstraints("video", "standard", "standard").video.height.ideal, 480);
  assert.deepEqual(mediaConstraints("video", "standard", "standard").video.facingMode, { ideal: "user" });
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
  assert.equal(applied[1].frameRate.ideal, 30);
  assert.equal(await setSenderMaxBitrate(sender, 800000), true);
  assert.equal(sender.params.encodings[0].maxBitrate, 800000);
});

test("bitrate helper skips missing encodings and never throws", async () => {
  const sender = {
    getParameters() { return {}; },
    async setParameters() { throw new Error("should not set empty encodings"); },
  };
  assert.equal(await setSenderMaxBitrate(sender, 350000), false);
  const throwing = {
    getParameters() { return { encodings: [{}] }; },
    async setParameters() { throw new Error("mobile rejected maxBitrate"); },
  };
  assert.equal(await setSenderMaxBitrate(throwing, 350000), false);
});

test("ICE candidates queue until a remote description exists", () => {
  assert.equal(iceCandidateNeedsQueue(null), true);
  assert.equal(iceCandidateNeedsQueue({}), true);
  assert.equal(iceCandidateNeedsQueue({ remoteDescription: { type: "offer" } }), false);
});

test("remote tracks merge into one stream for later element attachment", () => {
  const audio = { id: "a1", kind: "audio" };
  const video = { id: "v1", kind: "video" };
  const first = mergeRemoteTrack(null, audio, { getTracks: () => [audio] });
  const second = mergeRemoteTrack(first, video, null);
  const ids = second.getTracks().map(track => track.id).sort();
  assert.deepEqual(ids, ["a1", "v1"]);
  const again = mergeRemoteTrack(second, audio, { getTracks: () => [audio, video] });
  assert.equal(again.getTracks().length, 2);
});

test("media elements bind a stored remote stream when they mount later", async () => {
  const stream = { id: "remote" };
  const element = {
    srcObject: null,
    muted: true,
    playCalls: 0,
    setAttribute() {},
    async play() { this.playCalls += 1; },
  };
  assert.equal(bindStreamToElement(null, stream, { muted: false }), false);
  assert.equal(bindStreamToElement(element, stream, { muted: false }), true);
  assert.equal(element.srcObject, stream);
  assert.equal(element.muted, false);
  assert.equal(await playMediaElement(element), true);
  assert.equal(element.playCalls, 1);
  const blocked = { async play() { throw new Error("NotAllowedError"); } };
  assert.equal(await playMediaElement(blocked), false);
});

test("camera switch toggles facing mode, mirrors only the front camera, and replaces the sender track", async () => {
  assert.equal(nextFacingMode("user"), "environment");
  assert.equal(nextFacingMode("environment"), "user");
  assert.equal(shouldMirrorLocalPreview("user"), true);
  assert.equal(shouldMirrorLocalPreview("environment"), false);
  const oldTrack = { id: "front", kind: "video" };
  const newTrack = { id: "rear", kind: "video" };
  const tracks = [oldTrack];
  const stream = {
    getTracks: () => tracks,
    removeTrack(track) { const i = tracks.indexOf(track); if (i >= 0) tracks.splice(i, 1); },
    addTrack(track) { tracks.push(track); },
  };
  let replaced = null;
  const sender = {
    track: oldTrack,
    async replaceTrack(track) { replaced = track; this.track = track; },
  };
  const pc = { getSenders: () => [sender] };
  await replaceLocalVideoTrack({ pc, stream, oldTrack, newTrack });
  assert.equal(replaced, newTrack);
  assert.deepEqual(tracks, [newTrack]);
});

test("connection labels and reconnect backoff stay bounded", () => {
  assert.equal(connectionStatusKey("checking", "connecting"), "call.connecting");
  assert.equal(connectionStatusKey("connected", "connected"), "call.connected");
  assert.equal(connectionStatusKey("disconnected", "connected"), "call.reconnecting");
  assert.equal(connectionStatusKey("failed", "failed"), "call.reconnecting");
  assert.equal(reconnectDelayMs(0), 1000);
  assert.equal(reconnectDelayMs(1), 2000);
  assert.equal(reconnectDelayMs(8), 15000);
});

test("call provider keeps remote media across overlay mounts and serializes signaling", () => {
  const provider = readFileSync(join(here, "CallProvider.jsx"), "utf8");
  const overlay = readFileSync(join(here, "../components/CallOverlay.jsx"), "utf8");
  assert.match(provider, /remoteStreamRef/);
  assert.match(provider, /peerReadyRef/);
  assert.match(provider, /iceCandidateNeedsQueue/);
  assert.match(provider, /replaceLocalVideoTrack/);
  assert.match(provider, /prepareMedia/);
  assert.match(provider, /signalChainRef/);
  assert.match(provider, /reconnectDelayMs/);
  assert.match(overlay, /data-testid="remote-audio"/);
  assert.match(overlay, /data-testid="call-switch-camera"/);
  assert.match(overlay, /playsInline/);
  assert.match(overlay, /call-connection-status/);
});
