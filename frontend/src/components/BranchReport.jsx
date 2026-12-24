import { useMemo, useState } from "react";
import { MapPinArea, WarningCircle } from "@phosphor-icons/react";
import { useI18n } from "@/lib/i18n";

const OUTSIDE = "Outside / no zone";

export default function BranchReport({ punches, zoneAlerts }) {
  const { t } = useI18n();
  const [filter, setFilter] = useState("all");

  const fmtHm = (m) => (m == null ? "—" : t("reports.hm", { h: Math.floor(m / 60), m: m % 60 }));
  const groupLabel = (name) => (name === OUTSIDE ? t("branch.outside") : name);

  const groups = useMemo(() => {
    const g = {};
    punches.forEach(p => { (g[p.check_in_branch || OUTSIDE] ||= []).push(p); });
    return Object.entries(g).sort((a, b) => (a[0] === OUTSIDE) - (b[0] === OUTSIDE) || b[1].length - a[1].length);
  }, [punches]);

  const shown = filter === "all" ? groups : groups.filter(([name]) => name === filter);

  return (
    <div className="mt-6 space-y-6" data-testid="branch-report">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-0 border border-border bg-card">
        {groups.map(([name, list]) => (
          <button key={name} onClick={() => setFilter(filter === name ? "all" : name)} data-testid={`branch-card-${name}`}
            className={`text-left p-5 border-b md:border-r border-border transition-colors ${filter === name ? "bg-foreground text-background" : "hover:bg-secondary/50"}`}>
            <div className="label-overline mb-1.5 truncate">{groupLabel(name)}</div>
            <div className="font-mono text-2xl font-semibold">{list.length}</div>
            <div className="text-[10px] font-mono opacity-70 mt-0.5">{t("branch.employees", { count: new Set(list.map(p => p.user_id)).size })}</div>
          </button>
        ))}
        <div className={`p-5 border-b border-border ${zoneAlerts > 0 ? "bg-danger/5" : ""}`}>
          <div className="label-overline mb-1.5">{t("branch.alerts")}</div>
          <div className="font-mono text-2xl font-semibold" data-testid="branch-report-alerts">{zoneAlerts}</div>
        </div>
      </div>

      {shown.map(([name, list]) => (
        <div key={name} className="stack-wrap border border-border bg-card overflow-x-auto" data-testid={`branch-group-${name}`}>
          <div className="p-4 border-b border-border flex items-center gap-2">
            {name === OUTSIDE ? <WarningCircle size={16} weight="bold" className="text-yellow-600"/> : <MapPinArea size={16} weight="bold" className="text-primary"/>}
            <span className="label-overline">{groupLabel(name)}</span>
            <span className="font-mono text-xs text-muted-foreground">{t("branch.punches", { count: list.length })}</span>
          </div>
          <table className="stack-table w-full text-sm">
            <thead className="text-[10px] label-overline border-b border-border">
              <tr>
                <th className="text-left p-3">{t("anomaly.col.date")}</th>
                <th className="text-left p-3">{t("overview.employee")}</th>
                <th className="text-left p-3">{t("branch.home")}</th>
                <th className="text-left p-3">{t("branch.in")}</th>
                <th className="text-left p-3">{t("branch.out")}</th>
                <th className="text-left p-3">{t("branch.outAt")}</th>
                <th className="text-right p-3">{t("overview.net")}</th>
              </tr>
            </thead>
            <tbody>
              {list.map(p => (
                <tr key={p.record_id} className="border-b border-border last:border-b-0" data-testid={`punch-row-${p.record_id}`}>
                  <td className="p-3 font-mono text-xs" data-label={t("anomaly.col.date")}>{p.date}</td>
                  <td className="p-3" data-label={t("overview.employee")}>
                    <div className="font-medium">{p.name}</div>
                    {p.field_staff && <span className="text-xs font-mono uppercase text-primary">{t("branch.field")}</span>}
                  </td>
                  <td className="p-3 text-xs" data-label={t("branch.home")}>{p.home_branch || "—"}</td>
                  <td className="p-3 font-mono text-xs" data-label={t("branch.in")}>{p.check_in || "—"}</td>
                  <td className="p-3 font-mono text-xs" data-label={t("branch.out")}>{p.check_out || <span className="text-ok-ink">{t("branch.onDuty")}</span>}</td>
                  <td className="p-3 text-xs" data-label={t("branch.outAt")}>{p.check_out ? groupLabel(p.check_out_branch || OUTSIDE) : "—"}</td>
                  <td className="p-3 font-mono text-right" data-label={t("overview.net")}>{fmtHm(p.net_work_minutes)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
      {groups.length === 0 && <div className="border border-border bg-card p-8 text-center text-sm text-muted-foreground">{t("branch.empty")}</div>}
    </div>
  );
}
