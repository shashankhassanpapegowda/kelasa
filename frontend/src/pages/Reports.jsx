import { useEffect, useState } from "react";
import AppHeader from "@/components/AppHeader";
import { api, API } from "@/lib/api";
import { toast } from "sonner";
import BranchReport from "@/components/BranchReport";
import AlertHistory from "@/components/AlertHistory";
import ManagerFieldVisits from "@/components/employee/ManagerFieldVisits";
import { Download, Calendar, ChartBar, WarningCircle, Clock as ClockIcon, Coffee } from "@phosphor-icons/react";
import { useI18n } from "@/lib/i18n";
import { useAuth } from "@/lib/auth";

import { today as todayStr } from "@/lib/format";
const monthAgoStr = () => {
  const d = new Date(`${todayStr()}T00:00:00+05:30`);
  d.setDate(d.getDate() - 29);
  return d.toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
};

export default function Reports() {
  const { t } = useI18n();
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const [from, setFrom] = useState(monthAgoStr());
  const [to, setTo] = useState(todayStr());
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(false);
  const [view, setView] = useState("employees");
  const [month, setMonth] = useState(todayStr().slice(0, 7));
  const [applied, setApplied] = useState({ from: null, to: null });
  const [branchData, setBranchData] = useState({ punches: [], zone_alerts: 0 });

  const fmtHm = (mins) => {
    const h = Math.floor((mins || 0) / 60);
    const m = (mins || 0) % 60;
    return t("reports.hm", { h, m });
  };

  const load = async () => {
    setLoading(true);
    try {
      const [res, b] = await Promise.all([
        api.get(`/admin/reports?from=${from}&to=${to}`),
        api.get(`/admin/reports/branches?from=${from}&to=${to}`),
      ]);
      setRows(res.data.rows || []);
      setApplied({ from, to });
      setBranchData(b.data);
    } catch (e) {
      toast.error(e?.response?.data?.detail || t("reports.loadFail"));
    } finally { setLoading(false); }
  };

  useEffect(() => { load(); }, []);

  const totals = rows.reduce((acc, r) => ({
    present: acc.present + r.present_days,
    absent: acc.absent + r.absent_days,
    late: acc.late + r.late_days,
    work: acc.work + r.total_work_minutes,
    breakM: acc.breakM + r.total_break_minutes,
    overBreak: acc.overBreak + r.over_break_days,
  }), { present: 0, absent: 0, late: 0, work: 0, breakM: 0, overBreak: 0 });

  const downloadPayroll = async () => {
    try {
      const res = await api.get("/admin/reports/payroll-details.csv", { responseType: "blob" });
      const url = URL.createObjectURL(res.data);
      const a = document.createElement("a");
      a.href = url; a.download = `payroll_details_${new Date().toLocaleDateString("en-CA")}.csv`; a.click();
      URL.revokeObjectURL(url);
      toast.success(t("reports.payrollOk"));
    } catch { toast.error(t("cal.downloadFail")); }
  };

  const downloadSummary = async (format) => {
    try {
      const res = await api.get(`/admin/reports/payroll-summary?month=${month}&format=${format}`, { responseType: "blob" });
      const url = URL.createObjectURL(res.data);
      const a = document.createElement("a");
      a.href = url; a.download = `payroll_summary_${month}.${format}`; a.click();
      URL.revokeObjectURL(url);
      toast.success(t("reports.summaryOk"));
    } catch (e) {
      let msg = t("reports.summaryFail");
      try { msg = JSON.parse(await e.response.data.text()).detail || msg; } catch { /* keep default */ }
      toast.error(typeof msg === "string" ? msg : t("reports.summaryFail"));
    }
  };

  const downloadCsv = async () => {
    try {
      const path = { branches: "/admin/reports/punches.csv", alerts: "/admin/geofence-alerts/history.csv" }[view] || "/admin/reports.csv";
      const res = await api.get(`${path}?from=${from}&to=${to}`, { responseType: "blob" });
      const url = URL.createObjectURL(res.data);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${{ branches: "branch_punches", alerts: "left_area_log" }[view] || "attendance_report"}_${from}_to_${to}.csv`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast.success(t("reports.csvOk"));
    } catch {
      toast.error(t("reports.csvFail"));
    }
  };

  const csvLabel = { branches: t("reports.punchCsv"), alerts: t("reports.leftCsv") }[view] || t("reports.csv");

  return (
    <div className="min-h-screen bg-background flex flex-col">
      <AppHeader/>
      <main className="flex-1">
        <div className="px-4 sm:px-6 py-6">
          <div className="flex items-end justify-between gap-4 flex-wrap">
            <div>
              <div className="label-overline" data-testid="reports-overline">{t("reports.overline")}</div>
              <h1 className="page-title">{t("nav.reports")}</h1>
            </div>
            <div className="flex items-center gap-2 flex-wrap">
              <label className="flex items-center gap-2 text-xs label-overline">
                <Calendar size={14} weight="bold"/> {t("leave.from")}
                <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} data-testid="from-date"
                  className="bg-card border border-border px-2 py-1.5 text-sm font-mono"/>
              </label>
              <label className="flex items-center gap-2 text-xs label-overline">{t("leave.to")}
                <input type="date" value={to} onChange={(e) => setTo(e.target.value)} data-testid="to-date"
                  className="bg-card border border-border px-2 py-1.5 text-sm font-mono"/>
              </label>
              <button onClick={load} className="border border-border bg-card px-3 py-1.5 text-sm hover:bg-secondary" data-testid="apply-range">{t("reports.apply")}</button>
              <span className="inline-flex flex-wrap items-center border border-border bg-card max-w-full" data-testid="payroll-summary-group">
                <input type="month" value={month} onChange={(e) => setMonth(e.target.value)} data-testid="summary-month"
                  className="bg-transparent px-2 py-1.5 text-sm font-mono border-r border-border"/>
                <button onClick={() => downloadSummary("xlsx")} data-testid="download-summary-xlsx"
                  className="px-3 py-1.5 text-sm inline-flex items-center gap-2 hover:bg-secondary transition-colors">
                  <Download size={14} weight="bold"/> {t("reports.monthExcel")}
                </button>
                <button onClick={() => downloadSummary("csv")} data-testid="download-summary-csv"
                  className="px-3 py-1.5 text-sm border-l border-border hover:bg-secondary transition-colors">{t("reports.csv")}</button>
              </span>
              {isAdmin && (
                <button onClick={downloadPayroll} className="border border-border bg-card px-3 py-1.5 text-sm inline-flex items-center gap-2 hover:border-foreground" data-testid="download-payroll">
                  <Download size={14} weight="bold"/> {t("reports.payroll")}
                </button>
              )}
              <button onClick={downloadCsv} className="bg-foreground text-background px-3 py-1.5 text-sm inline-flex items-center gap-2 hover:bg-primary" data-testid="download-csv">
                <Download size={14} weight="bold"/> {csvLabel}
              </button>
            </div>
          </div>

          <div className="mt-6 inline-flex border border-border bg-card" data-testid="report-view-toggle">
            {[["employees", t("reports.byEmployee")], ["branches", t("reports.byBranch")], ["alerts", t("reports.leftArea")]].map(([id, label]) => (
              <button key={id} onClick={() => setView(id)} data-testid={`report-view-${id}`}
                className={`px-4 py-2 text-xs uppercase tracking-[0.15em] transition-colors ${view === id ? "bg-foreground text-background" : "hover:bg-secondary"}`}>{label}</button>
            ))}
          </div>

          {view === "alerts" && <div className="mt-6"><AlertHistory from={applied.from} to={applied.to} showDownload={false}/></div>}
          {view === "branches" && <BranchReport punches={branchData.punches || []} zoneAlerts={branchData.zone_alerts || 0}/>}

          <ManagerFieldVisits/>

          {view === "employees" && <>
          {/* Totals strip */}
          <div className="mt-6 grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-0 border border-border bg-card">
            <Tot label={t("reports.presentDays")} value={totals.present} testid="total-present"/>
            <Tot label={t("reports.absentDays")} value={totals.absent} testid="total-absent"/>
            <Tot label={t("reports.lateDays")} value={totals.late} testid="total-late" warn={totals.late > 0}/>
            <Tot label={t("reports.overBreakDays")} value={totals.overBreak} testid="total-overbreak" warn={totals.overBreak > 0}/>
            <Tot label={t("reports.totalWork")} value={fmtHm(totals.work)} testid="total-work"/>
            <Tot label={t("reports.totalBreak")} value={fmtHm(totals.breakM)} testid="total-break"/>
          </div>

          {loading && <div className="loading-bar mt-2"/>}

          {/* Table */}
          <div className="stack-wrap mt-6 border border-border bg-card overflow-x-auto">
            <table className="stack-table w-full text-sm" data-testid="reports-table">
              <thead className="text-[10px] label-overline border-b border-border">
                <tr>
                  <th className="text-left p-3">{t("overview.employee")}</th>
                  <th className="text-left p-3">{t("dash.shift")}</th>
                  <th className="text-left p-3">{t("reports.punchedAt")}</th>
                  <th className="text-right p-3">{t("status.present")}</th>
                  <th className="text-right p-3">{t("status.absent")}</th>
                  <th className="text-right p-3" title={t("reports.offNoShiftTitle")}>{t("reports.offNoShift")}</th>
                  <th className="text-right p-3">{t("reports.lateDays")}</th>
                  <th className="text-right p-3">{t("reports.lateMins")}</th>
                  <th className="text-right p-3">{t("reports.netWork")}</th>
                  <th className="text-right p-3">{t("reports.breakHead")}</th>
                  <th className="text-right p-3">{t("reports.overBrk")}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map(r => (
                  <tr key={r.user_id} className="border-b border-border hover:bg-secondary/40" data-testid={`report-row-${r.user_id}`}>
                    <td className="p-3" data-label={t("overview.employee")}>
                      <div className="font-medium">{r.name}</div>
                      <div className="text-xs text-muted-foreground break-all">{r.email}</div>
                    </td>
                    <td className="p-3 font-mono text-xs" data-label={t("dash.shift")}>
                      {r.shift_start ? `${r.shift_start}${r.shift_end ? ` – ${r.shift_end}` : ""}` : <span className="text-yellow-700">—</span>}
                      <div className="text-[10px] text-muted-foreground">{t("reports.brk", { mins: r.break_max_minutes })}</div>
                    </td>
                    <td className="p-3 text-xs max-w-[220px]" data-label={t("reports.punchedAt")}>{(r.punch_branches || "—").replaceAll("Outside / no zone", t("branch.outside"))}</td>
                    <td className="p-3 font-mono text-right" data-label={t("status.present")}>{r.present_days}</td>
                    <td className={`p-3 font-mono text-right ${r.absent_days > 0 ? "text-danger" : ""}`} data-label={t("status.absent")}>{r.absent_days}</td>
                    <td className="p-3 font-mono text-right text-muted-foreground" data-label={t("reports.offNoShift")}>{r.weekly_off_days} · {r.no_shift_days}</td>
                    <td className={`p-3 font-mono text-right ${r.late_days > 0 ? "text-danger" : ""}`} data-label={t("reports.lateDays")}>{r.late_days}</td>
                    <td className={`p-3 font-mono text-right ${r.total_late_minutes > 0 ? "text-danger" : ""}`} data-label={t("reports.lateMins")}>{r.total_late_minutes}</td>
                    <td className="p-3 font-mono text-right font-semibold" data-label={t("reports.netWork")}>
                      {fmtHm(r.total_work_minutes)}
                      {r.auto_closed_sessions > 0 && <div className="text-[10px] font-normal text-yellow-700" title={t("reports.autoClosedTitle")} data-testid={`auto-closed-${r.user_id}`}>{t("reports.autoClosed", { count: r.auto_closed_sessions })}</div>}
                    </td>
                    <td className="p-3 font-mono text-right" data-label={t("reports.breakHead")}>{t("reports.breakMins", { mins: r.total_break_minutes })}</td>
                    <td className={`p-3 font-mono text-right ${r.over_break_days > 0 ? "text-yellow-800" : ""}`} data-label={t("reports.overBrk")}>{r.over_break_days}</td>
                  </tr>
                ))}
                {rows.length === 0 && !loading && (
                  <tr><td colSpan={11} className="empty-state">{t("reports.empty")}</td></tr>
                )}
              </tbody>
            </table>
          </div>
          </>}

          <p className="mt-4 text-xs text-muted-foreground flex items-start gap-1.5 max-w-2xl">
            <WarningCircle size={14} weight="bold" className="mt-0.5 shrink-0"/>
            {t("reports.help")}
          </p>
        </div>
      </main>
    </div>
  );
}

const Tot = ({ label, value, testid, warn }) => (
  <div className={`p-5 border-b lg:border-b-0 lg:border-r last:border-r-0 border-border ${warn ? "bg-danger/5" : ""}`}>
    <div className="label-overline mb-1.5">{label}</div>
    <div className="font-mono text-2xl font-semibold tracking-tight" data-testid={testid}>{value}</div>
  </div>
);
