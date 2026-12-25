import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { PunchProof } from "@/components/FaceVerified";
import { faceProof } from "@/lib/punchPhoto.mjs";
import PhotoModal from "@/components/admin/PhotoModal";
import CelebrationsCard from "@/components/CelebrationsCard";
import CelebrationBanner from "@/components/CelebrationBanner";
import { fmtTime, fmtDuration, fmtAcc, accClass, today } from "@/lib/format";
import AbsentToday from "@/components/AbsentToday";
import LateToday from "@/components/LateToday";
import { lateLabel } from "@/lib/lateToday.mjs";
import { OfflineSyncBadge } from "@/components/OfflineBanner";
import MorningDigest from "@/components/admin/MorningDigest";
import { useI18n } from "@/lib/i18n";
import { Users, Pulse, Clock, CheckSquare, WarningCircle, AirplaneTilt, Hourglass, MapPin, ShieldWarning } from "@phosphor-icons/react";
import ProxyBadge from "@/components/ProxyBadge";

const branchLabel = (name, t) => (name === "Unassigned" ? t("admin.unassigned") : name);

export default function OverviewTab() {
  const { t } = useI18n();
  const [stats, setStats] = useState(null);
  const [insights, setInsights] = useState(null);
  const [anomalies, setAnomalies] = useState(null);
  const [date, setDate] = useState(today());
  const [attendance, setAttendance] = useState([]);
  const [photoModal, setPhotoModal] = useState(null);

  useEffect(() => {
    api.get("/admin/stats").then(r => setStats(r.data)).catch(() => toast.error(t("overview.statsFail")));
    api.get("/admin/insights").then(r => setInsights(r.data)).catch(() => toast.error(t("overview.insightsFail")));
    api.get("/admin/anomalies/summary").then(r => setAnomalies(r.data)).catch(() => {});
  }, [t]);

  useEffect(() => {
    api.get(`/admin/attendance?date=${date}`).then(r => setAttendance(r.data.records || [])).catch(() => {});
  }, [date]);

  const branches = insights?.branches || [];
  const maxBar = Math.max(1, ...branches.map(row => row.present + row.late + row.absent));

  return (
    <div data-testid="overview-tab">
      <div className="-mt-6 mb-6"><CelebrationBanner/><CelebrationsCard/></div>
      <MorningDigest/>
      <div className="grid grid-cols-2 lg:grid-cols-4 xl:grid-cols-7 gap-0 border border-border bg-card overflow-visible">
        <Stat label={t("overview.headcount")} value={stats?.total_employees ?? "—"} icon={<Users size={18} weight="bold"/>} testid="stat-employees"/>
        <Stat label={t("overview.onDutyNow")} value={stats?.on_duty ?? "—"} icon={<Pulse size={18} weight="bold"/>} accent testid="stat-on-duty"/>
        <Stat label={t("overview.checkins")} value={stats?.today_checkins ?? "—"} icon={<CheckSquare size={18} weight="bold"/>} testid="stat-checkins"/>
        <Stat label={t("overview.lateToday")} value={stats?.late_today ?? "—"} icon={<WarningCircle size={18} weight="bold"/>} testid="stat-late"/>
        <Stat label={t("overview.onLeave")} value={stats?.on_leave_today ?? "—"} icon={<AirplaneTilt size={18} weight="bold"/>} testid="stat-on-leave"/>
        <Stat label={t("overview.leavePending")} value={stats?.pending_leave ?? "—"} icon={<Hourglass size={18} weight="bold"/>} testid="stat-pending-leave"/>
        <Stat label={t("overview.workHrsToday")} value={fmtDuration(stats?.total_work_minutes_today, t)} icon={<Clock size={18} weight="bold"/>} testid="stat-workhours" fit wide/>
      </div>

      <div className="mt-6"><AbsentToday heading={t("overview.absentToday")}/></div>
      <div className="mt-6"><LateToday heading={t("late.title")} showBranchFilter/></div>

      <a href="#anomalies" className="mt-6 border border-border bg-card p-4 flex items-start justify-between gap-3 flex-wrap hover:bg-secondary" data-testid="overview-anomalies">
        <div className="flex items-start gap-3 min-w-0">
          <ShieldWarning size={18} weight="bold" className="text-danger mt-0.5 shrink-0"/>
          <div className="min-w-0">
            <div className="label-overline">{t("anomaly.overview")}</div>
            <p className="text-xs text-muted-foreground mt-1 break-words">{t("anomaly.overviewHelp")}</p>
          </div>
        </div>
        <div className="text-right">
          <div className="stat-value" data-testid="overview-anomalies-count">{anomalies?.open_count ?? "—"}</div>
          <div className="text-[10px] uppercase tracking-[0.14em] text-primary mt-1">{t("anomaly.openView")}</div>
        </div>
      </a>

      <div className="mt-6 border border-border bg-card" data-testid="branch-today">
        <div className="p-4 border-b border-border flex items-center justify-between gap-3 flex-wrap">
          <span className="label-overline">{t("overview.todayByBranch")}</span>
          <div className="flex flex-wrap gap-3 text-[10px] uppercase tracking-[0.14em] text-muted-foreground">
            <span className="inline-flex items-center gap-1"><i className="inline-block w-2 h-2 bg-ok"/>{t("overview.onTime")}</span>
            <span className="inline-flex items-center gap-1"><i className="inline-block w-2 h-2 bg-danger"/>{t("overview.late")}</span>
            <span className="inline-flex items-center gap-1"><i className="inline-block w-2 h-2 bg-foreground/20"/>{t("overview.absent")}</span>
          </div>
        </div>
        <div className="divide-y divide-border">
          {branches.map(row => {
            const width = (count) => `${(count / maxBar) * 100}%`;
            return (
              <div key={row.branch} className="p-4" data-testid={`branch-row-${row.branch}`}>
                <div className="flex items-baseline justify-between gap-3 flex-wrap">
                  <span className="text-sm font-medium">{branchLabel(row.branch, t)}</span>
                  <span className="font-mono text-[11px] text-muted-foreground">
                    {t("overview.branchSummary", { present: row.present, late: row.late, absent: row.absent })}
                    {row.on_leave ? ` · ${t("overview.branchLeave", { count: row.on_leave })}` : ""}
                  </span>
                </div>
                <div className="mt-2 h-3 w-full bg-secondary flex overflow-hidden" aria-hidden="true">
                  <div className="h-full bg-ok" style={{ width: width(row.present) }}/>
                  <div className="h-full bg-danger" style={{ width: width(row.late) }}/>
                  <div className="h-full bg-foreground/15" style={{ width: width(row.absent) }}/>
                </div>
              </div>
            );
          })}
          {insights && branches.length === 0 && <div className="p-6 text-sm text-muted-foreground">{t("overview.noStaff")}</div>}
          {!insights && <div className="p-4"><div className="skeleton h-3 w-full mb-2"/><div className="skeleton h-3 w-4/5"/><span className="sr-only">{t("overview.loading")}</span></div>}
        </div>
      </div>

      <div className="mt-6 grid sm:grid-cols-2 xl:grid-cols-4 border border-border bg-card">
        <div className="p-4 border-b sm:border-r xl:border-b-0 border-border" data-testid="insight-pending">
          <div className="label-overline mb-3">{t("overview.pendingApprovals")}</div>
          <a href="#leave" className="flex items-center justify-between py-1.5 text-sm hover:text-primary" data-testid="insight-pending-leave">
            <span>{t("overview.leave")}</span><span className="font-mono">{insights?.pending?.leave ?? "—"}</span>
          </a>
          <a href="#corrections" className="flex items-center justify-between py-1.5 text-sm hover:text-primary" data-testid="insight-pending-regularisation">
            <span>{t("overview.regularisation")}</span><span className="font-mono">{insights?.pending?.regularisations ?? "—"}</span>
          </a>
          <div className="flex items-center justify-between py-1.5 text-sm" data-testid="insight-pending-faces">
            <span>{t("overview.faceChecks")}</span><span className="font-mono">{insights?.pending?.face_checks ?? "—"}</span>
          </div>
        </div>
        <div className="p-4 border-b xl:border-b-0 xl:border-r border-border" data-testid="insight-late">
          <div className="label-overline mb-3">{t("overview.lateTodayHeading")}</div>
          <div className="space-y-2">
            {(insights?.top_late || []).map(row => (
              <div key={row.user_id} className="flex items-baseline justify-between gap-2 text-sm">
                <span className="truncate">{row.name}<span className="block text-[10px] text-muted-foreground">{branchLabel(row.site, t)}</span></span>
                <span className="font-mono text-xs text-danger shrink-0">{lateLabel(row.late_by_minutes, t)}</span>
              </div>
            ))}
            {insights && (insights.top_late || []).length === 0 && <div className="text-sm text-muted-foreground">{t("overview.noLate")}</div>}
          </div>
        </div>
        <div className="p-4 border-b sm:border-b-0 sm:border-r border-border" data-testid="insight-visits">
          <div className="label-overline mb-3 inline-flex items-center gap-1"><MapPin size={12} weight="bold"/> {t("overview.fieldVisits")}</div>
          <div className="stat-value" data-testid="insight-visits-total">{insights?.visits?.total ?? "—"}</div>
          <div className="mt-2 space-y-1">
            {(insights?.visits?.by_branch || []).slice(0, 4).map(row => (
              <div key={row.branch} className="flex justify-between text-xs text-muted-foreground">
                <span className="truncate">{branchLabel(row.branch, t)}</span><span className="font-mono">{row.count}</span>
              </div>
            ))}
            {insights && !insights.visits?.total && <div className="text-sm text-muted-foreground">{t("overview.noVisits")}</div>}
          </div>
        </div>
        <div className="p-4" data-testid="insight-documents">
          <div className="label-overline mb-3">{t("overview.documentVault")}</div>
          <div className="stat-value" data-testid="insight-documents-missing">{insights?.documents?.missing ?? "—"}</div>
          <div className="text-xs text-muted-foreground mt-1">
            {t("overview.missingPaperwork")}
            {insights?.documents ? ` · ${t("overview.docsComplete", { complete: insights.documents.complete, staff: insights.documents.staff })}` : ""}
          </div>
          <a href="#documents" className="inline-block mt-3 text-xs uppercase tracking-[0.14em] text-primary">{t("overview.openDocuments")}</a>
        </div>
      </div>

      <div className="mt-6 border border-border bg-card">
        <div className="p-4 border-b border-border"><span className="label-overline">{t("overview.headcountByDept")}</span></div>
        <div className="divide-y divide-border max-h-[220px] overflow-y-auto" data-testid="dept-breakdown">
          {(insights?.departments || []).map(d => (
            <div key={d.name} className="p-3 flex items-center justify-between">
              <span className="text-sm">{d.name === "Unassigned" ? t("admin.unassigned") : d.name}</span>
              <span className="font-mono text-sm">{d.count}</span>
            </div>
          ))}
          {(insights?.departments || []).length === 0 && <div className="p-6 text-sm text-muted-foreground">{t("overview.noEmployees")}</div>}
        </div>
      </div>

      <div className="mt-6 border border-border bg-card">
        <div className="p-4 flex items-center justify-between border-b border-border flex-wrap gap-2">
          <span className="label-overline">{t("overview.attendanceLog")}</span>
          <div className="flex items-center gap-3">
            <input type="date" value={date} onChange={e => setDate(e.target.value)} data-testid="date-filter"
              className="bg-background border border-border px-3 py-1.5 text-sm font-mono"/>
            <span className="font-mono text-xs text-muted-foreground">{t("overview.sessions", { count: attendance.length })}</span>
          </div>
        </div>
        <div className="stack-wrap md:max-h-[520px] md:overflow-auto" data-testid="attendance-log">
          <table className="stack-table w-full text-sm">
            <thead className="text-[10px] label-overline">
              <tr className="border-b border-border">
                <th className="text-left p-3">{t("overview.employee")}</th>
                <th className="text-left p-3">{t("overview.inOut")}</th>
                <th className="text-left p-3">{t("overview.photos")}</th>
                <th className="text-right p-3">{t("overview.net")}</th>
              </tr>
            </thead>
            <tbody>
              {attendance.map(r => (
                <tr key={r.record_id} className="border-b border-border hover:bg-secondary/40">
                  <td className="p-3" data-label={t("overview.employee")}>
                    <div className="font-medium">{r.name || r.user_id}</div>
                    <div className="text-xs text-muted-foreground">{r.email}</div>
                    <div className="mt-1"><ProxyBadge record={r}/></div>
                    <div className="text-[10px] font-mono text-muted-foreground mt-0.5 space-y-0.5">
                      {r.timing ? (
                        r.timing.off || !r.timing.working ? (
                          <div data-testid={`scheduled-off-${r.record_id}`}>{t("overview.scheduledOff")}</div>
                        ) : (
                          <>
                            <div data-testid={`scheduled-${r.record_id}`}>
                              {t("overview.scheduled", { start: r.timing.start, end: r.timing.end })}
                              {r.timing.break_minutes != null ? ` · ${t("overview.breakMins", { mins: r.timing.break_minutes })}` : ""}
                            </div>
                            {r.net_work_minutes != null && r.timing.scheduled_work_minutes != null && (
                              <div data-testid={`worked-vs-scheduled-${r.record_id}`}>
                                {t("overview.workedVsScheduled", { worked: fmtDuration(r.net_work_minutes, t), scheduled: fmtDuration(r.timing.scheduled_work_minutes, t) })}
                              </div>
                            )}
                          </>
                        )
                      ) : (
                        <div>{r.shift_end ? t("overview.shiftRange", { start: r.shift_start || "—", end: r.shift_end }) : t("overview.shift", { start: r.shift_start || "—" })}</div>
                      )}
                    </div>
                  </td>
                  <td className="p-3 font-mono text-xs" data-label={t("overview.inOut")}>
                    <div className="flex items-center gap-1.5">
                      <span>{fmtTime(r.check_in)}</span>
                      {r.late_by_minutes > 0 && <span className="text-[9px] uppercase bg-danger/15 text-danger px-1">+{r.late_by_minutes}m</span>}
                      <OfflineSyncBadge record={r}/>
                    </div>
                    <div className={`text-[10px] ${accClass(r.check_in_accuracy)}`}>{fmtAcc(r.check_in_accuracy)}</div>
                    <div className="mt-1 flex items-center gap-1.5 flex-wrap">
                      {r.check_out ? fmtTime(r.check_out) : <span className="text-ok-ink">{t("overview.live")}</span>}
                      {r.early_by_minutes > 0 && <span className="text-[9px] uppercase bg-[#FEF3C7] text-[#B45309] px-1" data-testid={`early-${r.record_id}`}>{t("overview.early", { mins: r.early_by_minutes })}</span>}
                    </div>
                    {r.total_break_minutes > 0 && (
                      <div className="text-[10px] text-muted-foreground mt-0.5">
                        {t("overview.break", { mins: r.total_break_minutes })} {r.over_break && <span className="text-yellow-700">{t("overview.overBreak")}</span>}
                      </div>
                    )}
                  </td>
                  <td className="p-3" data-label={t("overview.photos")}>
                    <div className="flex items-center gap-1.5 flex-wrap justify-end md:justify-start">
                      <PunchProof record={r} prefix="check_in" className="w-9 h-9 object-cover" testId={`photo-in-${r.record_id}`}
                        onOpen={(path) => setPhotoModal({ path, label: t("overview.checkIn"), record: r, kind: "in" })}/>
                      <PunchProof record={r} prefix="check_out" className="w-9 h-9 object-cover" testId={`photo-out-${r.record_id}`}
                        onOpen={(path) => setPhotoModal({ path, label: t("overview.checkOut"), record: r, kind: "out" })}/>
                      {!faceProof(r, "check_in").path && !faceProof(r, "check_out").path
                        && !faceProof(r, "check_in").verified && !faceProof(r, "check_out").verified
                        && <span className="text-xs text-muted-foreground">—</span>}
                    </div>
                  </td>
                  <td className="p-3 font-mono text-right" data-label={t("overview.net")}>{fmtDuration(r.net_work_minutes ?? r.duration_minutes, t)}</td>
                </tr>
              ))}
              {attendance.length === 0 && (
                <tr><td colSpan={4} className="empty-state">{t("overview.noSessions")}</td></tr>
              )}
            </tbody>
          </table>
        </div>
        <p className="px-4 py-3 text-[11px] text-muted-foreground border-t border-border">
          {t("overview.timingNote")}
        </p>
      </div>

      <PhotoModal data={photoModal} onClose={() => setPhotoModal(null)}/>
    </div>
  );
}

const Stat = ({ label, value, icon, accent, testid, fit, wide }) => (
  <div className={`p-3 sm:p-4 xl:p-3 border-b xl:border-b-0 border-r last:border-r-0 border-border overflow-visible min-w-0 ${wide ? "col-span-2 lg:col-span-1" : ""} ${accent ? "bg-secondary/30" : ""}`}>
    <div className="flex items-center justify-between gap-2 min-w-0">
      <span className="label-overline min-w-0 whitespace-nowrap">{label}</span>
      <span className="text-muted-foreground shrink-0 hidden 2xl:inline">{icon}</span>
    </div>
    <div className={`${fit ? "stat-value-fit" : "stat-value"} mt-3`} data-testid={testid}>{value}</div>
  </div>
);
