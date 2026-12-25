import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { ClockCounterClockwise, MagnifyingGlass, CaretLeft, CaretRight } from "@phosphor-icons/react";
import { useI18n } from "@/lib/i18n";

const VERB = {
  employee_added: "activity.verb.employee_added",
  employee_removed: "activity.verb.employee_removed",
  employee_assigned: "activity.verb.employee_assigned",
  shift_updated: "activity.verb.shift_updated",
  work_timing_updated: "activity.verb.work_timing_updated",
  work_timing_cleared: "activity.verb.work_timing_cleared",
  work_timing_override: "activity.verb.work_timing_override",
  work_timing_override_cleared: "activity.verb.work_timing_override_cleared",
  work_timing_copied: "activity.verb.work_timing_copied",
  role_changed: "activity.verb.role_changed",
  scope_updated: "activity.verb.scope_updated",
  leave_approved: "activity.verb.leave_approved",
  leave_rejected: "activity.verb.leave_rejected",
  leave_type_added: "activity.verb.leave_type_added",
  password_set: "activity.verb.password_set",
  site_added: "activity.verb.site_added",
  site_removed: "activity.verb.site_removed",
  branch_updated: "activity.verb.branch_updated",
  field_staff_changed: "activity.verb.field_staff_changed",
  geofence_settings: "activity.verb.geofence_settings",
  bank_approved: "activity.verb.bank_approved",
  bank_rejected: "activity.verb.bank_rejected",
  bank_change_requested: "activity.verb.bank_change_requested",
  profile_updated: "activity.verb.profile_updated",
  payroll_export: "activity.verb.payroll_export",
  payroll_generated: "activity.verb.payroll_generated",
  payroll_settings_saved: "activity.verb.payroll_settings_saved",
  payroll_settings_copied: "activity.verb.payroll_settings_copied",
  salary_structure_saved: "activity.verb.salary_structure_saved",
  salary_structures_imported: "activity.verb.salary_structures_imported",
  payroll_ndp_override: "activity.verb.payroll_ndp_override",
  payroll_adjustment: "activity.verb.payroll_adjustment",
  payroll_approved: "activity.verb.payroll_approved",
  payroll_published: "activity.verb.payroll_published",
  payroll_revised: "activity.verb.payroll_revised",
  payroll_notified: "activity.verb.payroll_notified",
  payroll_ndp_refreshed: "activity.verb.payroll_ndp_refreshed",
  payroll_exported: "activity.verb.payroll_exported",
  payroll_imported: "activity.verb.payroll_imported",
  payslip_downloaded: "activity.verb.payslip_downloaded",
  payslips_zip: "activity.verb.payslips_zip",
  payslip_template_saved: "activity.verb.payslip_template_saved",
  payroll_recurring_added: "activity.verb.payroll_recurring_added",
  payroll_recurring_ended: "activity.verb.payroll_recurring_ended",
  payslip_query: "activity.verb.payslip_query",
  payslip_query_replied: "activity.verb.payslip_query_replied",
  holiday_added: "activity.verb.holiday_added",
  face_enroll: "activity.verb.face_enroll",
  face_reset: "activity.verb.face_reset",
  face_blocked: "activity.verb.face_blocked",
  face_enroll_blocked: "activity.verb.face_enroll_blocked",
  face_review_ok: "activity.verb.face_review_ok",
  face_review_mismatch: "activity.verb.face_review_mismatch",
  holiday_removed: "activity.verb.holiday_removed",
  announcement_posted: "activity.verb.announcement_posted",
  announcement_removed: "activity.verb.announcement_removed",
  data_export: "activity.verb.data_export",
  regularization_requested: "activity.verb.regularization_requested",
  offline_punch_synced: "activity.verb.offline_punch_synced",
  visit_logged: "activity.verb.visit_logged",
  regularization_approved: "activity.verb.regularization_approved",
  regularization_rejected: "activity.verb.regularization_rejected",
  employees_imported: "activity.verb.employees_imported",
  roster_applied: "activity.verb.roster_applied",
};
const FIELD = {
  shift_start: "activity.field.shift_start", shift_end: "activity.field.shift_end", break_max_minutes: "activity.field.break_max_minutes", timezone: "activity.field.timezone",
  manager_id: "activity.field.manager_id", department: "activity.field.department", site: "activity.field.site", email: "activity.field.email", name: "activity.field.name",
  esi_not_applicable: "activity.field.esi_not_applicable", epf_not_applicable: "activity.field.epf_not_applicable", uan: "activity.field.uan", esi: "activity.field.esi", dob: "activity.field.dob",
  wedding_anniversary: "activity.field.wedding_anniversary", date_of_joining: "activity.field.date_of_joining", weekly_off: "activity.field.weekly_off",
};
const DAY_KEYS = ["cal.mon", "cal.tue", "cal.wed", "cal.thu", "cal.fri", "cal.sat", "cal.sun"];
const humanAction = (a) => (a || "").replace(/_/g, " ").replace(/^\w/, c => c.toUpperCase());

export const sentence = (e, t) => {
  const key = VERB[e.action];
  const target = e.target_name || t("activity.someone");
  if (key) return t(key, { t: target });
  const action = humanAction(e.action);
  return e.target_name ? t("activity.fallbackTarget", { action, name: e.target_name }) : action;
};

