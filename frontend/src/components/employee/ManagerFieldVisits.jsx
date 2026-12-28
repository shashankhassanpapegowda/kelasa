import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import AuthPhoto from "@/components/AuthPhoto";

const todayStr = () => new Date().toLocaleDateString("en-CA");

export default function ManagerFieldVisits() {
  const { t, locale } = useI18n();
  const { user } = useAuth();
  const help = user?.role === "admin" ? t("hub.managerVisitsHelpAdmin") : t("hub.managerVisitsHelp");
  const [date, setDate] = useState(todayStr());
  const [visits, setVisits] = useState([]);
  const [branch, setBranch] = useState("");

  const load = () => {
    api.get("/admin/field-visits", { params: { date, branch: branch || undefined } })
      .then((r) => setVisits(r.data.visits || []))
      .catch(() => setVisits([]));
  };

  useEffect(() => { load(); }, [date, branch]);

  const branches = [...new Set(visits.map((v) => v.site).filter(Boolean))].sort();

  return (
    <section className="mt-6 border border-border bg-card" data-testid="manager-field-visits">
      <div className="p-4 border-b border-border flex items-center justify-between gap-3 flex-wrap">
        <div>
          <div className="label-overline">{t("hub.managerVisits")}</div>
          <p className="text-xs text-muted-foreground mt-1">{help}</p>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <input type="date" value={date} onChange={(e) => setDate(e.target.value)} data-testid="manager-visits-date"
            className="bg-background border border-border px-2 py-1.5 text-sm font-mono"/>
          <select value={branch} onChange={(e) => setBranch(e.target.value)} data-testid="manager-visits-branch"
            className="bg-background border border-border px-2 py-1.5 text-sm">
            <option value="">{t("hub.allBranches")}</option>
            {branches.map((name) => <option key={name} value={name}>{name}</option>)}
          </select>
        </div>
      </div>
      <div className="divide-y divide-border" data-testid="manager-visits-list">
        {visits.map((v) => (
          <div key={v.visit_id} className="p-3 flex gap-3" data-testid={`manager-visit-${v.visit_id}`}>
            {v.photo_path ? (
              <AuthPhoto path={v.photo_path} title={v.name} caption={v.note || v.place_name} alt={v.note || v.place_name} className="w-12 h-12 object-cover border border-border"/>
            ) : (
              <div className="w-12 h-12 border border-dashed border-border"/>
            )}
            <div className="min-w-0 flex-1">
              <div className="text-sm font-medium truncate">{v.name}</div>
              <div className="text-xs text-muted-foreground">{v.site || "—"} · {v.note || v.place_name}</div>
              <div className="font-mono text-[11px] text-muted-foreground">
                {v.visited_at ? new Date(v.visited_at).toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" }) : ""}
                {v.lat != null ? ` · ${Number(v.lat).toFixed(4)}, ${Number(v.lng).toFixed(4)}` : ""}
              </div>
            </div>
          </div>
        ))}
        {visits.length === 0 && <div className="p-6 text-sm text-muted-foreground">{t("visit.none")}</div>}
      </div>
    </section>
  );
}
