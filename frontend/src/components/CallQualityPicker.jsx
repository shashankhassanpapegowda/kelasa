import { AUDIO_QUALITY_PRESETS, VIDEO_QUALITY_PRESETS } from "@/lib/calls.mjs";
import { useI18n } from "@/lib/i18n";

const selectCls = "bg-background border border-border px-2 py-1 text-[11px] max-w-full";

export default function CallQualityPicker({
  audio, video, onChange, compact = false, dark = false, testid = "call-quality",
}) {
  const { t } = useI18n();
  const wrap = dark ? "text-white" : "";
  const field = dark
    ? "bg-white/10 border border-white/20 px-2 py-1 text-[11px] text-white max-w-full"
    : selectCls;
  return (
    <div className={`flex flex-wrap items-center gap-2 ${wrap}`} data-testid={testid}>
      {!compact && <span className={`text-[11px] ${dark ? "text-white/70" : "text-muted-foreground"}`}>{t("call.quality")}</span>}
      <label className="inline-flex items-center gap-1 text-[11px]">
        <span className={dark ? "text-white/70" : "text-muted-foreground"}>{t("call.audioQuality")}</span>
        <select
          className={field}
          value={audio}
          data-testid={`${testid}-audio`}
          onChange={e => onChange?.({ audio: e.target.value })}
        >
          {Object.values(AUDIO_QUALITY_PRESETS).map(preset => (
            <option key={preset.id} value={preset.id}>{t(preset.labelKey)}</option>
          ))}
        </select>
      </label>
      <label className="inline-flex items-center gap-1 text-[11px]">
        <span className={dark ? "text-white/70" : "text-muted-foreground"}>{t("call.videoQuality")}</span>
        <select
          className={field}
          value={video}
          data-testid={`${testid}-video`}
          onChange={e => onChange?.({ video: e.target.value })}
        >
          {Object.values(VIDEO_QUALITY_PRESETS).map(preset => (
            <option key={preset.id} value={preset.id}>{t(preset.labelKey)}</option>
          ))}
        </select>
      </label>
    </div>
  );
}
