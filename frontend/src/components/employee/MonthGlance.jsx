import { useI18n } from "@/lib/i18n";
import { formatHours } from "@/lib/employeeHub.mjs";
import { monthLabel } from "@/lib/format";

export default function MonthGlance({ glance }) {
  const { t, locale } = useI18n();
  if (!glance) return null;
  const cells = [
    [t("hub.present"), glance.days_present ?? 0, "hub-present"],
    [t("hub.lateDays"), glance.late_days ?? 0, "hub-late-days"],
    [t("hub.lateMins"), glance.total_late_minutes ?? 0, "hub-late-mins"],
    [t("hub.leaves"), glance.leaves_used ?? 0, "hub-leaves"],
    [t("hub.hours"), formatHours(glance.net_work_minutes, t), "hub-hours"],
  ];
  return (
    <section className="mt-6 border border-border bg-card" data-testid="month-glance">
      <div className="p-4 border-b border-border flex items-center justify-between gap-2">
        <span className="label-overline">{t("hub.monthTitle")}</span>
        <span className="font-mono text-xs text-muted-foreground" data-testid="month-glance-month">{monthLabel(glance.month, locale)}</span>
      </div>
      <div className="grid grid-cols-2 sm:grid-cols-5">
        {cells.map(([label, value, id]) => (
          <div key={id} className="p-4 border-b sm:border-b-0 border-r last:border-r-0 border-border" data-testid={id}>
            <div className="label-overline mb-1">{label}</div>
            <div className="font-mono text-xl font-semibold">{value}</div>
          </div>
        ))}
      </div>
    </section>
  );
}
