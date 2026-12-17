import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import DocumentVault from "@/components/DocumentVault";
import { FileText, Trash } from "@phosphor-icons/react";

const ROLES = [
  ["employee", "Employees"],
  ["sub_admin", "Sub-admins"],
  ["admin", "Admins"],
];

export default function DocumentsTab({ isAdmin }) {
  const [branch, setBranch] = useState("all");
  const [data, setData] = useState(null);
  const [open, setOpen] = useState(null);
  const [name, setName] = useState("");
  const [roles, setRoles] = useState([]);
  const [branches, setBranches] = useState([]);
  const [busy, setBusy] = useState(false);

  const load = (next = branch) => {
    const params = next !== "all" ? { branch: next } : {};
    api.get("/admin/documents/missing", { params })
      .then(r => setData(r.data))
      .catch(() => toast.error("Could not load documents"));
  };

  useEffect(() => { load("all"); }, []);

  const requirements = data?.requirements || [];
  const summary = data?.summary;
  const rows = data?.employees || [];
  const labelFor = (key) => requirements.find(item => item.key === key)?.name || key;

  const toggle = (list, setList, value) => {
    setList(list.includes(value) ? list.filter(item => item !== value) : [...list, value]);
  };

  const create = async () => {
    const trimmed = name.trim();
    if (trimmed.length < 2) return toast.error("Give the document a name");
    setBusy(true);
    try {
      await api.post("/admin/document-requirements", { name: trimmed, roles, branches });
      setName("");
      setRoles([]);
      setBranches([]);
      toast.success("Document added to the list");
      load(branch);
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Could not add that document");
    } finally {
      setBusy(false);
    }
  };

  const rename = async (item, next) => {
    const trimmed = next.trim();
    if (!trimmed || trimmed === item.name) return;
    try {
      await api.patch(`/admin/document-requirements/${item.requirement_id}`, { name: trimmed });
      load(branch);
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Could not rename");
    }
  };

  const remove = async (item) => {
    try {
      await api.delete(`/admin/document-requirements/${item.requirement_id}`);
      toast.success("Removed from the required list");
      load(branch);
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Could not remove");
    }
  };

  return (
    <div data-testid="documents-tab" className="space-y-6">
      {isAdmin && (
        <div className="border border-border bg-card" data-testid="document-requirements">
          <div className="p-4 border-b border-border flex items-center gap-2">
            <FileText size={16} weight="bold" className="text-primary"/>
            <span className="label-overline">Required documents</span>
          </div>
          <div className="divide-y divide-border">
            {requirements.map(item => (
              <div key={item.requirement_id} className="p-4 flex items-start justify-between gap-3 flex-wrap" data-testid={`requirement-${item.key}`}>
                <div className="min-w-0 flex-1">
                  <input defaultValue={item.name} key={`${item.requirement_id}-${item.name}`}
                    onBlur={e => rename(item, e.target.value)} data-testid={`requirement-name-${item.key}`}
                    className="bg-background border border-border px-2 py-1.5 text-sm w-full max-w-sm"/>
                  <div className="text-[10px] text-muted-foreground mt-1">
                    {(item.roles || []).length ? item.roles.join(", ") : "All roles"}
                    {" · "}
                    {(item.branches || []).length ? item.branches.join(", ") : "All branches"}
                  </div>
                </div>
                <button type="button" onClick={() => remove(item)} data-testid={`requirement-delete-${item.key}`}
                  className="p-2 text-muted-foreground hover:text-danger" title="Remove from the list">
                  <Trash size={16} weight="bold"/>
                </button>
              </div>
            ))}
          </div>
          <div className="p-4 border-t border-border space-y-3">
            <label className="block">
              <span className="label-overline mb-1.5 block">New document</span>
              <input value={name} onChange={e => setName(e.target.value)} placeholder="e.g. Degree certificate" data-testid="requirement-new-name"
                className="w-full max-w-sm bg-background border border-border px-3 py-2 text-sm"/>
            </label>
            <div className="flex flex-wrap gap-3 text-xs" data-testid="requirement-roles">
              {ROLES.map(([id, text]) => (
                <label key={id} className="inline-flex items-center gap-1.5">
                  <input type="checkbox" checked={roles.includes(id)} onChange={() => toggle(roles, setRoles, id)} data-testid={`requirement-role-${id}`}/>
                  {text}
                </label>
              ))}
            </div>
            <div className="flex flex-wrap gap-3 text-xs" data-testid="requirement-branches">
              {(data?.branches || []).filter(item => item !== "Unassigned").map(item => (
                <label key={item} className="inline-flex items-center gap-1.5">
                  <input type="checkbox" checked={branches.includes(item)} onChange={() => toggle(branches, setBranches, item)}/>
                  {item}
                </label>
              ))}
              <span className="text-muted-foreground self-center">Leave roles and branches empty to require it for everyone.</span>
            </div>
            <button type="button" onClick={create} disabled={busy} data-testid="requirement-add"
              className="bg-foreground text-background px-4 py-2 text-sm disabled:opacity-50">
              Add to list
            </button>
          </div>
        </div>
      )}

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
            {(data?.branches || []).map(item => <option key={item} value={item}>{item}</option>)}
          </select>
        </div>
        {summary && (
          <div className="px-4 py-3 border-b border-border flex flex-wrap gap-2 text-[11px]" data-testid="documents-summary">
            {requirements.map(item => (
              <span key={item.key} className="border border-border px-2 py-1">{item.name} {summary.by_type?.[item.key] ?? 0}</span>
            ))}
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
                      <span key={key} className="text-[10px] uppercase bg-danger/10 text-danger px-1.5 py-0.5" data-testid={`missing-${emp.user_id}-${key}`}>
                        {labelFor(key)}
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
            <div className="p-8 text-sm text-muted-foreground text-center">Everyone in this view has the documents listed for them.</div>
          )}
          {!data && <div className="p-4"><div className="skeleton h-4 w-2/3 mb-2"/><div className="skeleton h-4 w-1/2"/><span className="sr-only">Loading</span></div>}
        </div>
      </div>
    </div>
  );
}
