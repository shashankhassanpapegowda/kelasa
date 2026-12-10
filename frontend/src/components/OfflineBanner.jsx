import { useOfflinePunch } from "@/lib/offlinePunch";
import { useI18n } from "@/lib/i18n";
import { CloudArrowUp, WifiSlash } from "@phosphor-icons/react";

export default function OfflineBanner({ detailed = false }) {
  const { items, count, syncing, offline, syncNow, dismiss } = useOfflinePunch();
  const { t, locale } = useI18n();
  if (!count && !offline) return null;
  const waiting = count === 1 ? t("offline.waiting", { count }) : t("offline.waitingPlural", { count });
  return (
    <div className="border-b border-[#7C3AED]/30 bg-[#F5F3FF] px-4 sm:px-6 py-2" data-testid="offline-banner">
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-2 min-w-0 text-sm">
          {offline ? <WifiSlash size={16} weight="bold" className="text-[#7C3AED] shrink-0"/> : <CloudArrowUp size={16} weight="bold" className="text-[#7C3AED] shrink-0"/>}
          <span className="font-medium" data-testid="offline-banner-status">
            {syncing ? t("offline.syncing") : offline ? t("offline.offline") : null}
            {count > 0 && <span className={syncing || offline ? "ml-2" : ""}>{waiting}</span>}
          </span>
        </div>
        <button type="button" onClick={() => syncNow()} disabled={syncing || offline || count === 0} data-testid="offline-sync-now"
          className="border border-[#7C3AED] text-[#5B21B6] bg-white px-3 py-1.5 text-xs hover:bg-[#EDE9FE] disabled:opacity-40">
          {t("offline.syncNow")}
        </button>
      </div>
      {detailed && count > 0 && (
        <ul className="mt-2 space-y-1" data-testid="offline-queue-list">
          {items.map((item) => (
            <li key={item.client_punch_id} className="flex items-start justify-between gap-2 text-xs" data-testid={`offline-item-${item.type}`}>
              <span className="min-w-0">
                <span className="font-medium">{t(`offline.${item.type}`)}</span>
                <span className="text-muted-foreground"> · {new Date(item.client_timestamp).toLocaleString(locale, { hour: "2-digit", minute: "2-digit", day: "2-digit", month: "short" })}</span>
                {item.error && <span className="block text-[#FF3B30]" data-testid="offline-item-error">{item.error}</span>}
              </span>
              {item.error && (
                <button type="button" onClick={() => dismiss(item.client_punch_id)} className="shrink-0 underline text-muted-foreground" data-testid="offline-dismiss">
                  {t("offline.dismiss")}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function OfflineSyncBadge({ record }) {
  const flagged = !!(record?.offline_synced || record?.check_out_offline_synced
    || (record?.breaks || []).some((b) => b?.start_offline_synced || b?.end_offline_synced));
  if (!flagged) return null;
  const title = [record?.client_timestamp && `in ${record.client_timestamp}`, record?.synced_at && `synced ${record.synced_at}`].filter(Boolean).join(" · ");
  return (
    <span title={title} className="text-[9px] font-medium bg-[#EDE9FE] text-[#5B21B6] px-1 py-0.5" data-testid={`offline-sync-${record.record_id || "row"}`}>
      Offline sync
    </span>
  );
}
