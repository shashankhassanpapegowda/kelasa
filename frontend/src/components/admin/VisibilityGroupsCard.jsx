import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { Eye, Plus, Trash } from "@phosphor-icons/react";

export default function VisibilityGroupsCard({ branches }) {
  const [groups, setGroups] = useState([]);
  const [name, setName] = useState("");
  const [picked, setPicked] = useState([]);
  const [busy, setBusy] = useState(false);
  const names = (branches || []).map(b => b.name).filter(Boolean);
  const branchKey = names.join("|");

  const load = () => api.get("/admin/directory/groups")
    .then(r => setGroups(r.data.groups || []))
    .catch(() => toast.error("Could not load visibility groups"));

  useEffect(() => {
    let cancelled = false;
    api.get("/admin/directory/groups")
      .then(r => { if (!cancelled) setGroups(r.data.groups || []); })
      .catch(() => { if (!cancelled) toast.error("Could not load visibility groups"); });
    return () => { cancelled = true; };
  }, [branchKey]);

  const togglePicked = (branch) => {
    setPicked(list => list.includes(branch) ? list.filter(b => b !== branch) : [...list, branch]);
  };

  const create = async () => {
    if (!name.trim()) return toast.error("Name the group");
    if (picked.length < 2) return toast.error("Pick at least two branches");
    setBusy(true);
    try {
      await api.post("/admin/directory/groups", { name: name.trim(), branches: picked });
      setName("");
      setPicked([]);
      toast.success("Those branches can now see each other");
      await load();
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Could not create the group");
    } finally { setBusy(false); }
  };

  return (
    <div className="border border-border bg-card" data-testid="visibility-groups-card">
      <div className="p-4 border-b border-border">
        <div className="flex items-center gap-2">
          <Eye size={16} weight="bold" className="text-primary"/>
          <span className="label-overline">Who can see whom</span>
        </div>
        <p className="text-xs text-muted-foreground mt-2 max-w-2xl">
          With no groups, staff only see their own branch. Branches in a group can see each other’s people.
          A branch left out stays private. Groups can overlap, and the link works both ways.
        </p>
      </div>

      <div className="p-4 border-b border-border space-y-3">
        <div className="flex items-center gap-2 flex-wrap">
          <input value={name} onChange={e => setName(e.target.value)} placeholder="Group name, e.g. Hubli schools"
            data-testid="visibility-group-name" className="bg-background border border-border px-3 py-1.5 text-sm w-64"/>
          <button onClick={create} disabled={busy} data-testid="visibility-group-create"
            className="bg-foreground text-background px-3 py-1.5 text-sm inline-flex items-center gap-1.5 hover:bg-primary transition-colors disabled:opacity-50">
            <Plus size={14} weight="bold"/> Create group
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
          {!branchKey && <span className="text-xs text-muted-foreground">Add a branch above before linking any.</span>}
        </div>
      </div>

      <div className="divide-y divide-border">
        {groups.map(group => (
          <GroupRow key={group.group_id} group={group} branchNames={names} onChanged={load}/>
        ))}
        {groups.length === 0 && (
          <div className="p-6 text-sm text-muted-foreground text-center" data-testid="visibility-groups-empty">
            No groups yet. Staff only see their own branch.
          </div>
        )}
      </div>
    </div>
  );
}

function GroupRow({ group, branchNames, onChanged }) {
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
      toast.error(e?.response?.data?.detail || "Could not update the group");
    }
  };

  const removeBranch = (branch) => save({ branches: branches.filter(b => b !== branch) }, `${branch} removed`);
  const addBranch = () => {
    if (!adding) return;
    const next = adding;
    setAdding("");
    save({ branches: [...branches, next] }, `${next} added`);
  };
  const rename = () => {
    const next = name.trim();
    if (!next || next === group.name) return;
    save({ name: next }, "Group renamed");
  };
  const remove = async () => {
    if (!window.confirm(`Delete the “${group.name}” group? Those branches will only see their own people, unless another group still links them.`)) return;
    try {
      await api.delete(`/admin/directory/groups/${group.group_id}`);
      toast.success("Group deleted");
      onChanged();
    } catch { toast.error("Could not delete the group"); }
  };

  return (
    <div className="p-4 space-y-3" data-testid={`visibility-group-${group.group_id}`}>
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-2">
          <input value={name} onChange={e => setName(e.target.value)} onBlur={rename}
            data-testid={`visibility-rename-${group.group_id}`}
            className="bg-background border border-border px-2 py-1 text-sm font-medium w-56"/>
        </div>
        <button onClick={remove} className="text-muted-foreground hover:text-[#FF3B30]" data-testid={`visibility-delete-${group.group_id}`}>
          <Trash size={14} weight="bold"/>
        </button>
      </div>
      <div className="flex flex-wrap gap-1.5 items-center">
        {branches.map(branch => (
          <span key={branch} className="text-xs border border-border px-2 py-1 inline-flex items-center gap-1">
            {branch}
            <button onClick={() => removeBranch(branch)} className="text-muted-foreground hover:text-[#FF3B30]"
              aria-label={`Remove ${branch}`} data-testid={`visibility-remove-${group.group_id}-${branch}`}>×</button>
          </span>
        ))}
        {branches.length === 0 && <span className="text-xs text-muted-foreground">No branches left in this group.</span>}
        {spare.length > 0 && (
          <span className="inline-flex items-center gap-1">
            <select value={adding} onChange={e => setAdding(e.target.value)} data-testid={`visibility-add-select-${group.group_id}`}
              className="bg-background border border-border px-2 py-1 text-xs">
              <option value="">Add a branch</option>
              {spare.map(branch => <option key={branch} value={branch}>{branch}</option>)}
            </select>
            <button onClick={addBranch} disabled={!adding} data-testid={`visibility-add-${group.group_id}`}
              className="text-[10px] label-overline border border-border px-2 py-1 hover:border-primary disabled:opacity-40">Add</button>
          </span>
        )}
      </div>
    </div>
  );
}
