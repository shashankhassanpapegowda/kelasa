import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { Megaphone, Trash, PushPin, PencilSimple } from "@phosphor-icons/react";

function Receipts({ id }) {
  const { t, locale } = useI18n();
  const [data, setData] = useState(null);
  useEffect(() => {
    api.get(`/admin/announcements/${id}/receipts`).then(r => setData(r.data)).catch(() => setData({ read: [], unread: [], error: true }));
  }, [id]);
  if (!data) return <div className="mt-3 text-xs text-muted-foreground">{t("notice.receiptsLoading")}</div>;
  if (data.error) return <div className="mt-3 text-xs text-muted-foreground">{t("notice.receiptsFail")}</div>;
  const when = (iso) => {
    try { return new Date(iso).toLocaleString(locale); } catch { return iso || ""; }
  };
  return (
    <div className="mt-3 grid sm:grid-cols-2 gap-3 text-xs" data-testid={`notice-receipts-${id}`}>
      <div>
        <div className="label-overline mb-1">{t("notice.read")}</div>
        {(data.read || []).map(person => (
          <div key={person.user_id} className="py-1 border-b border-border" data-testid={`notice-read-${person.user_id}`}>
            <div>{person.name}</div>
            <div className="font-mono text-[10px] text-muted-foreground">{person.site || "—"} · {when(person.read_at)}</div>
          </div>
        ))}
        {(data.read || []).length === 0 && <div className="text-muted-foreground">{t("notice.noReaders")}</div>}
      </div>
      <div>
        <div className="label-overline mb-1">{t("notice.notRead")}</div>
        {(data.unread || []).map(person => (
          <div key={person.user_id} className="py-1 border-b border-border" data-testid={`notice-unread-${person.user_id}`}>
            <div>{person.name}</div>
            <div className="font-mono text-[10px] text-muted-foreground">{person.site || "—"}</div>
          </div>
        ))}
        {(data.unread || []).length === 0 && <div className="text-muted-foreground">{t("notice.allRead")}</div>}
      </div>
    </div>
  );
}

const emptyForm = (isAdmin) => ({ title: "", body: "", pinned: false, notify_phones: true, audience: isAdmin ? "all" : "branches", branches: [] });

