import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { Eye, Plus, Trash } from "@phosphor-icons/react";
import { useI18n } from "@/lib/i18n";

export default function VisibilityGroupsCard({ branches }) {
  const { t } = useI18n();
  const [groups, setGroups] = useState([]);
  const [name, setName] = useState("");
  const [picked, setPicked] = useState([]);
  const [busy, setBusy] = useState(false);
  const names = (branches || []).map(b => b.name).filter(Boolean);
  const branchKey = names.join("|");

  const load = () => api.get("/admin/directory/groups")
    .then(r => setGroups(r.data.groups || []))
    .catch(() => toast.error(t("vis.loadFail")));

  useEffect(() => {
    let cancelled = false;
    api.get("/admin/directory/groups")
      .then(r => { if (!cancelled) setGroups(r.data.groups || []); })
      .catch(() => { if (!cancelled) toast.error(t("vis.loadFail")); });
    return () => { cancelled = true; };
  }, [branchKey]);

  const togglePicked = (branch) => {
    setPicked(list => list.includes(branch) ? list.filter(b => b !== branch) : [...list, branch]);
  };

  const create = async () => {
    if (!name.trim()) return toast.error(t("vis.needName"));
    if (picked.length < 2) return toast.error(t("vis.needTwo"));
    setBusy(true);
    try {
      await api.post("/admin/directory/groups", { name: name.trim(), branches: picked });
      setName("");
      setPicked([]);
      toast.success(t("vis.created"));
      await load();
    } catch (e) {
      toast.error(e?.response?.data?.detail || t("vis.createFail"));
    } finally { setBusy(false); }
  };

  return (
    <div className="border border-border bg-card" data-testid="visibility-groups-card">
      <div className="p-4 border-b border-border">
        <div className="flex items-center gap-2">
          <Eye size={16} weight="bold" className="text-primary"/>
          <span className="label-overline">{t("vis.title")}</span>
        </div>
        <p className="text-xs text-muted-foreground mt-2 max-w-2xl">
          {t("vis.help")}
        </p>
      </div>

      <div className="p-4 border-b border-border space-y-3">
        <div className="flex items-center gap-2 flex-wrap">
          <input value={name} onChange={e => setName(e.target.value)} placeholder={t("vis.namePh")}
            data-testid="visibility-group-name" className="bg-background border border-border px-3 py-1.5 text-sm w-64"/>
          <button onClick={create} disabled={busy} data-testid="visibility-group-create"
            className="bg-foreground text-background px-3 py-1.5 text-sm inline-flex items-center gap-1.5 hover:bg-primary transition-colors disabled:opacity-50">
            <Plus size={14} weight="bold"/> {t("vis.create")}
          </button>
        </div>
        <div className="flex flex-wrap gap-2" data-testid="visibility-group-branch-picks">
          {names.map(branch => (
            <label key={branch} className="text-xs border border-border px-2 py-1 inline-flex items-center gap-1.5 cursor-pointer">
              <input type="checkbox" checked={picked.includes(branch)} onChange={() => togglePicked(branch)}
                data-testid={`visibility-pick-${branch}`} className="accent-[#0047FF]"/>
              {branch}
            </label>
          ))}
          {!branchKey && <span className="text-xs text-muted-foreground">{t("vis.needBranch")}</span>}
        </div>
      </div>

      <div className="divide-y divide-border">
        {groups.map(group => (
          <GroupRow key={group.group_id} group={group} branchNames={names} onChanged={load}/>
        ))}
        {groups.length === 0 && (
          <div className="p-6 text-sm text-muted-foreground text-center" data-testid="visibility-groups-empty">
            {t("vis.empty")}
          </div>
        )}
      </div>
    </div>
  );
}

function GroupRow({ group, branchNames, onChanged }) {
  const { t } = useI18n();
  const [name, setName] = useState(group.name || "");
  const [adding, setAdding] = useState("");
  const branches = group.branches || [];
  const spare = branchNames.filter(b => !branches.includes(b));

  const save = async (body, ok) => {
    try {
      await api.patch(`/admin/directory/groups/${group.group_id}`, body);
      if (ok) toast.success(ok);
      onChanged();
    } catch (e) {
      toast.error(e?.response?.data?.detail || t("vis.updateFail"));
    }
  };

  const removeBranch = (branch) => save({ branches: branches.filter(b => b !== branch) }, t("vis.branchRemoved", { name: branch }));
  const addBranch = () => {
    if (!adding) return;
    const next = adding;
    setAdding("");
    save({ branches: [...branches, next] }, t("vis.branchAdded", { name: next }));
  };
  const rename = () => {
    const next = name.trim();
    if (!next || next === group.name) return;
    save({ name: next }, t("vis.renamed"));
  };
  const remove = async () => {
    if (!window.confirm(t("vis.deleteConfirm", { name: group.name }))) return;
    try {
      await api.delete(`/admin/directory/groups/${group.group_id}`);
      toast.success(t("vis.deleted"));
      onChanged();
    } catch { toast.error(t("vis.deleteFail")); }
  };

  return (
    <div className="p-4 space-y-3" data-testid={`visibility-group-${group.group_id}`}>
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-2">
          <input value={name} onChange={e => setName(e.target.value)} onBlur={rename}
            data-testid={`visibility-rename-${group.group_id}`}
            className="bg-background border border-border px-2 py-1 text-sm font-medium w-56"/>
        </div>
        <button onClick={remove} className="text-muted-foreground hover:text-danger" data-testid={`visibility-delete-${group.group_id}`}>
          <Trash size={14} weight="bold"/>
        </button>
      </div>
      <div className="flex flex-wrap gap-1.5 items-center">
        {branches.map(branch => (
          <span key={branch} className="text-xs border border-border px-2 py-1 inline-flex items-center gap-1">
            {branch}
            <button onClick={() => removeBranch(branch)} className="text-muted-foreground hover:text-danger"
              aria-label={t("vis.removeAria", { name: branch })} data-testid={`visibility-remove-${group.group_id}-${branch}`}>×</button>
          </span>
        ))}
        {branches.length === 0 && <span className="text-xs text-muted-foreground">{t("vis.noBranches")}</span>}
        {spare.length > 0 && (
          <span className="inline-flex items-center gap-1">
            <select value={adding} onChange={e => setAdding(e.target.value)} data-testid={`visibility-add-select-${group.group_id}`}
              className="bg-background border border-border px-2 py-1 text-xs">
              <option value="">{t("vis.addBranch")}</option>
              {spare.map(branch => <option key={branch} value={branch}>{branch}</option>)}
            </select>
            <button onClick={addBranch} disabled={!adding} data-testid={`visibility-add-${group.group_id}`}
              className="text-[10px] label-overline border border-border px-2 py-1 hover:border-primary disabled:opacity-40">{t("vis.add")}</button>
          </span>
        )}
      </div>
    </div>
  );
}
