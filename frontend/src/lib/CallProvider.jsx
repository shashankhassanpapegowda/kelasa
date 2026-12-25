import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { api, API } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import {
  applyCallQuality,
  bindStreamToElement,
  callsSocketUrl,
  connectionStatusKey,
  fallbackMediaConstraints,
  findVideoSender,
  iceCandidateNeedsQueue,
  loadCallQuality,
  mediaConstraints,
  mergeRemoteTrack,
  nextFacingMode,
  playMediaElement,
  reconnectDelayMs,
  replaceLocalVideoTrack,
  safetyCode,
  saveCallQuality,
  videoConstraints,
} from "@/lib/calls.mjs";
import { ActiveCallOverlay, IncomingCallOverlay, OutgoingCallOverlay } from "@/components/CallOverlay";

const CallContext = createContext(null);
const PING_MS = 25000;
const PONG_WAIT_MS = 60000;

function startRingtone() {
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  if (!AudioCtx) return { stop() {} };
  const ctx = new AudioCtx();
  let stopped = false;
  const beep = (when, freq) => {
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sine";
    osc.frequency.value = freq;
    gain.gain.setValueAtTime(0.0001, when);
    gain.gain.exponentialRampToValueAtTime(0.12, when + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.0001, when + 0.35);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(when);
    osc.stop(when + 0.4);
  };
  const loop = () => {
    if (stopped) return;
    const now = ctx.currentTime;
    beep(now, 880);
    beep(now + 0.45, 698);
    timer = window.setTimeout(loop, 1800);
  };
  let timer = window.setTimeout(loop, 0);
  ctx.resume?.().catch(() => {});
  return {
    stop() {
      stopped = true;
      window.clearTimeout(timer);
      ctx.close().catch(() => {});
    },
  };
}

async function acquireCallMedia(media, quality, facingMode) {
  const attempts = [
    mediaConstraints(media, quality.audio, quality.video, facingMode),
    fallbackMediaConstraints(media, facingMode),
    { audio: true, video: media === "video" },
  ];
  let lastError;
  for (const constraints of attempts) {
    try {
      return await navigator.mediaDevices.getUserMedia(constraints);
    } catch (err) {
      lastError = err;
      if (err && (err.name === "NotAllowedError" || err.name === "PermissionDeniedError")) throw err;
    }
  }
  throw lastError;
}

