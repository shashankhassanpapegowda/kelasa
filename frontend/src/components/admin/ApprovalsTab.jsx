import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { approvalKindKey, approvalSummary } from "@/lib/adminTools.mjs";
import { Check, X, Tray } from "@phosphor-icons/react";

export default function ApprovalsTab({ onChange }) {
  const { user } = useAuth();
  const { t } = useI18n();
  const isAdmin = user?.role === "admin";
  const kinds = isAdmin ? ["all", "leave", "correction", "bank"] : ["all", "leave", "correction"];
  const [data, setData] = useState({ items: [], pending_count: 0, counts: {} });
  const [notes, setNotes] = useState({});
  const [busy, setBusy] = useState(null);
  const [filter, setFilter] = useState("all");
  const [loading, setLoading] = useState(true);

  const load = () => {
    setLoading(true);
    return api.get("/admin/approvals")
      .then(r => setData(r.data))
      .catch(() => toast.error(t("approvals.loadFail")))
      .finally(() => setLoading(false));
  };
  useEffect(() => { load(); }, []);

  const decide = async (item, decision) => {
    const note = (notes[item.id] || "").trim();
    if (item.kind === "correction" && decision === "rejected" && !note) {
      toast.error(t("approvals.noteRequired"));
      return;
    }
    setBusy(item.id);
    try {
      await api.post(`/admin/approvals/${item.kind}/${item.id}/decide`, { decision, note });
      toast.success(decision === "approved" ? t("approvals.approved") : t("approvals.rejected"));
      await load();
      onChange?.();
    } catch (e) {
      toast.error(e?.response?.data?.detail || t("approvals.saveFail"));
    } finally {
      setBusy(null);
    }
  };

  const items = (data.items || []).filter(item => filter === "all" || item.kind === filter);

  return (
    <div className="border border-border bg-card" data-testid="approvals-tab">
      <div className="p-4 border-b border-border flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-2">
          <Tray size={16} weight="bold" className="text-primary"/>
          <span className="label-overline">{t("approvals.title")}</span>
          <span className="font-mono text-xs" data-testid="approvals-count">{data.pending_count || 0}</span>
        </div>
        <div className="flex items-center gap-1 flex-wrap">
          {kinds.map(kind => (
            <button key={kind} type="button" onClick={() => setFilter(kind)} data-testid={`approvals-filter-${kind}`}
              className={`text-[10px] label-overline border px-2 py-1 ${filter === kind ? "bg-foreground text-background border-foreground" : "border-border"}`}>
              {kind === "all" ? t("approvals.all") : t(approvalKindKey(kind))}
            </button>
          ))}
        </div>
      </div>
      <div className="divide-y divide-border" data-testid="approvals-list">
        {items.map(item => (
          <div key={`${item.kind}-${item.id}`} className="p-4 flex items-start gap-3 flex-wrap" data-testid={`approval-${item.kind}-${item.id}`}>
            <div className="flex-1 min-w-[220px]">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="text-[10px] label-overline border border-border px-1.5 py-0.5">{t(approvalKindKey(item.kind))}</span>
                <span className="text-sm font-medium">{item.user_name}</span>
                <span className="text-xs text-muted-foreground">{item.site || "—"}</span>
              </div>
              <div className="text-sm mt-1">{approvalSummary(item, t)}</div>
              {item.detail && <div className="text-xs text-muted-foreground mt-1">{item.detail}</div>}
              {(item.kind !== "correction" || isAdmin) && (
                <input value={notes[item.id] || ""} onChange={e => setNotes(prev => ({ ...prev, [item.id]: e.target.value }))}
                  placeholder={t("approvals.note")} data-testid={`approval-note-${item.id}`}
                  className="mt-2 w-full max-w-md bg-background border border-border px-2 py-1.5 text-sm"/>
              )}
            </div>
            {(item.kind !== "correction" || isAdmin) && (
              <div className="flex gap-2">
                <button type="button" disabled={busy === item.id} onClick={() => decide(item, "approved")}
                  data-testid={`approval-approve-${item.id}`}
                  className="bg-ok text-white px-3 py-1.5 text-xs inline-flex items-center gap-1">
                  <Check size={12} weight="bold"/> {t("approvals.approve")}
                </button>
                <button type="button" disabled={busy === item.id} onClick={() => decide(item, "rejected")}
                  data-testid={`approval-reject-${item.id}`}
                  className="border border-border px-3 py-1.5 text-xs inline-flex items-center gap-1">
                  <X size={12} weight="bold"/> {t("approvals.reject")}
                </button>
              </div>
            )}
          </div>
        ))}
        {loading && <div className="p-8 text-sm text-muted-foreground text-center">{t("common.loading")}</div>}
        {!loading && items.length === 0 && (
          <div className="empty-state" data-testid="approvals-empty">{t("approvals.empty")}</div>
        )}
      </div>
    </div>
  );
}