export default function NoticesTab() {
  const { user } = useAuth();
  const { t, locale } = useI18n();
  const isAdmin = user?.role === "admin";
  const [items, setItems] = useState([]);
  const [sites, setSites] = useState(isAdmin ? [] : (user?.managed_sites || []));
  const [open, setOpen] = useState(null);
  const [editing, setEditing] = useState(null);
  const [f, setF] = useState(() => emptyForm(isAdmin));

  const load = async () => {
    try { setItems((await api.get("/announcements")).data.announcements || []); }
    catch { toast.error(t("notice.loadFail")); }
  };
  useEffect(() => { load(); }, []);
  useEffect(() => {
    if (!isAdmin) {
      setSites(user?.managed_sites || []);
      return;
    }
    api.get("/admin/org").then(r => setSites((r.data.sites || []).map(s => s.name))).catch(() => {});
  }, [isAdmin, user]);

  const toggleBranch = (name) => {
    setF(prev => ({
      ...prev,
      audience: "branches",
      branches: prev.branches.includes(name) ? prev.branches.filter(b => b !== name) : [...prev.branches, name],
    }));
  };

  const startEdit = (notice) => {
    setEditing(notice.announcement_id);
    setF({
      title: notice.title || "",
      body: notice.body || "",
      pinned: !!notice.pinned,
      notify_phones: false,
      audience: notice.audience === "branches" ? "branches" : "all",
      branches: notice.branches || [],
    });
  };

  const post = async () => {
    if (!f.title.trim()) return toast.error(t("notice.needTitle"));
    if (f.audience === "branches" && f.branches.length === 0) return toast.error(t("notice.needBranch"));
    try {
      if (editing) {
        await api.patch(`/admin/announcements/${editing}`, {
          title: f.title, body: f.body, pinned: f.pinned, audience: f.audience, branches: f.branches,
        });
        toast.success(t("notice.updated"));
      } else {
        await api.post("/admin/announcements", f);
        toast.success(t("notice.posted"));
      }
      setEditing(null);
      setF(emptyForm(isAdmin));
      load();
    } catch (e) { toast.error(e?.response?.data?.detail || t("notice.postFail")); }
  };

  const remove = async (a) => {
    if (!window.confirm(t("notice.removeConfirm", { title: a.title }))) return;
    try { await api.delete(`/admin/announcements/${a.announcement_id}`); toast.success(t("notice.removed")); load(); }
    catch (e) { toast.error(e?.response?.data?.detail || t("notice.removeFail")); }
  };

  return (
    <div className="grid lg:grid-cols-2 gap-6 items-start" data-testid="notices-tab">
      <div className="border border-border bg-card">
        <div className="p-4 border-b border-border flex items-center gap-2">
          <Megaphone size={16} weight="bold" className="text-primary"/>
          <span className="label-overline">{editing ? t("notice.edit") : t("notice.post")}</span>
        </div>
        <div className="p-4 space-y-3">
          <input value={f.title} onChange={e => setF({ ...f, title: e.target.value })} placeholder={t("notice.titlePh")} data-testid="notice-title"
            className="w-full bg-background border border-border px-3 py-2 text-sm"/>
          <textarea value={f.body} onChange={e => setF({ ...f, body: e.target.value })} rows={5} placeholder={t("notice.bodyPh")} data-testid="notice-body"
            className="w-full bg-background border border-border px-3 py-2 text-sm"/>
          <div className="space-y-2" data-testid="notice-audience">
            {isAdmin && (
              <label className="flex items-center gap-2 text-sm">
                <input type="radio" name="notice-audience" checked={f.audience === "all"} data-testid="notice-audience-all"
                  onChange={() => setF({ ...f, audience: "all", branches: [] })}/>
                {t("notice.wholeCompany")}
              </label>
            )}
            <label className="flex items-center gap-2 text-sm">
              <input type="radio" name="notice-audience" checked={f.audience === "branches"} data-testid="notice-audience-branches"
                onChange={() => setF({ ...f, audience: "branches" })}/>
              {isAdmin ? t("notice.selectedBranches") : t("notice.yourBranches")}
            </label>
            {f.audience === "branches" && (
              <div className="flex flex-wrap gap-2 pl-6">
                {sites.map(name => (
                  <label key={name} className="flex items-center gap-1.5 text-sm border border-border px-2 py-1">
                    <input type="checkbox" checked={f.branches.includes(name)} data-testid={`notice-branch-${name}`}
                      onChange={() => toggleBranch(name)}/>
                    {name}
                  </label>
                ))}
                {sites.length === 0 && <span className="text-xs text-muted-foreground">{t("notice.noBranches")}</span>}
              </div>
            )}
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={f.pinned} onChange={e => setF({ ...f, pinned: e.target.checked })} data-testid="notice-pinned"/>
            {t("notice.pin")}
          </label>
          {!editing && (
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={f.notify_phones} onChange={e => setF({ ...f, notify_phones: e.target.checked })} data-testid="notice-notify-phones"/>
              {t("notice.notify")}
            </label>
          )}
          <button onClick={post} data-testid="post-notice-btn"
            className="w-full bg-foreground text-background px-4 py-3 hover:bg-primary transition-colors font-medium">
            {editing ? t("notice.save") : t("notice.publish")}
          </button>
        </div>
      </div>

      <div className="border border-border bg-card">
        <div className="p-4 border-b border-border flex items-center justify-between">
          <span className="label-overline">{t("notice.published")}</span>
          <span className="font-mono text-xs text-muted-foreground">{items.length}</span>
        </div>
        <div className="divide-y divide-border max-h-[520px] overflow-y-auto" data-testid="notice-list">
          {items.map(a => (
            <div key={a.announcement_id} className="p-4" data-testid={`notice-${a.announcement_id}`}>
              <div className="flex items-start justify-between gap-2">
                <div className="flex items-center gap-2">
                  {a.pinned && <PushPin size={13} weight="fill" className="text-primary"/>}
                  <span className="text-sm font-medium">{a.title}</span>
                </div>
                <div className="flex items-center gap-2">
                  <button onClick={() => startEdit(a)} className="text-muted-foreground hover:text-foreground" data-testid={`edit-notice-${a.announcement_id}`} aria-label={t("common.edit")} title={t("common.edit")}>
                    <PencilSimple size={14} weight="bold"/>
                  </button>
                  <button onClick={() => remove(a)} className="text-muted-foreground hover:text-danger" data-testid={`delete-notice-${a.announcement_id}`} aria-label={t("common.delete")} title={t("common.delete")}>
                    <Trash size={14} weight="bold"/>
                  </button>
                </div>
              </div>
              {a.body && <p className="text-sm text-muted-foreground mt-1 whitespace-pre-wrap">{a.body}</p>}
              <div className="text-[10px] font-mono text-muted-foreground mt-2 flex items-center gap-2 flex-wrap">
                <span>{a.author_name} · {new Date(a.created_at).toLocaleString(locale)} · {a.audience === "branches" ? (a.branches || []).join(", ") : t("notice.wholeCompany")}</span>
                {a.target_count != null && (
                  <button type="button" onClick={() => setOpen(open === a.announcement_id ? null : a.announcement_id)}
                    className="underline" data-testid={`notice-progress-${a.announcement_id}`}>
                    {t("notice.readBy", { read: a.read_count ?? 0, total: a.target_count })}
                  </button>
                )}
              </div>
              {open === a.announcement_id && <Receipts id={a.announcement_id}/>}
            </div>
          ))}
          {items.length === 0 && <div className="p-8 text-sm text-muted-foreground text-center">{t("notice.empty")}</div>}
        </div>
      </div>
    </div>
  );
}
