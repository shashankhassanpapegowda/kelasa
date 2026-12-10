import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import DocumentVault from "@/components/DocumentVault";
import { FileText } from "@phosphor-icons/react";

const LABEL = { aadhaar: "Aadhaar", pan: "PAN", offer_letter: "Offer letter" };

export default function DocumentsTab({ isAdmin }) {
  const [branch, setBranch] = useState("all");
  const [data, setData] = useState(null);
  const [open, setOpen] = useState(null);

  const load = (next = branch) => {
    const params = next !== "all" ? { branch: next } : {};
    api.get("/admin/documents/missing", { params })
      .then(r => setData(r.data))
      .catch(() => toast.error("Could not load documents"));
  };

  useEffect(() => { load("all"); }, []);

  const summary = data?.summary;
  const rows = data?.employees || [];

  return (
    <div data-testid="documents-tab">
      <div className="border border-border bg-card">
        <div className="p-4 border-b border-border flex items-center justify-between gap-3 flex-wrap">
          <div className="flex items-center gap-2">
            <FileText size={16} weight="bold" className="text-primary"/>
            <span className="label-overline">Missing paperwork</span>
            {summary && (
              <span className="font-mono text-xs text-muted-foreground" data-testid="documents-missing-count">
                {summary.missing_any}/{summary.staff}
              </span>
            )}
          </div>
          <select value={branch} data-testid="documents-branch-filter"
            onChange={e => { setBranch(e.target.value); setOpen(null); load(e.target.value); }}
            className="bg-background border border-border px-2 py-1.5 text-sm">
            <option value="all">All branches</option>
            {(data?.branches || []).map(name => <option key={name} value={name}>{name}</option>)}
          </select>
        </div>
        {summary && (
          <div className="px-4 py-3 border-b border-border flex flex-wrap gap-2 text-[11px]" data-testid="documents-summary">
            <span className="border border-border px-2 py-1">Aadhaar {summary.by_type?.aadhaar ?? 0}</span>
            <span className="border border-border px-2 py-1">PAN {summary.by_type?.pan ?? 0}</span>
            <span className="border border-border px-2 py-1">Offer letter {summary.by_type?.offer_letter ?? 0}</span>
            <span className="text-muted-foreground self-center">{summary.complete} complete</span>
          </div>
        )}
        <div className="divide-y divide-border" data-testid="documents-missing-list">
          {rows.map(emp => (
            <div key={emp.user_id} data-testid={`documents-row-${emp.user_id}`}>
              <div className="p-4 flex items-center justify-between gap-3 flex-wrap">
                <div className="min-w-0">
                  <div className="text-sm font-medium">{emp.name}</div>
                  <div className="text-[10px] font-mono text-muted-foreground">{emp.site}{emp.employee_code ? ` · ${emp.employee_code}` : ""}</div>
                  <div className="mt-2 flex flex-wrap gap-1">
                    {(emp.missing || []).map(key => (
                      <span key={key} className="text-[10px] uppercase bg-[#FF3B30]/10 text-[#FF3B30] px-1.5 py-0.5" data-testid={`missing-${emp.user_id}-${key}`}>
                        {LABEL[key] || key}
                      </span>
                    ))}
                  </div>
                </div>
                <button type="button" onClick={() => setOpen(open === emp.user_id ? null : emp.user_id)}
                  data-testid={`documents-open-${emp.user_id}`}
                  className="border border-border px-3 py-1.5 text-xs hover:border-foreground">
                  {open === emp.user_id ? "Close" : "View / upload"}
                </button>
              </div>
              {open === emp.user_id && (
                <div className="px-4 pb-4">
                  <DocumentVault userId={emp.user_id} canDelete={isAdmin} onChange={() => load(branch)}/>
                </div>
              )}
            </div>
          ))}
          {data && rows.length === 0 && (
            <div className="p-8 text-sm text-muted-foreground text-center">Everyone in this view has Aadhaar, PAN and an offer letter.</div>
          )}
          {!data && <div className="p-8 text-sm text-muted-foreground text-center">Loading…</div>}
        </div>
      </div>
    </div>
  );
}
