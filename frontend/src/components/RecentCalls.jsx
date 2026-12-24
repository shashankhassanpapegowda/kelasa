import { useEffect, useState } from "react";
import { Phone, VideoCamera } from "@phosphor-icons/react";
import { api } from "@/lib/api";
import { useCalls } from "@/lib/CallProvider";
import { useI18n } from "@/lib/i18n";
import { callStatusKey, formatCallDuration, mediaLabelKey } from "@/lib/calls.mjs";
import CallQualityPicker from "@/components/CallQualityPicker";

const fmtWhen = (iso) => {
  if (!iso) return "";
  return new Date(iso).toLocaleString("en-IN", {
    timeZone: "Asia/Kolkata", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
  });
};

export default function RecentCalls() {
  const { t } = useI18n();
  const calls = useCalls();
  const [rows, setRows] = useState(null);

  const load = () => {
    api.get("/calls/history").then(r => setRows(r.data.calls || [])).catch(() => setRows([]));
  };

  useEffect(() => {
    load();
    const onEnd = () => load();
    window.addEventListener("kelasa-call-ended", onEnd);
    return () => window.removeEventListener("kelasa-call-ended", onEnd);
  }, []);

  if (!rows) return null;
  return (
    <section className="mt-6 border border-border bg-card" data-testid="recent-calls">
      <div className="px-3 py-2 border-b border-border flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-sm font-medium">{t("call.recent")}</h2>
          <span className="text-[11px] text-muted-foreground">{t("call.e2ee")}</span>
        </div>
        {calls?.quality && (
          <CallQualityPicker
            audio={calls.quality.audio}
            video={calls.quality.video}
            onChange={calls.setQuality}
            testid="recent-quality"
          />
        )}
      </div>
      {rows.length === 0 ? (
        <p className="px-3 py-4 text-sm text-muted-foreground" data-testid="recent-calls-empty">{t("call.recentEmpty")}</p>
      ) : (
        <ul className="divide-y divide-border">
          {rows.map(row => {
            const missed = row.status === "missed" && row.direction === "incoming";
            const Icon = row.media === "video" ? VideoCamera : Phone;
            return (
              <li key={row.call_id} className="px-3 py-2 flex items-center gap-3" data-testid={`recent-call-${row.call_id}`}>
                <Icon size={16} weight="bold" className={missed ? "text-danger" : "text-muted-foreground"}/>
                <div className="min-w-0 flex-1">
                  <div className={`text-sm truncate ${missed ? "text-danger font-medium" : ""}`}>{row.peer_name || t("dir.unnamed")}</div>
                  <div className="text-[11px] text-muted-foreground">
                    {t(mediaLabelKey(row.media))} · {t(callStatusKey(row.status))}
                    {row.status === "answered" ? ` · ${formatCallDuration(row.duration_seconds)}` : ""}
                    {row.created_at ? ` · ${fmtWhen(row.created_at)}` : ""}
                  </div>
                </div>
                <button
                  type="button"
                  className="text-[11px] border border-border px-2 py-1 hover:border-primary hover:text-primary"
                  data-testid={`recent-callback-${row.call_id}`}
                  disabled={calls?.inCall}
                  onClick={() => calls?.startCall({
                    userId: row.peer_user_id,
                    name: row.peer_name,
                    media: row.media === "video" ? "video" : "audio",
                  })}
                >
                  {t("call.callback")}
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
