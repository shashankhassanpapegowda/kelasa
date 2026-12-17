import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtTime } from "@/lib/format";
import { SunHorizon } from "@phosphor-icons/react";

export default function MorningDigest() {
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const [data, setData] = useState(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    api.get("/admin/morning-digest")
      .then(r => setData(r.data))
      .catch(() => setError(true));
  }, []);

  if (error) return null;
  if (!data) {
    return (
      <div className="mb-6 border border-border bg-card p-4 text-sm text-muted-foreground" data-testid="morning-digest">
        Loading today’s digest…
      </div>
    );
  }

  const pending = data.pending || {};
  const dateLabel = data.date ? new Date(`${data.date}T00:00:00`).toLocaleDateString([], { weekday: "long", day: "numeric", month: "short" }) : "Today";

  return (
    <div className="mb-6 border border-border bg-card" data-testid="morning-digest">
      <div className="p-4 border-b border-border flex items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <SunHorizon size={16} weight="bold" className="text-primary"/>
          <span className="label-overline">Morning digest</span>
        </div>
        <span className="text-[10px] font-mono text-muted-foreground">{dateLabel}</span>
      </div>
      <div className="stack-wrap overflow-x-auto">
        <table className="stack-table w-full text-sm" data-testid="morning-digest-branches">
          <thead className="text-[10px] label-overline">
            <tr className="border-b border-border">
              <th className="text-left p-3">Branch</th>
              <th className="text-right p-3">Checked in</th>
              <th className="text-right p-3">On leave</th>
              <th className="text-right p-3">Not in yet</th>
            </tr>
          </thead>
          <tbody>
            {(data.branches || []).map(row => (
              <tr key={row.branch} className="border-b border-border" data-testid={`digest-branch-${row.branch}`}>
                <td className="p-3 font-medium" data-label="Branch">{row.branch}</td>
                <td className="p-3 text-right font-mono" data-label="Checked in">{row.checked_in}</td>
                <td className="p-3 text-right font-mono" data-label="On leave">{row.on_leave}</td>
                <td className="p-3 text-right font-mono" data-label="Not in yet">{row.not_checked_in}</td>
              </tr>
            ))}
            {(data.branches || []).length === 0 && (
              <tr><td colSpan={4} className="p-4 text-sm text-muted-foreground">No staff in this view.</td></tr>
            )}
          </tbody>
        </table>
      </div>
      <div className="grid md:grid-cols-2">
        <div className="p-4 border-t md:border-r border-border" data-testid="morning-digest-late">
          <div className="label-overline mb-2">Late arrivals</div>
          {(data.late || []).length === 0 && <div className="text-sm text-muted-foreground">No one is late.</div>}
          <ul className="space-y-1.5">
            {(data.late || []).map(row => (
              <li key={row.user_id} className="text-sm flex items-baseline justify-between gap-3" data-testid={`digest-late-${row.user_id}`}>
                <span>{row.name} <span className="text-muted-foreground text-xs">{row.site}</span></span>
                <span className="font-mono text-xs text-danger">{row.late_by_minutes}m · {fmtTime(row.check_in)}</span>
              </li>
            ))}
          </ul>
        </div>
        <div className="p-4 border-t border-border" data-testid="morning-digest-pending">
          <div className="label-overline mb-2">Pending approvals</div>
          <div className="flex flex-wrap gap-2 text-sm">
            <span className="border border-border px-2 py-1" data-testid="digest-pending-leave">Leave {pending.leave || 0}</span>
            <span className="border border-border px-2 py-1" data-testid="digest-pending-corrections">Corrections {pending.corrections || 0}</span>
            {isAdmin && <span className="border border-border px-2 py-1" data-testid="digest-pending-bank">Bank {pending.bank || 0}</span>}
          </div>
        </div>
      </div>
    </div>
  );
}
