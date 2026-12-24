import { Phone, VideoCamera } from "@phosphor-icons/react";
import { useCalls } from "@/lib/CallProvider";
import { useI18n } from "@/lib/i18n";

export default function CallButtons({ userId, name, avatarPath, disabled = false, compact = false }) {
  const calls = useCalls();
  const { t } = useI18n();
  if (!userId || !calls) return null;
  const busy = disabled || calls.inCall;
  const start = (media) => (event) => {
    event.preventDefault();
    event.stopPropagation();
    if (busy) return;
    calls.startCall({ userId, name, avatarPath, media });
  };
  const cls = compact
    ? "shrink-0 text-[11px] border border-border px-2 py-1 inline-flex items-center gap-1 hover:border-primary hover:text-primary disabled:opacity-40"
    : "text-[11px] border border-border px-2 py-1 inline-flex items-center gap-1 hover:border-primary hover:text-primary disabled:opacity-40";
  return (
    <span className="inline-flex flex-wrap items-center gap-1" data-testid={`call-buttons-${userId}`}>
      <button type="button" className={cls} onClick={start("audio")} disabled={busy} data-testid={`call-audio-${userId}`} title={t("call.audio")} aria-label={t("call.audio")}>
        <Phone size={12} weight="bold"/> {t("call.audio")}
      </button>
      <button type="button" className={cls} onClick={start("video")} disabled={busy} data-testid={`call-video-${userId}`} title={t("call.video")} aria-label={t("call.video")}>
        <VideoCamera size={12} weight="bold"/> {t("call.video")}
      </button>
    </span>
  );
}