export function CallProvider({ children }) {
  const { user } = useAuth();
  const { t } = useI18n();
  const [incoming, setIncoming] = useState(null);
  const [outgoing, setOutgoing] = useState(null);
  const [active, setActive] = useState(null);
  const [duration, setDuration] = useState(0);
  const [muted, setMuted] = useState(false);
  const [cameraOff, setCameraOff] = useState(false);
  const [facingMode, setFacingMode] = useState("user");
  const [switchingCamera, setSwitchingCamera] = useState(false);
  const [error, setError] = useState("");
  const [safety, setSafety] = useState("");
  const [connectionKey, setConnectionKey] = useState("call.connecting");
  const [needsAudioTap, setNeedsAudioTap] = useState(false);
  const [quality, setQualityState] = useState(() => loadCallQuality());

  const wsRef = useRef(null);
  const pcRef = useRef(null);
  const localStreamRef = useRef(null);
  const remoteStreamRef = useRef(null);
  const pendingMediaRef = useRef(null);
  const iceQueueRef = useRef([]);
  const ringtoneRef = useRef(null);
  const localVideoRef = useRef(null);
  const remoteVideoRef = useRef(null);
  const remoteAudioRef = useRef(null);
  const activeRef = useRef(null);
  const outgoingRef = useRef(null);
  const incomingRef = useRef(null);
  const makingOfferRef = useRef(false);
  const handleSignalRef = useRef(null);
  const qualityRef = useRef(quality);
  const facingRef = useRef(facingMode);
  const cameraOffRef = useRef(cameraOff);
  const mutedRef = useRef(muted);
  const peerReadyRef = useRef(null);
  const iceRestartTimerRef = useRef(null);
  const iceRestartCountRef = useRef(0);
  const signalChainRef = useRef(Promise.resolve());
  const lastPongRef = useRef(Date.now());

  activeRef.current = active;
  outgoingRef.current = outgoing;
  incomingRef.current = incoming;
  qualityRef.current = quality;
  facingRef.current = facingMode;
  cameraOffRef.current = cameraOff;
  mutedRef.current = muted;

  const stopRingtone = useCallback(() => {
    ringtoneRef.current?.stop();
    ringtoneRef.current = null;
  }, []);

  const playRingtone = useCallback(() => {
    stopRingtone();
    try { ringtoneRef.current = startRingtone(); } catch { /* autoplay may wait for a tap */ }
  }, [stopRingtone]);

  const send = useCallback((payload) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(payload));
  }, []);

  const stopPendingMedia = useCallback(() => {
    const pending = pendingMediaRef.current;
    pendingMediaRef.current = null;
    if (!pending?.streamPromise) return;
    pending.streamPromise.then(stream => {
      if (stream && stream !== localStreamRef.current) stream.getTracks().forEach(track => track.stop());
    }).catch(() => {});
  }, []);

  const prepareMedia = useCallback((media) => {
    stopPendingMedia();
    const facing = media === "video" ? "user" : undefined;
    pendingMediaRef.current = {
      media,
      streamPromise: acquireCallMedia(media, qualityRef.current, facing),
    };
    return pendingMediaRef.current.streamPromise;
  }, [stopPendingMedia]);

  const playRemoteMedia = useCallback(async () => {
    const audioOk = await playMediaElement(remoteAudioRef.current);
    const videoOk = remoteVideoRef.current ? await playMediaElement(remoteVideoRef.current) : true;
    setNeedsAudioTap(!(audioOk && videoOk));
  }, []);

  const bindLocalPreview = useCallback(() => {
    const element = localVideoRef.current;
    const stream = localStreamRef.current;
    if (!element || !stream) return;
    bindStreamToElement(element, stream, { muted: true });
    playMediaElement(element);
  }, []);

  const bindRemoteMedia = useCallback(() => {
    const stream = remoteStreamRef.current;
    if (!stream) return;
    if (remoteVideoRef.current) bindStreamToElement(remoteVideoRef.current, stream, { muted: true });
    if (remoteAudioRef.current) bindStreamToElement(remoteAudioRef.current, stream, { muted: false });
    playRemoteMedia();
  }, [playRemoteMedia]);

  const attachRemoteTrack = useCallback((track, inboundStream) => {
    remoteStreamRef.current = mergeRemoteTrack(remoteStreamRef.current, track, inboundStream);
    bindRemoteMedia();
  }, [bindRemoteMedia]);

  const clearIceRestart = useCallback(() => {
    if (iceRestartTimerRef.current) {
      window.clearTimeout(iceRestartTimerRef.current);
      iceRestartTimerRef.current = null;
    }
  }, []);

  const cleanupMedia = useCallback(() => {
    clearIceRestart();
    pcRef.current?.close();
    pcRef.current = null;
    peerReadyRef.current = null;
    localStreamRef.current?.getTracks().forEach(track => track.stop());
    localStreamRef.current = null;
    remoteStreamRef.current = null;
    stopPendingMedia();
    iceQueueRef.current = [];
    makingOfferRef.current = false;
    iceRestartCountRef.current = 0;
    if (localVideoRef.current) localVideoRef.current.srcObject = null;
    if (remoteVideoRef.current) remoteVideoRef.current.srcObject = null;
    if (remoteAudioRef.current) remoteAudioRef.current.srcObject = null;
    setMuted(false);
    setCameraOff(false);
    setFacingMode("user");
    setSwitchingCamera(false);
    setSafety("");
    setError("");
    setConnectionKey("call.connecting");
    setNeedsAudioTap(false);
  }, [clearIceRestart, stopPendingMedia]);

  const resetCallUi = useCallback(() => {
    stopRingtone();
    cleanupMedia();
    activeRef.current = null;
    outgoingRef.current = null;
    incomingRef.current = null;
    setIncoming(null);
    setOutgoing(null);
    setActive(null);
    setDuration(0);
    window.dispatchEvent(new Event("kelasa-call-ended"));
  }, [cleanupMedia, stopRingtone]);

  const updateConnectionState = useCallback((pc) => {
    if (!pc) return;
    const key = connectionStatusKey(pc.iceConnectionState, pc.connectionState);
    setConnectionKey(key);
    if (key === "call.connected") {
      iceRestartCountRef.current = 0;
      clearIceRestart();
      setError(prev => (prev === t("call.iceFail") ? "" : prev));
    }
  }, [clearIceRestart, t]);

  const flushIce = useCallback(async (pc) => {
    const queued = iceQueueRef.current.splice(0);
    for (const candidate of queued) {
      try { await pc.addIceCandidate(candidate); } catch { /* stale candidate */ }
    }
  }, []);

  const updateSafety = useCallback((pc) => {
    const local = pc.localDescription;
    const remote = pc.remoteDescription;
    setSafety(safetyCode(local, remote));
  }, []);

  const restartIce = useCallback(async () => {
    const pc = pcRef.current;
    const session = activeRef.current;
    if (!pc || !session || session.role !== "caller") return;
    if (makingOfferRef.current) return;
    if (iceRestartCountRef.current >= 3) {
      setError(t("call.iceFail"));
      return;
    }
    makingOfferRef.current = true;
    iceRestartCountRef.current += 1;
    setConnectionKey("call.reconnecting");
    try {
      const offer = await pc.createOffer({ iceRestart: true });
      await pc.setLocalDescription(offer);
      send({ type: "webrtc.offer", call_id: session.call_id, sdp: pc.localDescription });
    } catch {
      setError(t("call.iceFail"));
    } finally {
      makingOfferRef.current = false;
    }
  }, [send, t]);

  const scheduleIceRestart = useCallback((pc) => {
    if (!pc || iceRestartTimerRef.current) return;
    const failed = pc.iceConnectionState === "failed" || pc.connectionState === "failed";
    iceRestartTimerRef.current = window.setTimeout(() => {
      iceRestartTimerRef.current = null;
      const current = pcRef.current;
      if (!current) return;
      const ice = current.iceConnectionState;
      const conn = current.connectionState;
      if (ice === "connected" || ice === "completed" || conn === "connected") return;
      restartIce();
    }, failed ? 400 : 2500);
  }, [restartIce]);

  const ensurePeer = useCallback(async (media) => {
    if (peerReadyRef.current) return peerReadyRef.current;
    peerReadyRef.current = (async () => {
      let iceServers = [{ urls: "stun:stun.l.google.com:19302" }];
      try {
        const res = await api.get("/calls/ice-config");
        if (Array.isArray(res.data?.iceServers) && res.data.iceServers.length) iceServers = res.data.iceServers;
      } catch { /* default STUN still works on many networks */ }
      const pc = new RTCPeerConnection({ iceServers });
      pcRef.current = pc;
      pc.onicecandidate = (event) => {
        const callId = activeRef.current?.call_id;
        if (!event.candidate || !callId) return;
        const candidate = event.candidate.toJSON ? event.candidate.toJSON() : event.candidate;
        send({ type: "webrtc.ice", call_id: callId, candidate });
      };
      pc.ontrack = (event) => {
        attachRemoteTrack(event.track, event.streams && event.streams[0]);
      };
      pc.oniceconnectionstatechange = () => {
        updateConnectionState(pc);
        const ice = pc.iceConnectionState;
        if (ice === "disconnected" || ice === "failed") scheduleIceRestart(pc);
      };
      pc.onconnectionstatechange = () => {
        updateConnectionState(pc);
        const state = pc.connectionState;
        if (state === "disconnected" || state === "failed") scheduleIceRestart(pc);
      };
      try {
        const pending = pendingMediaRef.current;
        const stream = pending?.streamPromise
          ? await pending.streamPromise
          : await acquireCallMedia(media, qualityRef.current, media === "video" ? facingRef.current : undefined);
        pendingMediaRef.current = null;
        localStreamRef.current = stream;
        stream.getAudioTracks().forEach(track => { track.enabled = !mutedRef.current; });
        stream.getVideoTracks().forEach(track => { track.enabled = !cameraOffRef.current; });
        stream.getTracks().forEach(track => pc.addTrack(track, stream));
        bindLocalPreview();
        await applyCallQuality({
          pc, stream,
          audioQuality: qualityRef.current.audio,
          videoQuality: qualityRef.current.video,
          facingMode: facingRef.current,
        });
      } catch (err) {
        const denied = err && (err.name === "NotAllowedError" || err.name === "PermissionDeniedError");
        setError(denied ? t("call.permission") : t("call.mediaFail"));
      }
      return pc;
    })();
    try {
      return await peerReadyRef.current;
    } catch (err) {
      peerReadyRef.current = null;
      throw err;
    }
  }, [attachRemoteTrack, bindLocalPreview, scheduleIceRestart, send, t, updateConnectionState]);

  const beginMedia = useCallback(async (session) => {
    const pc = await ensurePeer(session.media);
    if (!localStreamRef.current) return;
    if (session.role === "caller" && !makingOfferRef.current) {
      makingOfferRef.current = true;
      try {
        const offer = await pc.createOffer();
        await pc.setLocalDescription(offer);
        send({ type: "webrtc.offer", call_id: session.call_id, sdp: pc.localDescription });
        await applyCallQuality({
          pc, stream: localStreamRef.current,
          audioQuality: qualityRef.current.audio,
          videoQuality: qualityRef.current.video,
          facingMode: facingRef.current,
        });
        updateSafety(pc);
      } finally {
        makingOfferRef.current = false;
      }
    }
  }, [ensurePeer, send, updateSafety]);

  const handleSignal = useCallback(async (message) => {
    const type = message?.type;
    if (type === "ready") return;
    if (type === "pong") {
      lastPongRef.current = Date.now();
      return;
    }
    if (type === "error") {
      toast.error(message.detail || t("call.failed"));
      if (outgoingRef.current && !activeRef.current) {
        stopRingtone();
        stopPendingMedia();
        outgoingRef.current = null;
        setOutgoing(null);
      }
      return;
    }
    if (type === "call.busy") {
      toast.error(t("call.busy"));
      stopRingtone();
      stopPendingMedia();
      outgoingRef.current = null;
      setOutgoing(null);
      return;
    }
    if (type === "call.incoming") {
      if (incomingRef.current?.call_id === message.call_id) return;
      if (activeRef.current || outgoingRef.current || incomingRef.current) {
        send({ type: "call.busy", call_id: message.call_id });
        return;
      }
      incomingRef.current = message;
      setIncoming(message);
      playRingtone();
      send({ type: "call.ringing", call_id: message.call_id });
      return;
    }
    if (type === "call.ringing") {
      setOutgoing(prev => {
        const next = prev ? { ...prev, call_id: message.call_id, name: message.to_name || prev.name, avatarPath: message.to_avatar || prev.avatarPath } : prev;
        outgoingRef.current = next;
        return next;
      });
      playRingtone();
      return;
    }
    if (type === "call.accepted") {
      if (activeRef.current?.call_id === message.call_id && pcRef.current) return;
      stopRingtone();
      incomingRef.current = null;
      outgoingRef.current = null;
      activeRef.current = message;
      setIncoming(null);
      setOutgoing(null);
      setActive(message);
      setDuration(0);
      setConnectionKey("call.connecting");
      await beginMedia(message);
      bindLocalPreview();
      bindRemoteMedia();
      return;
    }
    if (type === "webrtc.offer") {
      const session = activeRef.current;
      if (!session) return;
      const pc = await ensurePeer(session.media);
      if (!localStreamRef.current) return;
      try {
        await pc.setRemoteDescription(message.sdp);
        await flushIce(pc);
        const answer = await pc.createAnswer();
        await pc.setLocalDescription(answer);
        send({ type: "webrtc.answer", call_id: session.call_id, sdp: pc.localDescription });
        await applyCallQuality({
          pc, stream: localStreamRef.current,
          audioQuality: qualityRef.current.audio,
          videoQuality: qualityRef.current.video,
          facingMode: facingRef.current,
        });
        updateSafety(pc);
        bindRemoteMedia();
      } catch {
        setError(t("call.iceFail"));
      }
      return;
    }
    if (type === "webrtc.answer") {
      const pc = pcRef.current;
      if (!pc) return;
      try {
        await pc.setRemoteDescription(message.sdp);
        await flushIce(pc);
        await applyCallQuality({
          pc, stream: localStreamRef.current,
          audioQuality: qualityRef.current.audio,
          videoQuality: qualityRef.current.video,
          facingMode: facingRef.current,
        });
        updateSafety(pc);
        bindRemoteMedia();
      } catch {
        setError(t("call.iceFail"));
      }
      return;
    }
    if (type === "webrtc.ice") {
      const pc = pcRef.current;
      if (!message.candidate) return;
      if (iceCandidateNeedsQueue(pc)) {
        iceQueueRef.current.push(message.candidate);
        return;
      }
      try { await pc.addIceCandidate(message.candidate); } catch { /* ignore */ }
      return;
    }
    if (type === "call.declined" || type === "call.cancelled" || type === "call.missed" || type === "call.ended") {
      if (type === "call.declined") toast.message(t("call.declined"));
      if (type === "call.missed") toast.message(t("call.missed"));
      if (type === "call.cancelled" && incomingRef.current) toast.message(t("call.cancelled"));
      resetCallUi();
    }
  }, [beginMedia, bindLocalPreview, bindRemoteMedia, ensurePeer, flushIce, playRingtone, resetCallUi, send, stopPendingMedia, stopRingtone, t, updateSafety]);

  handleSignalRef.current = handleSignal;

  useEffect(() => {
    if (!user || user.must_change_password) return undefined;
    let closed = false;
    let retry;
    let attempt = 0;
    const connect = () => {
      if (closed) return;
      const url = callsSocketUrl(process.env.REACT_APP_BACKEND_URL || "", window.location);
      const ws = new WebSocket(url);
      wsRef.current = ws;
      ws.onopen = () => {
        attempt = 0;
        lastPongRef.current = Date.now();
      };
      ws.onmessage = (event) => {
        let payload;
        try { payload = JSON.parse(event.data); } catch { return; }
        signalChainRef.current = signalChainRef.current
          .then(() => handleSignalRef.current?.(payload))
          .catch(() => {});
      };
      ws.onclose = () => {
        if (closed) return;
        const delay = reconnectDelayMs(attempt);
        attempt += 1;
        retry = window.setTimeout(connect, delay);
      };
    };
    connect();
    const ping = window.setInterval(() => {
      const ws = wsRef.current;
      if (!ws || ws.readyState !== WebSocket.OPEN) return;
      if (Date.now() - lastPongRef.current > PONG_WAIT_MS) {
        try { ws.close(); } catch { /* reconnect on close */ }
        return;
      }
      send({ type: "ping" });
    }, PING_MS);
    return () => {
      closed = true;
      window.clearInterval(ping);
      window.clearTimeout(retry);
      const ws = wsRef.current;
      wsRef.current = null;
      if (ws) {
        ws.onclose = null;
        ws.onerror = null;
        ws.onmessage = null;
        if (ws.readyState === WebSocket.CONNECTING) {
          ws.onopen = () => { try { ws.close(); } catch { /* already closing */ } };
        } else {
          try { ws.close(); } catch { /* already closed */ }
        }
      }
      resetCallUi();
    };
  }, [user, resetCallUi, send]);

  useEffect(() => {
    if (!active) return undefined;
    const started = Date.now();
    const id = window.setInterval(() => setDuration(Math.floor((Date.now() - started) / 1000)), 1000);
    return () => window.clearInterval(id);
  }, [active]);

  useEffect(() => {
    bindLocalPreview();
    bindRemoteMedia();
  }, [active, cameraOff, facingMode, bindLocalPreview, bindRemoteMedia]);

  const setLocalVideoNode = useCallback((node) => {
    localVideoRef.current = node;
    if (node) bindLocalPreview();
  }, [bindLocalPreview]);

  const setRemoteVideoNode = useCallback((node) => {
    remoteVideoRef.current = node;
    if (node) bindRemoteMedia();
  }, [bindRemoteMedia]);

  const setRemoteAudioNode = useCallback((node) => {
    remoteAudioRef.current = node;
    if (node) bindRemoteMedia();
  }, [bindRemoteMedia]);

  const startCall = useCallback(({ userId, name, avatarPath, media }) => {
    if (!userId) return;
    if (activeRef.current || outgoingRef.current || incomingRef.current) {
      toast.error(t("call.already"));
      return;
    }
    const kind = media === "video" ? "video" : "audio";
    const next = { userId, name, avatarPath, media: kind };
    outgoingRef.current = next;
    setOutgoing(next);
    playRingtone();
    prepareMedia(kind).catch(() => {});
    send({ type: "call.invite", to_user_id: userId, media: kind });
  }, [playRingtone, prepareMedia, send, t]);

  const acceptIncoming = useCallback(() => {
    if (!incoming) return;
    stopRingtone();
    prepareMedia(incoming.media === "video" ? "video" : "audio").catch(() => {});
    send({ type: "call.accept", call_id: incoming.call_id });
  }, [incoming, prepareMedia, send, stopRingtone]);

  const declineIncoming = useCallback(() => {
    if (!incoming) return;
    stopRingtone();
    send({ type: "call.decline", call_id: incoming.call_id });
    incomingRef.current = null;
    setIncoming(null);
  }, [incoming, send, stopRingtone]);

  const cancelOutgoing = useCallback(() => {
    const callId = outgoing?.call_id;
    stopRingtone();
    stopPendingMedia();
    if (callId) send({ type: "call.cancel", call_id: callId });
    outgoingRef.current = null;
    setOutgoing(null);
  }, [outgoing, send, stopPendingMedia, stopRingtone]);

  const hangup = useCallback(() => {
    const callId = active?.call_id;
    if (callId) send({ type: "call.hangup", call_id: callId });
    resetCallUi();
  }, [active, resetCallUi, send]);

  const toggleMute = useCallback(() => {
    const next = !muted;
    localStreamRef.current?.getAudioTracks().forEach(track => { track.enabled = !next; });
    setMuted(next);
  }, [muted]);

  const toggleCamera = useCallback(() => {
    const next = !cameraOff;
    localStreamRef.current?.getVideoTracks().forEach(track => { track.enabled = !next; });
    setCameraOff(next);
  }, [cameraOff]);

  const switchCamera = useCallback(async () => {
    if (switchingCamera || cameraOffRef.current) return;
    const stream = localStreamRef.current;
    const pc = pcRef.current;
    if (!stream || activeRef.current?.media !== "video") return;
    const oldTrack = stream.getVideoTracks()[0];
    const nextFacing = nextFacingMode(facingRef.current);
    setSwitchingCamera(true);
    try {
      oldTrack?.stop();
      let nextStream;
      try {
        nextStream = await navigator.mediaDevices.getUserMedia({
          audio: false,
          video: videoConstraints(qualityRef.current.video, nextFacing),
        });
      } catch {
        nextStream = await navigator.mediaDevices.getUserMedia({
          audio: false,
          video: { facingMode: { ideal: nextFacing } },
        });
      }
      const newTrack = nextStream.getVideoTracks()[0];
      if (!newTrack) throw new Error("no camera");
      newTrack.enabled = !cameraOffRef.current;
      await replaceLocalVideoTrack({ pc, stream, oldTrack, newTrack });
      const sender = findVideoSender(pc, newTrack);
      if (sender) {
        await applyCallQuality({
          pc, stream,
          audioQuality: qualityRef.current.audio,
          videoQuality: qualityRef.current.video,
          facingMode: nextFacing,
        });
      }
      facingRef.current = nextFacing;
      setFacingMode(nextFacing);
      bindLocalPreview();
    } catch {
      try {
        const restore = await acquireCallMedia("video", qualityRef.current, facingRef.current);
        const restored = restore.getVideoTracks()[0];
        restore.getAudioTracks().forEach(track => track.stop());
        if (restored) {
          await replaceLocalVideoTrack({ pc, stream, oldTrack, newTrack: restored });
          bindLocalPreview();
        }
      } catch { /* keep the error below */ }
      setError(t("call.cameraSwitchFail"));
    } finally {
      setSwitchingCamera(false);
    }
  }, [bindLocalPreview, switchingCamera, t]);

  const enableRemoteAudio = useCallback(async () => {
    if (remoteAudioRef.current) remoteAudioRef.current.muted = false;
    await playRemoteMedia();
  }, [playRemoteMedia]);

  const setQuality = useCallback(async (patch) => {
    const next = saveCallQuality({ ...qualityRef.current, ...patch });
    qualityRef.current = next;
    setQualityState(next);
    if (pcRef.current || localStreamRef.current) {
      await applyCallQuality({
        pc: pcRef.current,
        stream: localStreamRef.current,
        audioQuality: next.audio,
        videoQuality: next.video,
        facingMode: facingRef.current,
      });
    }
  }, []);

  const value = useMemo(() => ({
    startCall,
    inCall: !!(incoming || outgoing || active),
    quality,
    setQuality,
    apiBase: API,
  }), [startCall, incoming, outgoing, active, quality, setQuality]);

  return (
    <CallContext.Provider value={value}>
      {children}
      <IncomingCallOverlay incoming={incoming} onAccept={acceptIncoming} onDecline={declineIncoming} quality={quality} onQualityChange={setQuality}/>
      <OutgoingCallOverlay outgoing={outgoing && !active ? outgoing : null} onCancel={cancelOutgoing} quality={quality} onQualityChange={setQuality}/>
      <ActiveCallOverlay
        active={active}
        duration={duration}
        muted={muted}
        cameraOff={cameraOff}
        facingMode={facingMode}
        switchingCamera={switchingCamera}
        error={error}
        safety={safety}
        connectionKey={connectionKey}
        needsAudioTap={needsAudioTap}
        localVideoRef={setLocalVideoNode}
        remoteVideoRef={setRemoteVideoNode}
        remoteAudioRef={setRemoteAudioNode}
        onToggleMute={toggleMute}
        onToggleCamera={toggleCamera}
        onSwitchCamera={switchCamera}
        onEnableAudio={enableRemoteAudio}
        onHangup={hangup}
        quality={quality}
        onQualityChange={setQuality}
      />
    </CallContext.Provider>
  );
}

export function useCalls() {
  return useContext(CallContext);
}
