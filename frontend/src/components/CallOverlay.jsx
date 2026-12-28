import { CameraRotate, Lock, Microphone, MicrophoneSlash, Phone, PhoneDisconnect, VideoCamera, VideoCameraSlash } from "@phosphor-icons/react";
import AuthPhoto from "@/components/AuthPhoto";
import { useI18n } from "@/lib/i18n";
import { formatCallDuration, initials, mediaLabelKey, shouldMirrorLocalPreview } from "@/lib/calls.mjs";
import CallQualityPicker from "@/components/CallQualityPicker";
import { useState } from "react";

function Avatar({ path, name, size = "w-20 h-20" }) {
  return (
    <AuthPhoto
      path={path}
      title={name}
      className={`${size} rounded-full object-cover border border-border`}
      fallback={<div className={`${size} rounded-full bg-secondary grid place-items-center text-2xl font-semibold`}>{initials(name)}</div>}
    />
  );
}

export function IncomingCallOverlay({ incoming, onAccept, onDecline, quality, onQualityChange }) {
  const { t } = useI18n();
  if (!incoming) return null;
  return (
    <div className="fixed inset-0 z-[80] bg-black/70 grid place-items-center p-4" data-testid="incoming-call-overlay" role="dialog" aria-modal="true">
      <div className="w-full max-w-sm bg-card border border-border p-6 text-center shadow-lg">
        <div className="flex justify-center"><Avatar path={incoming.from_avatar} name={incoming.from_name}/></div>
        <p className="mt-4 text-lg font-semibold" data-testid="incoming-call-name">{incoming.from_name || t("dir.unnamed")}</p>
        <p className="text-sm text-muted-foreground mt-1">{t("call.incoming")} · {t(mediaLabelKey(incoming.media))}</p>
        <p className="mt-2 text-[11px] inline-flex items-center gap-1 text-ok-ink" data-testid="incoming-e2ee">
          <Lock size={12} weight="fill"/> {t("call.e2ee")}
        </p>
        {quality && (
          <div className="mt-3 flex justify-center">
            <CallQualityPicker
              audio={quality.audio}
              video={quality.video}
              onChange={onQualityChange}
              compact
              testid="incoming-quality"
            />
          </div>
        )}
        <div className="mt-6 grid grid-cols-2 gap-3">
          <button type="button" onClick={onDecline} className="border border-border px-3 py-3 text-sm inline-flex items-center justify-center gap-2" data-testid="incoming-decline">
            <PhoneDisconnect size={16} weight="bold"/> {t("call.decline")}
          </button>
          <button type="button" onClick={onAccept} className="bg-foreground text-background px-3 py-3 text-sm inline-flex items-center justify-center gap-2" data-testid="incoming-accept">
            {incoming.media === "video" ? <VideoCamera size={16} weight="bold"/> : <Phone size={16} weight="bold"/>} {t("call.accept")}
          </button>
        </div>
      </div>
    </div>
  );
}

export function OutgoingCallOverlay({ outgoing, onCancel, quality, onQualityChange }) {
  const { t } = useI18n();
  if (!outgoing) return null;
  return (
    <div className="fixed inset-0 z-[80] bg-black/70 grid place-items-center p-4" data-testid="outgoing-call-overlay" role="dialog" aria-modal="true">
      <div className="w-full max-w-sm bg-card border border-border p-6 text-center shadow-lg">
        <div className="flex justify-center"><Avatar path={outgoing.avatarPath} name={outgoing.name}/></div>
        <p className="mt-4 text-lg font-semibold">{outgoing.name || t("dir.unnamed")}</p>
        <p className="text-sm text-muted-foreground mt-1">{t("call.ringing")} · {t(mediaLabelKey(outgoing.media))}</p>
        <p className="mt-2 text-[11px] inline-flex items-center gap-1 text-ok-ink">
          <Lock size={12} weight="fill"/> {t("call.e2ee")}
        </p>
        {quality && (
          <div className="mt-3 flex justify-center">
            <CallQualityPicker
              audio={quality.audio}
              video={quality.video}
              onChange={onQualityChange}
              compact
              testid="outgoing-quality"
            />
          </div>
        )}
        <button type="button" onClick={onCancel} className="mt-6 w-full border border-border px-3 py-3 text-sm inline-flex items-center justify-center gap-2" data-testid="outgoing-cancel">
          <PhoneDisconnect size={16} weight="bold"/> {t("call.cancel")}
        </button>
      </div>
    </div>
  );
}

