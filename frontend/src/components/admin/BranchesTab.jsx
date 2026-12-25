import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import BranchEditModal from "@/components/admin/BranchEditModal";
import VisibilityGroupsCard from "@/components/admin/VisibilityGroupsCard";
import { Plus, Trash, MapPinArea, Users, PencilSimple } from "@phosphor-icons/react";
import { useI18n } from "@/lib/i18n";

export default function BranchesTab() {
  const { t } = useI18n();
  const [branches, setBranches] = useState([]);
  const [employees, setEmployees] = useState([]);
  const [name, setName] = useState("");
  const [editing, setEditing] = useState(null);

  const load = async () => {
    try {
      const [o, e] = await Promise.all([api.get("/admin/org"), api.get("/admin/employees")]);
      setBranches(o.data.sites || []);
      setEmployees(e.data.employees || []);
    } catch { toast.error(t("branches.loadFail")); }
  };
  useEffect(() => { load(); }, []);

  const add = async () => {
    if (!name.trim()) return;
    try {
      const r = await api.post("/admin/org/sites", { name: name.trim() });
      setName(""); await load();
      toast.success(t("branches.added", { name: r.data.site.name }));
      setEditing(r.data.site);
    } catch (e) { toast.error(e?.response?.data?.detail || t("branches.addFail")); }
  };

  const remove = async (b) => {
    if (!window.confirm(t("branches.deleteConfirm", { name: b.name }))) return;
    try { await api.delete(`/admin/org/sites/${b.unit_id}`); toast.success(t("branches.removed")); load(); }
    catch { toast.error(t("branches.removeFail")); }
  };

  const fenced = branches.filter(b => b.lat != null && b.radius_m);
  const fieldStaff = employees.filter(e => e.field_staff).length;

  return (
    <div className="space-y-6" data-testid="branches-tab">
      <div className={`border p-4 text-sm ${fenced.length ? "border-[#0047FF]/40 bg-primary/5" : "border-yellow-500/40 bg-yellow-500/5"}`} data-testid="geofence-status">
        {fenced.length
          ? t("branches.geoOn", { count: fieldStaff })
          : t("branches.geoOff")}
      </div>
      {branches.filter(b => !(b.lat != null && b.radius_m) && employees.some(e => e.site === b.name)).map(b => (
        <div key={b.unit_id} className="border border-danger/50 bg-danger/5 p-3 text-sm" data-testid={`unpinned-warning-${b.unit_id}`}>
          {t("branches.unpinned", { name: b.name, count: employees.filter(e => e.site === b.name).length })}
          {" "}
          {fenced.length ? t("branches.unpinnedOther") : t("branches.unpinnedPin")}
        </div>
      ))}

      <div className="border border-border bg-card">
        <div className="p-4 border-b border-border flex items-center justify-between gap-3 flex-wrap">
          <div className="flex items-center gap-2">
            <MapPinArea size={16} weight="bold" className="text-primary"/>
            <span className="label-overline">{t("admin.nav.branches")}</span>
            <span className="font-mono text-xs text-muted-foreground">{branches.length}</span>
          </div>
          <div className="flex items-center gap-2">
            <input value={name} onChange={e => setName(e.target.value)} onKeyDown={e => e.key === "Enter" && add()}
              placeholder={t("branches.newName")} data-testid="branch-new-input"
              className="bg-background border border-border px-3 py-1.5 text-sm w-56"/>
            <button onClick={add} data-testid="branch-add-btn"
              className="bg-foreground text-background px-3 py-1.5 text-sm inline-flex items-center gap-1.5 hover:bg-primary transition-colors">
              <Plus size={14} weight="bold"/> {t("branches.add")}
            </button>
          </div>
        </div>
        <div className="divide-y divide-border">
          {branches.map(b => (
            <BranchRow key={b.unit_id} branch={b} members={employees.filter(e => e.site === b.name)}
              onEdit={() => setEditing(b)} onRemove={() => remove(b)}/>
          ))}
          {branches.length === 0 && <div className="p-8 text-sm text-muted-foreground text-center">{t("branches.empty")}</div>}
        </div>
      </div>

      <VisibilityGroupsCard branches={branches}/>

      {editing && (
        <BranchEditModal branch={editing} others={fenced.filter(b => b.unit_id !== editing.unit_id)}
          onClose={() => setEditing(null)} onSaved={() => { setEditing(null); load(); }}/>
      )}
    </div>
  );
}

function BranchRow({ branch, members, onEdit, onRemove }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const fenced = branch.lat != null && branch.radius_m;
  return (
    <div className="p-4" data-testid={`branch-row-${branch.unit_id}`}>
      <div className="flex items-start justify-between gap-3 flex-wrap">
        <div className="min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-sm font-medium">{branch.name}</span>
            {fenced
              ? <span className="text-[9px] font-mono uppercase tracking-wider bg-primary text-white px-1.5 py-0.5" data-testid={`branch-radius-${branch.unit_id}`}>{t("branches.radius", { metres: branch.radius_m })}</span>
              : <span className="text-[9px] font-mono uppercase tracking-wider bg-yellow-400 text-black px-1.5 py-0.5">{t("branches.notPinned")}</span>}
          </div>
          {branch.address && <div className="text-xs text-muted-foreground mt-0.5 truncate max-w-xl">{branch.address}</div>}
          {fenced && <div className="text-[10px] font-mono text-muted-foreground mt-0.5">{branch.lat.toFixed(5)}, {branch.lng.toFixed(5)}</div>}
        </div>
        <div className="flex items-center gap-3">
          <button onClick={() => setOpen(v => !v)} className="text-[10px] label-overline hover:text-primary inline-flex items-center gap-1" data-testid={`branch-members-${branch.unit_id}`}>
            <Users size={11} weight="bold"/> {t("branches.employees", { count: members.length })}
          </button>
          <button onClick={onEdit} className="text-[10px] label-overline hover:text-primary inline-flex items-center gap-1" data-testid={`branch-edit-${branch.unit_id}`}>
            <PencilSimple size={11} weight="bold"/> {fenced ? t("branches.editGeo") : t("branches.pin")}
          </button>
          <button onClick={onRemove} className="text-muted-foreground hover:text-danger" data-testid={`branch-delete-${branch.unit_id}`}>
            <Trash size={14} weight="bold"/>
          </button>
        </div>
      </div>
      {open && (
        <div className="mt-3 flex flex-wrap gap-1.5" data-testid={`branch-member-list-${branch.unit_id}`}>
          {members.map(m => (
            <span key={m.user_id} className="text-xs border border-border px-2 py-1">
              {m.name}{m.field_staff ? ` · ${t("branches.field")}` : ""}
            </span>
          ))}
          {members.length === 0 && <span className="text-xs text-muted-foreground">{t("branches.noMembers")}</span>}
        </div>
      )}
    </div>
  );
}
