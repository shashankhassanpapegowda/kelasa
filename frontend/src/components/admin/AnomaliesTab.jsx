import { useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { useI18n } from "@/lib/i18n";
import {
  anomalyDetailLine, anomalyQueryParams, anomalyStatusKey, anomalyTypeKey,
  clearAnomalyDates, defaultAnomalyFilters, hasAnomalyDateFilter,
} from "@/lib/anomalies.mjs";
import { ShieldWarning } from "@phosphor-icons/react";
import { useAuth } from "@/lib/auth";
import AuthPhoto from "@/components/AuthPhoto";
import OooAckDialog from "@/components/OooAckDialog";
import { alertPhotoSource, photoPanel } from "@/lib/oooAck.mjs";

const inputCls = "bg-background border border-border px-3 py-2 text-sm min-h-11 w-full";

export default function AnomaliesTab({ onAcked }) {
  const { t } = useI18n();
  const { user } = useAuth();
  const [items, setItems] = useState([]);
  const [pendingAck, setPendingAck] = useState(null);
  const [rules, setRules] = useState(null);
  const [branches, setBranches] = useState([]);
  const [busy, setBusy] = useState("");
  const [f, setF] = useState(defaultAnomalyFilters);

  const load = () => {
    api.get("/admin/anomalies", { params: anomalyQueryParams(f) })
      .then((r) => { setItems(r.data.items || []); setRules(r.data.rules || null); })
      .catch(() => toast.error(t("anomaly.loadFail")));
  };

  useEffect(() => { load(); }, [f]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    api.get("/admin/org").then((r) => setBranches((r.data.sites || []).map((s) => s.name || s))).catch(() => {});
  }, []);

  const set = (key) => (e) => setF({ ...f, [key]: e.target.value });

  const ack = async (item) => {
    setBusy(item.alert_id);
    try {
      await api.post(`/admin/anomalies/${item.alert_id}/ack`);
      toast.success(t("anomaly.acked"));
      setPendingAck(null);
      load();
      onAcked?.();
    } catch (err) {
      toast.error(err?.response?.data?.detail || t("anomaly.ackFail"));
    } finally {
      setBusy("");
    }
  };

  const askAck = (item) => {
    if (item.type === "out_of_branch") setPendingAck(item);
    else ack(item);
  };

  const openCount = useMemo(() => items.filter((item) => item.status === "open").length, [items]);

  return (
    <div className="border border-border bg-card w-full" data-testid="anomalies-tab">
      <div className="p-4 border-b border-border flex items-start justify-between gap-3 flex-wrap">
        <div className="flex items-start gap-2 min-w-0">
          <ShieldWarning size={16} weight="bold" className="text-danger mt-0.5 shrink-0"/>
          <div className="min-w-0">
            <div className="label-overline">{t("anomaly.title")}</div>
            <p className="text-xs text-muted-foreground mt-1 break-words">
              {t("anomaly.rules", {
                face: rules?.face_mismatch_threshold ?? 2,
                metres: rules?.out_of_branch_meters ?? 150,
              })}
            </p>
          </div>
        </div>
        <span className="font-mono text-xs text-muted-foreground" data-testid="anomalies-open-count">
          {t("anomaly.openCount", { count: openCount })}
        </span>
      </div>
      <div className="p-4 border-b border-border grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-2" data-testid="anomalies-filters">
        <select value={f.type} onChange={set("type")} className={inputCls} data-testid="anomalies-type-filter">
          <option value="">{t("anomaly.allTypes")}</option>
          <option value="face_mismatch">{t("anomaly.type.face")}</option>
          <option value="out_of_branch">{t("anomaly.type.branch")}</option>
          <option value="shared_device">{t("anomaly.type.device")}</option>
        </select>
        <select value={f.status} onChange={set("status")} className={inputCls} data-testid="anomalies-status-filter">
          <option value="">{t("anomaly.allStatuses")}</option>
          <option value="open">{t("anomaly.status.open")}</option>
          <option value="acknowledged">{t("anomaly.status.acked")}</option>
        </select>
        <select value={f.branch} onChange={set("branch")} className={inputCls} data-testid="anomalies-branch-filter">
          <option value="">{t("anomaly.allBranches")}</option>
          {branches.map((name) => <option key={name} value={name}>{name}</option>)}
        </select>
        <input type="date" value={f.from} max={f.to || undefined} onChange={set("from")} className={inputCls}
          aria-label={t("anomaly.from")} data-testid="anomalies-from"/>
        <input type="date" value={f.to} min={f.from || undefined} onChange={set("to")} className={inputCls}
          aria-label={t("anomaly.to")} data-testid="anomalies-to"/>
        {hasAnomalyDateFilter(f) && (
          <button type="button" onClick={() => setF(clearAnomalyDates(f))}
            className="min-h-11 px-3 border border-border text-sm hover:bg-secondary w-full"
            data-testid="anomalies-clear-dates">
            {t("anomaly.clearDates")}
          </button>
        )}
      </div>
      <div className="stack-wrap overflow-x-auto">
        <table className="stack-table w-full text-sm">
          <thead className="text-[10px] label-overline">
            <tr className="border-b border-border">
              <th className="text-left p-3">{t("anomaly.col.person")}</th>
              <th className="text-left p-3">{t("anomaly.col.type")}</th>
              <th className="text-left p-3">{t("anomaly.col.branch")}</th>
              <th className="text-left p-3">{t("anomaly.col.detail")}</th>
              <th className="text-left p-3">{t("anomaly.col.status")}</th>
              <th className="text-left p-3">{t("anomaly.col.date")}</th>
              <th className="text-left p-3">{t("anomaly.col.action")}</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={item.alert_id} className="border-b border-border" data-testid={`anomaly-${item.alert_id}`}>
                <td className="p-3" data-label={t("anomaly.col.person")}>
                  <div className="font-medium break-words">{item.user_name}</div>
                </td>
                <td className="p-3" data-label={t("anomaly.col.type")}>{t(anomalyTypeKey(item.type))}</td>
                <td className="p-3" data-label={t("anomaly.col.branch")}>{item.site || item.details?.branch_name || "—"}</td>
                <td className="p-3 break-words" data-label={t("anomaly.col.detail")}>
                  <div>{anomalyDetailLine(item, t)}</div>
                  <FlaggedPhoto item={item} role={user?.role} t={t}/>
                </td>
                <td className="p-3" data-label={t("anomaly.col.status")}>{t(anomalyStatusKey(item.status))}</td>
                <td className="p-3 font-mono text-xs" data-label={t("anomaly.col.date")}>{item.date}</td>
                <td className="p-3" data-label={t("anomaly.col.action")}>
                  {item.status === "open" ? (
                    <button type="button" onClick={() => askAck(item)} disabled={busy === item.alert_id}
                      className="min-h-11 px-3 border border-border text-sm hover:bg-secondary"
                      data-testid={`anomaly-ack-${item.alert_id}`}>
                      {t("anomaly.ack")}
                    </button>
                  ) : (
                    <span className="text-xs text-muted-foreground">{item.acknowledged_by_name || t("anomaly.status.acked")}</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {items.length === 0 && <div className="p-8 text-sm text-muted-foreground text-center">{t("anomaly.empty")}</div>}
      </div>
      <OooAckDialog
        alert={pendingAck}
        role={user?.role}
        busy={busy === pendingAck?.alert_id}
        onClose={() => { if (busy !== pendingAck?.alert_id) setPendingAck(null); }}
        onConfirm={() => pendingAck && ack(pendingAck)}
      />
    </div>
  );
}

function FlaggedPhoto({ item, role, t }) {
  if (item?.type !== "face_mismatch" && item?.type !== "out_of_branch") return null;
  const photo = photoPanel(alertPhotoSource(item), role);
  if (photo.mode === "hidden" || photo.mode === "missing") return null;
  if (photo.mode === "expired") {
    return <p className="text-xs text-muted-foreground mt-1" data-testid={`anomaly-photo-expired-${item.alert_id}`}>{t("geo.photoExpired")}</p>;
  }
  return (
    <div className="mt-2" data-testid={`anomaly-photo-${item.alert_id}`}>
      <div className="text-[10px] label-overline mb-1">{t("geo.photo")}</div>
      <AuthPhoto path={photo.path} title={item.user_name} caption={t("geo.photo")} className="w-16 h-16 object-cover border border-border" alt=""
        fallback={<div className="w-16 h-16 bg-secondary"/>}/>
    </div>
  );
}
