import { useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { WarningCircle } from "@phosphor-icons/react";
import { useI18n } from "@/lib/i18n";
import { filterLatePeople, lateLabel } from "@/lib/lateToday.mjs";

const fmtClock = (iso, locale) => iso
  ? new Date(iso).toLocaleTimeString(locale || "en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit" })
  : "—";

export default function LateToday({ heading, showBranchFilter = false }) {
  const { t, locale } = useI18n();
  const title = heading || t("late.title");
  const [data, setData] = useState(null);
  const [branch, setBranch] = useState("");

  useEffect(() => {
    api.get("/late-today").then(r => setData(r.data)).catch(() => setData({ people: [], branches: [] }));
  }, []);

  const people = useMemo(() => data?.people || [], [data]);
  const branches = useMemo(
    () => [...new Set(people.map(row => row.branch).filter(Boolean))].sort((a, b) => a.localeCompare(b)),
    [people],
  );
  const visible = filterLatePeople(people, branch);
  const grouped = useMemo(() => {
    const map = new Map();
    for (const row of visible) {
      const key = row.branch || "";
      if (!map.has(key)) map.set(key, []);
      map.get(key).push(row);
    }
    return [...map.entries()];
  }, [visible]);

  return (
    <section className="border border-border bg-card overflow-hidden" data-testid="late-today">
      <div className="p-4 border-b border-border flex items-center justify-between gap-2 flex-wrap">
        <div className="flex items-center gap-2 min-w-0">
          <WarningCircle size={16} weight="bold" className="text-danger shrink-0"/>
          <span className="label-overline break-words">{title}</span>
        </div>
        <span className="font-mono text-xs text-muted-foreground shrink-0" data-testid="late-today-count">{data ? visible.length : "—"}</span>
      </div>
      {showBranchFilter && branches.length > 1 && (
        <div className="px-4 pt-3">
          <label className="block text-[11px] text-muted-foreground">
            <span className="sr-only">{t("late.allBranches")}</span>
            <select value={branch} onChange={e => setBranch(e.target.value)}
              className="w-full min-w-0 bg-background border border-border px-3 py-2 text-sm" data-testid="late-today-branch">
              <option value="">{t("late.allBranches")}</option>
              {branches.map(name => <option key={name} value={name}>{name}</option>)}
            </select>
          </label>
        </div>
      )}
      {!data ? <div className="p-4 text-sm text-muted-foreground">{t("late.loading")}</div>
        : visible.length === 0 ? <div className="p-4 text-sm text-muted-foreground" data-testid="late-today-empty">{t("late.empty")}</div>
        : (
          <div className="divide-y divide-border">
            {grouped.map(([name, rows]) => (
              <div key={name || "branch"} className="p-4" data-testid={`late-branch-${name}`}>
                {(grouped.length > 1 || showBranchFilter) && (
                  <div className="text-[11px] uppercase tracking-wide text-muted-foreground mb-2 break-words">{name}</div>
                )}
                <ul className="space-y-3">
                  {rows.map(person => (
                    <li key={`${person.branch}-${person.name}-${person.check_in}`}
                      className="flex flex-col gap-1 sm:flex-row sm:items-baseline sm:justify-between min-w-0"
                      data-testid="late-person">
                      <div className="min-w-0">
                        <div className="font-medium break-words">{person.name}</div>
                        <div className="text-xs text-muted-foreground break-words">
                          {person.branch}
                          {person.check_in ? ` · ${t("late.checkIn")} ${fmtClock(person.check_in, locale)}` : ""}
                          {person.scheduled_start ? ` · ${t("late.start")} ${person.scheduled_start}` : ""}
                        </div>
                      </div>
                      <div className="font-mono text-sm text-danger shrink-0" data-testid="late-person-mins">
                        {lateLabel(person.late_minutes, t)}
                      </div>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        )}
    </section>
  );
}