export function ActiveCallOverlay({
  active, duration, muted, cameraOff, facingMode, switchingCamera, error, safety,
  connectionKey, needsAudioTap,
  localVideoRef, remoteVideoRef, remoteAudioRef,
  onToggleMute, onToggleCamera, onSwitchCamera, onEnableAudio, onHangup,
  quality, onQualityChange,
}) {
  const { t } = useI18n();
  const [qualityOpen, setQualityOpen] = useState(false);
  if (!active) return null;
  const video = active.media === "video";
  const mirrorLocal = shouldMirrorLocalPreview(facingMode);
  return (
    <div className="fixed inset-0 z-[80] bg-black text-white flex flex-col" data-testid="active-call-overlay" role="dialog" aria-modal="true">
      <div className="px-4 pt-[max(1rem,env(safe-area-inset-top))] pb-3 flex items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="font-medium truncate" data-testid="active-call-name">{active.peer_name || t("dir.unnamed")}</div>
          <div className="text-xs text-white/70 flex items-center gap-2">
            <span data-testid="active-call-timer">{formatCallDuration(duration)}</span>
            <span data-testid="call-connection-status">{t(connectionKey || "call.connecting")}</span>
          </div>
        </div>
        <div className="text-[11px] inline-flex items-center gap-1 bg-white/10 px-2 py-1" data-testid="active-e2ee" title={safety || t("call.e2ee")}>
          <Lock size={12} weight="fill"/> {t("call.e2ee")}
          {safety ? <span className="font-mono ml-1" data-testid="call-safety-code">{safety}</span> : null}
        </div>
      </div>
      <div className="relative flex-1 bg-neutral-900">
        {video ? (
          <video ref={remoteVideoRef} autoPlay playsInline muted className="absolute inset-0 w-full h-full object-cover" data-testid="remote-video"/>
        ) : (
          <div className="absolute inset-0 grid place-items-center">
            <Avatar path={active.peer_avatar} name={active.peer_name} size="w-28 h-28"/>
          </div>
        )}
        <audio ref={remoteAudioRef} autoPlay playsInline className="hidden" data-testid="remote-audio"/>
        {video && (
          <video
            ref={localVideoRef}
            autoPlay
            playsInline
            muted
            className={`absolute right-3 bottom-3 w-24 sm:w-32 aspect-[3/4] object-cover border border-white/30 bg-black ${mirrorLocal ? "scale-x-[-1]" : ""}`}
            data-testid="local-video"
          />
        )}
        {error && (
          <div className="absolute inset-x-4 top-4 bg-black/70 border border-white/20 p-3 text-sm" data-testid="call-error">
            {error}
          </div>
        )}
        {needsAudioTap && (
          <button
            type="button"
            onClick={onEnableAudio}
            className="absolute inset-x-4 bottom-4 bg-white text-black px-3 py-3 text-sm"
            data-testid="call-enable-audio"
          >
            {t("call.enableAudio")}
          </button>
        )}
      </div>
      <div className="px-4 py-4 pb-[max(1rem,env(safe-area-inset-bottom))] flex flex-col items-center gap-3">
        {qualityOpen && quality && (
          <div className="w-full max-w-md bg-white/10 px-3 py-2" data-testid="active-quality-panel">
            <CallQualityPicker
              audio={quality.audio}
              video={quality.video}
              onChange={onQualityChange}
              dark
              testid="active-quality"
            />
          </div>
        )}
        <div className="flex items-center justify-center gap-3 flex-wrap">
          <button type="button" onClick={onToggleMute} className="w-12 h-12 rounded-full bg-white/10 grid place-items-center" data-testid="call-mute" title={muted ? t("call.unmute") : t("call.mute")}>
            {muted ? <MicrophoneSlash size={20} weight="bold"/> : <Microphone size={20} weight="bold"/>}
          </button>
          {video && (
            <button type="button" onClick={onToggleCamera} className="w-12 h-12 rounded-full bg-white/10 grid place-items-center" data-testid="call-camera" title={cameraOff ? t("call.cameraOn") : t("call.cameraOff")}>
              {cameraOff ? <VideoCameraSlash size={20} weight="bold"/> : <VideoCamera size={20} weight="bold"/>}
            </button>
          )}
          {video && !cameraOff && (
            <button
              type="button"
              onClick={onSwitchCamera}
              disabled={switchingCamera}
              className="w-12 h-12 rounded-full bg-white/10 grid place-items-center disabled:opacity-40"
              data-testid="call-switch-camera"
              title={t("call.switchCamera")}
              aria-label={t("call.switchCamera")}
            >
              <CameraRotate size={20} weight="bold"/>
            </button>
          )}
          <button
            type="button"
            onClick={() => setQualityOpen(open => !open)}
            className="h-12 px-3 rounded-full bg-white/10 text-xs"
            data-testid="call-quality-toggle"
            title={t("call.quality")}
          >
            {t("call.quality")}
          </button>
          <button type="button" onClick={onHangup} className="w-14 h-14 rounded-full bg-red-600 grid place-items-center" data-testid="call-hangup" title={t("call.end")}>
            <PhoneDisconnect size={22} weight="bold"/>
          </button>
        </div>
      </div>
    </div>
  );
}
