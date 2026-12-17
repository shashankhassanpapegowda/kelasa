import { useI18n } from "@/lib/i18n";

export default function MapLegend({ hidden = 0 }) {
  const { t } = useI18n();
  return (
    <div
      className="absolute left-2 bottom-2 z-[1000] pointer-events-none bg-white/90 border border-border px-2 py-1 font-mono text-[10px] flex flex-wrap gap-x-3 gap-y-1 max-w-[260px]"
      data-testid="map-legend"
    >
      <span className="inline-flex items-center gap-1">
        <span className="inline-block w-4 h-0.5 bg-[#0047FF]"/>
        {t("map.legendTrack")}
      </span>
      <span className="inline-flex items-center gap-1">
        <span className="inline-block w-4 border-t-2 border-dashed border-[#C2410C]"/>
        {t("map.legendGap")}
      </span>
      <span className="inline-flex items-center gap-1">
        <span className="inline-block w-3 h-3 rounded-full border border-[#0047FF]/70 bg-[#0047FF]/10"/>
        {t("map.legendAccuracy")}
      </span>
      {hidden > 0 && <span data-testid="map-hidden">{t("map.hidden", { count: hidden })}</span>}
    </div>
  );
}
