import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { useI18n } from "@/lib/i18n";
import { currentMonth, hoursLabel, payrollPrepQuery } from "@/lib/adminTools.mjs";
import { DownloadSimple, CalendarBlank } from "@phosphor-icons/react";

export default function PayrollPrepTab() {
  const { t } = useI18n();
  const [month, setMonth] = useState(currentMonth);
  const [branch, setBranch] = useState("All");
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);

  const load = () => {
    setBusy(true);
    api.get("/admin/payroll-prep", { params: payrollPrepQuery(month, branch) })
      .then(r => setData(r.data))
      .catch(() => toast.error(t("prep.loadFail")))
      .finally(() => setBusy(false));
  };
  useEffect(() => { load(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [month, branch]);

  const download = async () => {
    try {
      const res = await api.get("/admin/payroll-prep.csv", { params: payrollPrepQuery(month, branch), responseType: "blob" });
      const url = URL.createObjectURL(res.data);
      const a = document.createElement("a");
      a.href = url;
      a.download = `payroll_prep_${month}.csv`;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      toast.error(t("prep.csvFail"));
    }
  };

  const branches = data?.branches || [];
  const rows = data?.rows || [];

  return (
    <div className="border border-border bg-card" data-testid="payroll-prep-tab">
      <div className="p-4 border-b border-border flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-2">
          <CalendarBlank size={16} weight="bold" className="text-primary"/>
          <span className="label-overline">{t("prep.title")}</span>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <input type="month" value={month} onChange={e => setMonth(e.target.value)} data-testid="prep-month"
            className="bg-background border border-border px-2 py-1.5 text-sm font-mono"/>
          <select value={branch} onChange={e => setBranch(e.target.value)} data-testid="prep-branch"
            className="bg-background border border-border px-2 py-1.5 text-sm">
            <option value="All">{t("prep.allBranches")}</option>
            {branches.map(name => <option key={name} value={name}>{name}</option>)}
          </select>
          <button type="button" onClick={download} data-testid="prep-csv"
            className="bg-foreground text-background px-3 py-2 text-sm inline-flex items-center gap-1.5">
            <DownloadSimple size={14} weight="bold"/> {t("prep.csv")}
          </button>
        </div>
      </div>
      <p className="px-4 pt-3 text-xs text-muted-foreground">{t("prep.help")}</p>
      <div className="overflow-x-auto" data-testid="prep-table-scroll">
        <table className="w-full min-w-[760px] text-sm" data-testid="prep-table">
          <thead>
            <tr className="text-left text-xs text-muted-foreground border-b border-border">
              <th className="p-3 whitespace-nowrap">{t("prep.employee")}</th>
              <th className="p-3 whitespace-nowrap">{t("prep.branch")}</th>
              <th className="p-3 whitespace-nowrap">{t("prep.present")}</th>
              <th className="p-3 whitespace-nowrap">{t("prep.late")}</th>
              <th className="p-3 whitespace-nowrap">{t("prep.half")}</th>
              <th className="p-3 whitespace-nowrap">{t("prep.leave")}</th>
              <th className="p-3 whitespace-nowrap">{t("prep.lop")}</th>
              <th className="p-3 whitespace-nowrap">{t("prep.hours")}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(row => (
              <tr key={row.user_id} className="border-b border-border" data-testid={`prep-row-${row.user_id}`}>
                <td className="p-3 whitespace-nowrap">
                  <div className="font-medium">{row.name}</div>
                  <div className="text-[10px] font-mono text-muted-foreground">{row.employee_code || "—"}</div>
                </td>
                <td className="p-3 whitespace-nowrap">{row.site || t("admin.unassigned")}</td>
                <td className="p-3 font-mono whitespace-nowrap">{row.present_days}</td>
                <td className="p-3 font-mono whitespace-nowrap">{t("prep.lateCell", { count: row.late_count, minutes: row.late_minutes })}</td>
                <td className="p-3 font-mono whitespace-nowrap">{row.half_days}</td>
                <td className="p-3 font-mono whitespace-nowrap">{row.approved_leave_days}</td>
                <td className="p-3 font-mono whitespace-nowrap">{row.unpaid_lop_days}</td>
                <td className="p-3 font-mono whitespace-nowrap">{hoursLabel(row.worked_hours)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!busy && rows.length === 0 && (
          <div className="p-8 text-sm text-muted-foreground text-center" data-testid="prep-empty">{t("prep.empty")}</div>
        )}
      </div>
    </div>
  );
}
