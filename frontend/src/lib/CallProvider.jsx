import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { api, API } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { applyCallQuality, callsSocketUrl, loadCallQuality, mediaConstraints, safetyCode, saveCallQuality } from "@/lib/calls.mjs";
import { ActiveCallOverlay, IncomingCallOverlay, OutgoingCallOverlay } from "@/components/CallOverlay";

const CallContext = createContext(null);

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

export function CallProvider({ children }) {
  const { user } = useAuth();
  const { t } = useI18n();
  const [incoming, setIncoming] = useState(null);
  const [outgoing, setOutgoing] = useState(null);
  const [active, setActive] = useState(null);
  const [duration, setDuration] = useState(0);
  const [muted, setMuted] = useState(false);
  const [cameraOff, setCameraOff] = useState(false);
  const [error, setError] = useState("");
  const [safety, setSafety] = useState("");
  const [quality, setQualityState] = useState(() => loadCallQuality());

  const wsRef = useRef(null);
  const pcRef = useRef(null);
  const localStreamRef = useRef(null);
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

  activeRef.current = active;
  outgoingRef.current = outgoing;
  incomingRef.current = incoming;
  qualityRef.current = quality;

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

  const cleanupMedia = useCallback(() => {
    pcRef.current?.close();
    pcRef.current = null;
    localStreamRef.current?.getTracks().forEach(track => track.stop());
    localStreamRef.current = null;
    iceQueueRef.current = [];
    makingOfferRef.current = false;
    if (localVideoRef.current) localVideoRef.current.srcObject = null;
    if (remoteVideoRef.current) remoteVideoRef.current.srcObject = null;
    if (remoteAudioRef.current) remoteAudioRef.current.srcObject = null;
    setMuted(false);
    setCameraOff(false);
    setSafety("");
    setError("");
  }, []);

  const resetCallUi = useCallback(() => {
    stopRingtone();
    cleanupMedia();
    setIncoming(null);
    setOutgoing(null);
    setActive(null);
    setDuration(0);
    window.dispatchEvent(new Event("kelasa-call-ended"));
  }, [cleanupMedia, stopRingtone]);

  const attachRemote = useCallback((stream) => {
    if (remoteVideoRef.current) remoteVideoRef.current.srcObject = stream;
    if (remoteAudioRef.current) remoteAudioRef.current.srcObject = stream;
  }, []);

  const ensurePeer = useCallback(async (media) => {
    if (pcRef.current) return pcRef.current;
    let iceServers = [{ urls: "stun:stun.l.google.com:19302" }];
    try {
      const res = await api.get("/calls/ice-config");
      if (Array.isArray(res.data?.iceServers) && res.data.iceServers.length) iceServers = res.data.iceServers;
    } catch { /* default STUN still works on many networks */ }
    const pc = new RTCPeerConnection({ iceServers });
    pcRef.current = pc;
    pc.onicecandidate = (event) => {
      const callId = activeRef.current?.call_id;
      if (event.candidate && callId) send({ type: "webrtc.ice", call_id: callId, candidate: event.candidate });
    };
    pc.ontrack = (event) => {
      const stream = event.streams[0] || new MediaStream([event.track]);
      attachRemote(stream);
    };
    pc.onconnectionstatechange = () => {
      if (pc.connectionState === "failed") setError(t("call.iceFail"));
    };
    try {
      const stream = await navigator.mediaDevices.getUserMedia(
        mediaConstraints(media, qualityRef.current.audio, qualityRef.current.video),
      );
      localStreamRef.current = stream;
      stream.getTracks().forEach(track => pc.addTrack(track, stream));
      if (localVideoRef.current) localVideoRef.current.srcObject = stream;
      await applyCallQuality({
        pc, stream,
        audioQuality: qualityRef.current.audio,
        videoQuality: qualityRef.current.video,
      });
    } catch (err) {
      const denied = err && (err.name === "NotAllowedError" || err.name === "PermissionDeniedError");
      setError(denied ? t("call.permission") : t("call.mediaFail"));
    }
    return pc;
  }, [attachRemote, send, t]);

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

  const beginMedia = useCallback(async (session) => {
    const pc = await ensurePeer(session.media);
    if (session.role === "caller" && !makingOfferRef.current) {
      makingOfferRef.current = true;
      const offer = await pc.createOffer();
      await pc.setLocalDescription(offer);
      send({ type: "webrtc.offer", call_id: session.call_id, sdp: pc.localDescription });
      await applyCallQuality({
        pc, stream: localStreamRef.current,
        audioQuality: qualityRef.current.audio,
        videoQuality: qualityRef.current.video,
      });
      updateSafety(pc);
    }
  }, [ensurePeer, send, updateSafety]);

  const handleSignal = useCallback(async (message) => {
    const type = message?.type;
    if (type === "ready" || type === "pong") return;
    if (type === "error") {
      toast.error(message.detail || t("call.failed"));
      if (outgoingRef.current && !activeRef.current) {
        stopRingtone();
        setOutgoing(null);
      }
      return;
    }
    if (type === "call.busy") {
      toast.error(t("call.busy"));
      stopRingtone();
      setOutgoing(null);
      return;
    }
    if (type === "call.incoming") {
      if (activeRef.current || outgoingRef.current || incomingRef.current) {
        send({ type: "call.busy", call_id: message.call_id });
        return;
      }
      setIncoming(message);
      playRingtone();
      send({ type: "call.ringing", call_id: message.call_id });
      return;
    }
    if (type === "call.ringing") {
      setOutgoing(prev => prev ? { ...prev, call_id: message.call_id, name: message.to_name || prev.name, avatarPath: message.to_avatar || prev.avatarPath } : prev);
      playRingtone();
      return;
    }
    if (type === "call.accepted") {
      stopRingtone();
      setIncoming(null);
      setOutgoing(null);
      setActive(message);
      setDuration(0);
      await beginMedia(message);
      return;
    }
    if (type === "webrtc.offer") {
      const session = activeRef.current;
      if (!session) return;
      const pc = await ensurePeer(session.media);
      await pc.setRemoteDescription(message.sdp);
      await flushIce(pc);
      const answer = await pc.createAnswer();
      await pc.setLocalDescription(answer);
      send({ type: "webrtc.answer", call_id: session.call_id, sdp: pc.localDescription });
      await applyCallQuality({
        pc, stream: localStreamRef.current,
        audioQuality: qualityRef.current.audio,
        videoQuality: qualityRef.current.video,
      });
      updateSafety(pc);
      return;
    }
    if (type === "webrtc.answer") {
      const pc = pcRef.current;
      if (!pc) return;
      await pc.setRemoteDescription(message.sdp);
      await flushIce(pc);
      await applyCallQuality({
        pc, stream: localStreamRef.current,
        audioQuality: qualityRef.current.audio,
        videoQuality: qualityRef.current.video,
      });
      updateSafety(pc);
      return;
    }
    if (type === "webrtc.ice") {
      const pc = pcRef.current;
      if (!message.candidate) return;
      if (!pc || !pc.remoteDescription) {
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
  }, [beginMedia, ensurePeer, flushIce, playRingtone, resetCallUi, send, stopRingtone, t, updateSafety]);

  handleSignalRef.current = handleSignal;

  useEffect(() => {
    if (!user || user.must_change_password) return undefined;
    let closed = false;
    let retry;
    const connect = () => {
      if (closed) return;
      const url = callsSocketUrl(process.env.REACT_APP_BACKEND_URL || "", window.location);
      const ws = new WebSocket(url);
      wsRef.current = ws;
      ws.onmessage = (event) => {
        try { handleSignalRef.current?.(JSON.parse(event.data)); } catch { /* ignore bad frames */ }
      };
      ws.onclose = () => {
        if (closed) return;
        retry = window.setTimeout(connect, 2500);
      };
    };
    connect();
    const ping = window.setInterval(() => send({ type: "ping" }), 25000);
    return () => {
      closed = true;
      window.clearInterval(ping);
      window.clearTimeout(retry);
      wsRef.current?.close();
      wsRef.current = null;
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
    if (localVideoRef.current && localStreamRef.current) localVideoRef.current.srcObject = localStreamRef.current;
  }, [active, cameraOff]);

  const startCall = useCallback(({ userId, name, avatarPath, media }) => {
    if (!userId) return;
    if (activeRef.current || outgoingRef.current || incomingRef.current) {
      toast.error(t("call.already"));
      return;
    }
    setOutgoing({ userId, name, avatarPath, media: media === "video" ? "video" : "audio" });
    playRingtone();
    send({ type: "call.invite", to_user_id: userId, media: media === "video" ? "video" : "audio" });
  }, [playRingtone, send, t]);

  const acceptIncoming = useCallback(() => {
    if (!incoming) return;
    stopRingtone();
    send({ type: "call.accept", call_id: incoming.call_id });
  }, [incoming, send, stopRingtone]);

  const declineIncoming = useCallback(() => {
    if (!incoming) return;
    stopRingtone();
    send({ type: "call.decline", call_id: incoming.call_id });
    setIncoming(null);
  }, [incoming, send, stopRingtone]);

  const cancelOutgoing = useCallback(() => {
    const callId = outgoing?.call_id;
    stopRingtone();
    if (callId) send({ type: "call.cancel", call_id: callId });
    setOutgoing(null);
  }, [outgoing, send, stopRingtone]);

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
        error={error}
        safety={safety}
        localVideoRef={localVideoRef}
        remoteVideoRef={remoteVideoRef}
        remoteAudioRef={remoteAudioRef}
        onToggleMute={toggleMute}
        onToggleCamera={toggleCamera}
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
