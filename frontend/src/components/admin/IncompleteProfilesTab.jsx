import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { useI18n } from "@/lib/i18n";
import { missingKey } from "@/lib/adminTools.mjs";
import { IdentificationCard } from "@phosphor-icons/react";

const PILL = {
  true: "bg-ok/15 text-[#00A152]",
  false: "bg-danger/15 text-danger",
};

export default function IncompleteProfilesTab({ onEdit }) {
  const { t } = useI18n();
  const [branch, setBranch] = useState("All");
  const [data, setData] = useState(null);

  const load = (next = branch) => {
    const params = next && next !== "All" ? { branch: next } : {};
    api.get("/admin/incomplete-profiles", { params })
      .then(r => setData(r.data))
      .catch(() => toast.error(t("incomplete.loadFail")));
  };
  useEffect(() => { load(branch); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [branch]);

  const rows = data?.rows || [];
  const branches = data?.branches || [];

  return (
    <div className="border border-border bg-card" data-testid="incomplete-tab">
      <div className="p-4 border-b border-border flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-2">
          <IdentificationCard size={16} weight="bold" className="text-primary"/>
          <span className="label-overline">{t("incomplete.title")}</span>
          <span className="font-mono text-xs">{data?.count ?? 0}</span>
        </div>
        <select value={branch} onChange={e => setBranch(e.target.value)} data-testid="incomplete-branch"
          className="bg-background border border-border px-2 py-1.5 text-sm">
          <option value="All">{t("prep.allBranches")}</option>
          {branches.map(name => <option key={name} value={name}>{name}</option>)}
        </select>
      </div>
      <div className="divide-y divide-border" data-testid="incomplete-list">
        {rows.map(row => (
          <div key={row.user_id} className="p-4 flex items-start justify-between gap-3 flex-wrap" data-testid={`incomplete-${row.user_id}`}>
            <div>
              <div className="text-sm font-medium">{row.name}</div>
              <div className="text-xs text-muted-foreground">{row.site || t("admin.unassigned")}</div>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {["face", "bank", "documents", "assignment"].map(key => (
                  <span key={key} className={`text-[10px] px-1.5 py-0.5 ${PILL[row[key]]}`} data-testid={`incomplete-${row.user_id}-${key}`}>
                    {t(missingKey(key))}: {row[key] ? t("incomplete.ok") : t("incomplete.missing")}
                  </span>
                ))}
              </div>
            </div>
            <button type="button" onClick={() => onEdit?.(row.user_id)} data-testid={`incomplete-edit-${row.user_id}`}
              className="border border-border px-3 py-1.5 text-xs hover:border-foreground">
              {t("incomplete.edit")}
            </button>
          </div>
        ))}
        {rows.length === 0 && (
          <div className="p-8 text-sm text-muted-foreground text-center" data-testid="incomplete-empty">{t("incomplete.empty")}</div>
        )}
      </div>
    </div>
  );
}
