import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { useI18n } from "@/lib/i18n";
import { currentMonth, payrollPrepQuery } from "@/lib/adminTools.mjs";
import { Clock } from "@phosphor-icons/react";

function RankList({ title, rows, empty, render, testid }) {
  return (
    <div className="border border-border bg-card" data-testid={testid}>
      <div className="p-4 border-b border-border label-overline">{title}</div>
      <div className="divide-y divide-border">
        {rows.map((row, index) => (
          <div key={row.user_id} className="p-3 flex items-center justify-between gap-3" data-testid={`${testid}-${row.user_id}`}>
            <div>
              <div className="text-sm font-medium">{index + 1}. {row.name}</div>
              <div className="text-xs text-muted-foreground">{row.site || "—"}</div>
            </div>
            <div className="font-mono text-xs">{render(row)}</div>
          </div>
        ))}
        {rows.length === 0 && <div className="p-6 text-sm text-muted-foreground text-center">{empty}</div>}
      </div>
    </div>
  );
}

export default function PunctualityTab() {
  const { t } = useI18n();
  const [month, setMonth] = useState(currentMonth);
  const [branch, setBranch] = useState("All");
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    api.get("/admin/punctuality", { params: payrollPrepQuery(month, branch) })
      .then(r => setData(r.data))
      .catch(() => toast.error(t("punctuality.loadFail")))
      .finally(() => setLoading(false));
  }, [month, branch, t]);

  const branches = data?.branches || [];

  return (
    <div data-testid="punctuality-tab">
      <div className="flex items-center gap-2 flex-wrap mb-4">
        <Clock size={16} weight="bold" className="text-primary"/>
        <span className="label-overline">{t("punctuality.title")}</span>
        <input type="month" value={month} onChange={e => setMonth(e.target.value)} data-testid="punctuality-month"
          className="bg-background border border-border px-2 py-1.5 text-sm font-mono"/>
        <select value={branch} onChange={e => setBranch(e.target.value)} data-testid="punctuality-branch"
          className="bg-background border border-border px-2 py-1.5 text-sm">
          <option value="All">{t("prep.allBranches")}</option>
          {branches.map(name => <option key={name} value={name}>{name}</option>)}
        </select>
      </div>
      <p className="text-xs text-muted-foreground mb-4">{t("punctuality.help")}</p>
      {loading && <div className="text-sm text-muted-foreground mb-4">{t("common.loading")}</div>}
      <div className="grid lg:grid-cols-3 gap-4">
        <RankList title={t("punctuality.latecomers")} rows={data?.latecomers || []} empty={t("punctuality.emptyLate")}
          testid="punctuality-late" render={row => t("punctuality.lateLine", { count: row.late_count, minutes: row.late_minutes })}/>
        <RankList title={t("punctuality.missed")} rows={data?.missed_checkouts || []} empty={t("punctuality.emptyMissed")}
          testid="punctuality-missed" render={row => t("punctuality.missedLine", { count: row.missed_checkouts })}/>
        <RankList title={t("punctuality.punctual")} rows={data?.punctual || []} empty={t("punctuality.emptyPunctual")}
          testid="punctuality-on-time" render={row => t("punctuality.onTimeLine", { rate: row.on_time_rate, days: row.checkin_days })}/>
      </div>
    </div>
  );
}
