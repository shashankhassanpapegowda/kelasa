import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { useI18n } from "@/lib/i18n";
import { auditCategoryKey, auditPageCount, changeLines, formatAuditTime } from "@/lib/auditLog.mjs";
import { ClockCounterClockwise, MagnifyingGlass, CaretLeft, CaretRight } from "@phosphor-icons/react";

const inputCls = "bg-background border border-border px-3 py-2 text-sm min-h-11 w-full";

export default function AuditLogTab() {
  const { t, locale } = useI18n();
  const [data, setData] = useState({ entries: [], total: 0, page: 1, page_size: 25, categories: [], actors: [] });
  const [f, setF] = useState({ category: "", actor: "", q: "", from: "", to: "" });
  const [page, setPage] = useState(1);

  useEffect(() => {
    const params = { page, page_size: 25, ...Object.fromEntries(Object.entries(f).filter(([, v]) => v)) };
    const timer = setTimeout(() => {
      api.get("/admin/audit-log", { params })
        .then((r) => setData(r.data))
        .catch(() => toast.error(t("audit.loadFail")));
    }, 250);
    return () => clearTimeout(timer);
  }, [f, page, t]);

  const set = (key) => (e) => { setPage(1); setF({ ...f, [key]: e.target.value }); };
  const pages = auditPageCount(data.total, data.page_size);

  return (
    <div className="border border-border bg-card w-full" data-testid="audit-tab">
      <div className="p-4 border-b border-border flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-2 min-w-0">
          <ClockCounterClockwise size={16} weight="bold" className="text-primary shrink-0"/>
          <span className="label-overline">{t("audit.title")}</span>
        </div>
        <span className="font-mono text-xs text-muted-foreground" data-testid="audit-total">{t("audit.total", { count: data.total })}</span>
      </div>
      <p className="px-4 pt-3 text-xs text-muted-foreground break-words">{t("audit.readonly")}</p>
      <div className="p-4 border-b border-border grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-2" data-testid="audit-filters">
        <div className="relative lg:col-span-2">
          <MagnifyingGlass size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground"/>
          <input value={f.q} onChange={set("q")} placeholder={t("audit.search")} className={`${inputCls} pl-8`} data-testid="audit-search"/>
        </div>
        <select value={f.category} onChange={set("category")} className={inputCls} data-testid="audit-category-filter">
          <option value="">{t("audit.allCategories")}</option>
          {(data.categories || []).map((row) => (
            <option key={row.id} value={row.id}>{t(auditCategoryKey(row.id))}</option>
          ))}
        </select>
        <select value={f.actor} onChange={set("actor")} className={inputCls} data-testid="audit-actor-filter">
          <option value="">{t("audit.allActors")}</option>
          {(data.actors || []).map((name) => <option key={name} value={name}>{name}</option>)}
        </select>
        <div className="flex gap-2 sm:col-span-2 lg:col-span-1">
          <input type="date" value={f.from} onChange={set("from")} className={inputCls} data-testid="audit-from"/>
          <input type="date" value={f.to} onChange={set("to")} className={inputCls} data-testid="audit-to"/>
        </div>
      </div>
      <div className="stack-wrap overflow-x-auto">
        <table className="stack-table w-full text-sm">
          <thead className="text-[10px] label-overline">
            <tr className="border-b border-border">
              <th className="text-left p-3">{t("audit.col.time")}</th>
              <th className="text-left p-3">{t("audit.col.actor")}</th>
              <th className="text-left p-3">{t("audit.col.action")}</th>
              <th className="text-left p-3">{t("audit.col.target")}</th>
              <th className="text-left p-3">{t("audit.col.summary")}</th>
            </tr>
          </thead>
          <tbody>
            {(data.entries || []).map((entry) => (
              <tr key={entry.audit_id} className="border-b border-border align-top" data-testid={`audit-${entry.audit_id}`}>
                <td className="p-3 font-mono text-xs" data-label={t("audit.col.time")}>{formatAuditTime(entry.timestamp, locale)}</td>
                <td className="p-3" data-label={t("audit.col.actor")}>
                  <div className="break-words">{entry.actor_name}</div>
                  <div className="text-xs text-muted-foreground">{entry.actor_role}</div>
                </td>
                <td className="p-3" data-label={t("audit.col.action")}>
                  <div>{t(auditCategoryKey(entry.category))}</div>
                  <div className="text-xs text-muted-foreground break-words">{(entry.action || "").replace(/_/g, " ")}</div>
                </td>
                <td className="p-3 break-words" data-label={t("audit.col.target")}>{entry.target_user_name || "—"}</td>
                <td className="p-3" data-label={t("audit.col.summary")}>
                  <div className="break-words">{entry.summary}</div>
                  {changeLines(entry.changes, locale).length > 0 && (
                    <ul className="mt-1 text-xs text-muted-foreground space-y-0.5">
                      {changeLines(entry.changes, locale).map((line) => <li key={line} className="break-words">{line}</li>)}
                    </ul>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {(data.entries || []).length === 0 && <div className="p-8 text-sm text-muted-foreground text-center">{t("audit.empty")}</div>}
      </div>
      <div className="p-3 border-t border-border flex items-center justify-between text-sm gap-2">
        <button type="button" onClick={() => setPage((p) => Math.max(1, p - 1))} disabled={page <= 1}
          className="inline-flex items-center gap-1 px-3 min-h-11 border border-border disabled:opacity-40" data-testid="audit-prev">
          <CaretLeft size={14}/> {t("audit.newer")}
        </button>
        <span className="font-mono text-xs" data-testid="audit-page">{t("audit.page", { page, pages })}</span>
        <button type="button" onClick={() => setPage((p) => Math.min(pages, p + 1))} disabled={page >= pages}
          className="inline-flex items-center gap-1 px-3 min-h-11 border border-border disabled:opacity-40" data-testid="audit-next">
          {t("audit.older")} <CaretRight size={14}/>
        </button>
      </div>
    </div>
  );
}