export const humanDetails = (d, t) => {
  if (!d) return "";
  const parts = d.replace(/\[([\d,\s]*)\]/g, (_, l) => l.split(/,\s*/).filter(Boolean).map(n => t(DAY_KEYS[+n]) || n).join("/")).split(/,\s+(?=\w+=)|,(?=\w+=)/).map(p => {
    const m = p.match(/^(\w+)=(.*)$/);
    if (m) {
      const f = FIELD[m[1]] ? t(FIELD[m[1]]) : m[1].replace(/_/g, " ");
      const v = m[2];
      if (v === "None" || v === "") return t("activity.cleared", { field: f });
      if (m[1] === "manager_id") return t("activity.changed", { field: f });
      if (m[1] === "weekly_off") return t("activity.setTo", { field: f, value: v.replace(/\//g, ", ") });
      return t("activity.setTo", { field: f, value: v });
    }
    return FIELD[p] ? t("activity.updated", { field: t(FIELD[p]) }) : p.replace(/→/g, t("activity.to"));
  });
  return parts.join(" · ");
};

const inputCls = "bg-background border border-border px-3 py-2 text-sm";

export default function ActivityTab() {
  const { t, locale } = useI18n();
  const [data, setData] = useState({ entries: [], total: 0, actions: [], page: 1, page_size: 25 });
  const [f, setF] = useState({ action: "", person: "", q: "", from: "", to: "" });
  const [page, setPage] = useState(1);

  useEffect(() => {
    const params = { page, page_size: 25, ...Object.fromEntries(Object.entries(f).filter(([, v]) => v)) };
    const timer = setTimeout(() => {
      api.get("/admin/activity", { params }).then(r => setData(r.data)).catch(() => toast.error(t("activity.loadFail")));
    }, 250);
    return () => clearTimeout(timer);
  }, [f, page, t]);

  const set = (k) => (e) => { setPage(1); setF({ ...f, [k]: e.target.value }); };
  const pages = Math.max(1, Math.ceil(data.total / data.page_size));
  const actionLabel = (a) => (VERB[a] ? t(VERB[a], { t: t("activity.someone") }) : humanAction(a));

  return (
    <div className="border border-border bg-card w-full" data-testid="activity-tab">
      <div className="p-4 border-b border-border flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-2">
          <ClockCounterClockwise size={16} weight="bold" className="text-primary"/>
          <span className="label-overline">{t("activity.title")}</span>
        </div>
        <span className="font-mono text-xs text-muted-foreground" data-testid="activity-total">{t("activity.events", { count: data.total })}</span>
      </div>
      <div className="p-4 border-b border-border grid sm:grid-cols-2 lg:grid-cols-5 gap-2" data-testid="activity-filters">
        <div className="relative lg:col-span-2">
          <MagnifyingGlass size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground"/>
          <input value={f.q} onChange={set("q")} placeholder={t("activity.search")} className={`${inputCls} w-full pl-8`} data-testid="activity-search"/>
        </div>
        <select value={f.action} onChange={set("action")} className={inputCls} data-testid="activity-action-filter">
          <option value="">{t("activity.allActions")}</option>
          {data.actions.map(a => <option key={a} value={a}>{actionLabel(a)}</option>)}
        </select>
        <input value={f.person} onChange={set("person")} placeholder={t("activity.personPh")} className={inputCls} data-testid="activity-person-filter"/>
        <div className="flex gap-2">
          <input type="date" value={f.from} onChange={set("from")} className={`${inputCls} w-full`} data-testid="activity-from"/>
          <input type="date" value={f.to} onChange={set("to")} className={`${inputCls} w-full`} data-testid="activity-to"/>
        </div>
      </div>
      <div className="divide-y divide-border" data-testid="activity-list">
        {data.entries.map(e => {
          const text = sentence(e, t);
          const shown = /^[A-Za-z]/.test(text) ? text.replace(/^\w/, c => c.toLowerCase()) : text;
          return (
            <div key={e.log_id} className="p-4 flex items-start gap-4" data-testid={`activity-${e.log_id}`}>
              <div className="font-mono text-xs text-foreground/70 w-36 shrink-0 pt-0.5">
                {new Date(e.created_at).toLocaleString(locale, { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" })}
              </div>
              <div className="flex-1 min-w-0">
                <div className="text-sm"><span className="font-medium">{e.actor_name}</span> <span className="text-foreground/80">{shown}</span></div>
                {e.details && <div className="text-xs text-foreground/65 mt-1 break-words">{humanDetails(e.details, t)}</div>}
              </div>
            </div>
          );
        })}
        {data.entries.length === 0 && <div className="p-8 text-sm text-muted-foreground text-center">{t("activity.empty")}</div>}
      </div>
      <div className="p-3 border-t border-border flex items-center justify-between text-sm">
        <button onClick={() => setPage(p => Math.max(1, p - 1))} disabled={page <= 1} className="inline-flex items-center gap-1 px-3 py-1.5 border border-border disabled:opacity-40" data-testid="activity-prev"><CaretLeft size={14}/> {t("audit.newer")}</button>
        <span className="font-mono text-xs" data-testid="activity-page">{t("audit.page", { page, pages })}</span>
        <button onClick={() => setPage(p => Math.min(pages, p + 1))} disabled={page >= pages} className="inline-flex items-center gap-1 px-3 py-1.5 border border-border disabled:opacity-40" data-testid="activity-next">{t("audit.older")} <CaretRight size={14}/></button>
      </div>
    </div>
  );
}
