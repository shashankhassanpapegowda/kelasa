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
