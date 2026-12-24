/** Pure helpers for 1:1 WebRTC calls. UI and tests share these. */

export function formatCallDuration(totalSeconds) {
  const seconds = Math.max(0, Math.floor(Number(totalSeconds) || 0));
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const rest = seconds % 60;
  const pad = (n) => String(n).padStart(2, "0");
  if (hours) return `${hours}:${pad(minutes)}:${pad(rest)}`;
  return `${minutes}:${pad(rest)}`;
}

export function extractDtlsFingerprint(sdp) {
  const text = typeof sdp === "string" ? sdp : (sdp && sdp.sdp) || "";
  const match = text.match(/a=fingerprint:(\S+)\s+([0-9A-Fa-f:]+)/);
  if (!match) return "";
  return `${match[1].toLowerCase()} ${match[2].toUpperCase()}`;
}

export function safetyCode(localSdp, remoteSdp) {
  const left = extractDtlsFingerprint(localSdp);
  const right = extractDtlsFingerprint(remoteSdp);
  if (!left || !right) return "";
  const joined = [left, right].sort().join("|");
  let hash = 2166136261;
  for (let i = 0; i < joined.length; i += 1) {
    hash ^= joined.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  const hex = (hash >>> 0).toString(16).toUpperCase().padStart(8, "0");
  return `${hex.slice(0, 4)} ${hex.slice(4)}`;
}

export function callsSocketUrl(backendUrl, loc) {
  const locationLike = loc || (typeof window !== "undefined" ? window.location : { protocol: "https:", host: "localhost" });
  const raw = (backendUrl || "").replace(/\/$/, "");
  if (raw) {
    const url = new URL(raw, `${locationLike.protocol}//${locationLike.host}`);
    url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
    url.pathname = `${url.pathname.replace(/\/$/, "")}/api/calls/ws`.replace(/\/{2,}/g, "/");
    url.search = "";
    url.hash = "";
    return url.toString();
  }
  const proto = locationLike.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${locationLike.host}/api/calls/ws`;
}

export function callStatusKey(status) {
  if (status === "answered") return "call.statusAnswered";
  if (status === "missed") return "call.statusMissed";
  if (status === "declined") return "call.statusDeclined";
  if (status === "cancelled") return "call.statusCancelled";
  return "call.statusUnknown";
}

export function mediaLabelKey(media) {
  return media === "video" ? "call.video" : "call.audio";
}

export function initials(name) {
  const trimmed = String(name || "").trim();
  return trimmed ? trimmed[0].toUpperCase() : "?";
}

export const CALL_QUALITY_KEY = "kelasa_call_quality";

export const AUDIO_QUALITY_PRESETS = {
  low: { id: "low", bitrate: 24000, labelKey: "call.audioLow" },
  standard: { id: "standard", bitrate: 48000, labelKey: "call.audioStandard" },
  high: { id: "high", bitrate: 96000, labelKey: "call.audioHigh" },
};

export const VIDEO_QUALITY_PRESETS = {
  low: { id: "low", width: 640, height: 360, frameRate: 15, bitrate: 350000, labelKey: "call.videoLow" },
  standard: { id: "standard", width: 854, height: 480, frameRate: 24, bitrate: 800000, labelKey: "call.videoStandard" },
  hd: { id: "hd", width: 1280, height: 720, frameRate: 30, bitrate: 1500000, labelKey: "call.videoHd" },
};

export function normalizeAudioQuality(value) {
  return AUDIO_QUALITY_PRESETS[value] ? value : "standard";
}

export function normalizeVideoQuality(value) {
  return VIDEO_QUALITY_PRESETS[value] ? value : "standard";
}

export function audioQualityPreset(value) {
  return AUDIO_QUALITY_PRESETS[normalizeAudioQuality(value)];
}

export function videoQualityPreset(value) {
  return VIDEO_QUALITY_PRESETS[normalizeVideoQuality(value)];
}

export function audioConstraints(quality) {
  const preset = audioQualityPreset(quality);
  return {
    echoCancellation: true,
    noiseSuppression: true,
    autoGainControl: true,
    channelCount: { ideal: 1 },
    sampleRate: { ideal: preset.id === "low" ? 16000 : 48000 },
  };
}

export function videoConstraints(quality, facingMode) {
  const preset = videoQualityPreset(quality);
  const constraints = {
    width: { ideal: preset.width },
    height: { ideal: preset.height },
    frameRate: { ideal: preset.frameRate },
  };
  if (facingMode) constraints.facingMode = { ideal: facingMode };
  return constraints;
}

export function mediaConstraints(media, audioQuality, videoQuality, facingMode = "user") {
  return {
    audio: audioConstraints(audioQuality),
    video: media === "video" ? videoConstraints(videoQuality, facingMode) : false,
  };
}

export function fallbackMediaConstraints(media, facingMode = "user") {
  return {
    audio: true,
    video: media === "video" ? { facingMode: { ideal: facingMode || "user" } } : false,
  };
}

export function nextFacingMode(current) {
  return current === "environment" ? "user" : "environment";
}

export function shouldMirrorLocalPreview(facingMode) {
  return facingMode !== "environment";
}

export function reconnectDelayMs(attempt) {
  const n = Math.max(0, Math.floor(Number(attempt) || 0));
  return Math.min(15000, 1000 * (2 ** n));
}

export function connectionStatusKey(iceState, connectionState) {
  const ice = String(iceState || "");
  const conn = String(connectionState || "");
  if (ice === "failed" || conn === "failed" || ice === "disconnected" || conn === "disconnected") {
    return "call.reconnecting";
  }
  if (ice === "connected" || ice === "completed" || conn === "connected") {
    return "call.connected";
  }
  return "call.connecting";
}

export function iceCandidateNeedsQueue(pc) {
  return !pc || !pc.remoteDescription;
}

export function mergeRemoteTrack(stream, track, inboundStream) {
  const MediaStreamCtor = typeof MediaStream === "function" ? MediaStream : null;
  const next = stream || (MediaStreamCtor ? new MediaStreamCtor() : { tracks: [], getTracks() { return this.tracks; }, addTrack(item) { this.tracks.push(item); } });
  const existing = () => (next.getTracks ? next.getTracks() : next.tracks || []);
  const add = (item) => {
    if (!item) return;
    if (existing().some(row => row === item || (row.id && item.id && row.id === item.id))) return;
    next.addTrack(item);
  };
  if (inboundStream?.getTracks) inboundStream.getTracks().forEach(add);
  add(track);
  return next;
}

export function bindStreamToElement(element, stream, { muted } = {}) {
  if (!element) return false;
  if (element.srcObject !== stream) element.srcObject = stream || null;
  if (typeof muted === "boolean") element.muted = muted;
  try { element.autoplay = true; } catch { /* some engines freeze this */ }
  try { element.playsInline = true; } catch { /* ignore */ }
  if (element.setAttribute) {
    element.setAttribute("autoplay", "");
    element.setAttribute("playsinline", "");
    element.setAttribute("webkit-playsinline", "");
  }
  return true;
}

export async function playMediaElement(element) {
  if (!element?.play) return true;
  try {
    await element.play();
    return true;
  } catch {
    return false;
  }
}

export function findVideoSender(pc, track) {
  const senders = pc?.getSenders?.() || [];
  return senders.find(sender => sender.track && track && sender.track === track)
    || senders.find(sender => sender.track?.kind === "video")
    || senders.find(sender => !sender.track)
    || null;
}

export async function replaceLocalVideoTrack({ pc, stream, oldTrack, newTrack } = {}) {
  const sender = findVideoSender(pc, oldTrack);
  if (sender?.replaceTrack && newTrack) await sender.replaceTrack(newTrack);
  if (stream && oldTrack) {
    try { stream.removeTrack(oldTrack); } catch { /* already removed */ }
  }
  if (stream && newTrack) {
    const present = stream.getTracks?.().some(row => row === newTrack || (row.id && newTrack.id && row.id === newTrack.id));
    if (!present) stream.addTrack(newTrack);
  }
  return sender;
}

export function senderMaxBitrate(kind, audioQuality, videoQuality) {
  if (kind === "audio") return audioQualityPreset(audioQuality).bitrate;
  if (kind === "video") return videoQualityPreset(videoQuality).bitrate;
  return 0;
}

export function loadCallQuality(storage) {
  const store = storage || (typeof localStorage !== "undefined" ? localStorage : null);
  try {
    const raw = JSON.parse(store?.getItem(CALL_QUALITY_KEY) || "{}");
    return {
      audio: normalizeAudioQuality(raw.audio),
      video: normalizeVideoQuality(raw.video),
    };
  } catch {
    return { audio: "standard", video: "standard" };
  }
}

export function saveCallQuality(quality, storage) {
  const store = storage || (typeof localStorage !== "undefined" ? localStorage : null);
  const next = {
    audio: normalizeAudioQuality(quality?.audio),
    video: normalizeVideoQuality(quality?.video),
  };
  try { store?.setItem(CALL_QUALITY_KEY, JSON.stringify(next)); } catch { /* private mode */ }
  return next;
}

export async function setSenderMaxBitrate(sender, maxBitrate) {
  if (!sender?.getParameters || !sender?.setParameters || !maxBitrate) return false;
  try {
    const params = sender.getParameters() || {};
    if (!params.encodings || !params.encodings.length) return false;
    const encodings = params.encodings.map(row => ({ ...row }));
    encodings[0] = { ...encodings[0], maxBitrate };
    params.encodings = encodings;
    await sender.setParameters(params);
    return true;
  } catch {
    return false;
  }
}

export async function applyCallQuality({ pc, stream, audioQuality, videoQuality, facingMode } = {}) {
  const audioTrack = stream?.getAudioTracks?.()[0];
  const videoTrack = stream?.getVideoTracks?.()[0];
  if (audioTrack?.applyConstraints) {
    try { await audioTrack.applyConstraints(audioConstraints(audioQuality)); } catch { /* device may ignore audio caps */ }
  }
  if (videoTrack?.applyConstraints) {
    try { await videoTrack.applyConstraints(videoConstraints(videoQuality, facingMode)); } catch { /* keep the current camera mode */ }
  }
  if (!pc?.getSenders) return;
  for (const sender of pc.getSenders()) {
    const kind = sender.track?.kind;
    if (kind !== "audio" && kind !== "video") continue;
    await setSenderMaxBitrate(sender, senderMaxBitrate(kind, audioQuality, videoQuality));
  }
}
