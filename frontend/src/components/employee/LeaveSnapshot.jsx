import { Link } from "react-router-dom";
import { useI18n } from "@/lib/i18n";
import { nextHolidayLabel } from "@/lib/employeeHub.mjs";

export default function LeaveSnapshot({ leave }) {
  const { t, locale } = useI18n();
  if (!leave) return null;
  const balances = leave.balances || [];
  return (
    <section className="mt-6 border border-border bg-card" data-testid="leave-snapshot">
      <div className="p-4 border-b border-border flex items-center justify-between gap-2">
        <span className="label-overline">{t("hub.leaveTitle")}</span>
        <Link to="/leave" className="text-xs underline" data-testid="leave-snapshot-open">{t("dash.seeAll")}</Link>
      </div>
      <div className="p-4 grid sm:grid-cols-2 gap-4">
        <div>
          <div className="label-overline mb-2">{t("hub.balances")}</div>
          {balances.length === 0 && <div className="text-sm text-muted-foreground">{t("leave.none")}</div>}
          <div className="space-y-2">
            {balances.map((b) => (
              <div key={b.type_id} className="flex items-baseline justify-between gap-2 text-sm" data-testid={`hub-balance-${b.code}`}>
                <span>{b.name === "Leave" ? t("leave.typeFallback") : b.name}</span>
                <span className="font-mono font-semibold">{b.available ?? "—"}</span>
              </div>
            ))}
          </div>
        </div>
        <div>
          <div className="label-overline mb-2">{t("hub.nextHoliday")}</div>
          {leave.next_holiday ? (
            <div className="text-sm" data-testid="hub-next-holiday">{nextHolidayLabel(leave.next_holiday, locale)}</div>
          ) : (
            <div className="text-sm text-muted-foreground" data-testid="hub-no-holiday">{t("leave.noHolidays")}</div>
          )}
        </div>
      </div>
    </section>
  );
}
