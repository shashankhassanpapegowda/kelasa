import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { useAuth } from "@/lib/auth";
import AppHeader from "@/components/AppHeader";
import AuthPhoto from "@/components/AuthPhoto";
import ChatNotice from "@/components/ChatNotice";
import { resizeChatPhoto } from "@/lib/chatPhoto";
import { Cake, Heart, Briefcase, PaperPlaneRight, ChatsCircle, ImageSquare, Prohibit, CaretLeft } from "@phosphor-icons/react";
import { useI18n } from "@/lib/i18n";
import { EmptyState, LoadingBlock } from "@/components/ui/chrome";
import CallButtons from "@/components/CallButtons";
import RecentCalls from "@/components/RecentCalls";

const KIND = {
  birthday: { label: "Birthday", icon: Cake, color: "#FF3B30" },
  wedding_anniversary: { label: "Wedding anniversary", icon: Heart, color: "#E91E63" },
  work_anniversary: { label: "Work anniversary", icon: Briefcase, color: "#0047FF" },
};
const fmtWhen = (iso) => new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const threadId = (item) => item?.thread_id || item?.wish_id;

const preview = (item) => {
  const last = item.last_message || (item.messages || [])[(item.messages || []).length - 1];
  if (!last) return "No messages yet";
  const text = (last.message || last.body || "").trim();
  if (text) return text;
  if (last.photo_path) return "Photo";
  return "";
};

export default function WishesPage() {
  const { user } = useAuth();
  const { t } = useI18n();
  const params = new URLSearchParams(window.location.search);
  const withUser = params.get("with");
  const [items, setItems] = useState(null);
  const [openId, setOpenId] = useState(params.get("open"));
  const [live, setLive] = useState(null);
  const [meta, setMeta] = useState({ chat_enabled: true, chat_disabled: false });
  const [tick, setTick] = useState(0);

  const loadList = () => api.get("/wishes").then(r => {
    setItems(r.data.wishes || []);
    setMeta({ chat_enabled: r.data.chat_enabled !== false, chat_disabled: !!r.data.chat_disabled });
  }).catch(() => setItems([]));

  useEffect(() => { loadList(); }, []);

  useEffect(() => {
    if (!withUser) return undefined;
    let stop = false;
    api.post("/chat/open", { user_id: withUser }).then(r => {
      if (stop) return;
      const id = r.data.thread.thread_id;
      setOpenId(id);
      const url = new URL(window.location.href);
      url.searchParams.delete("with");
      url.searchParams.set("open", id);
      window.history.replaceState(null, "", `${url.pathname}${url.search}`);
      loadList();
    }).catch(e => toast.error(e?.response?.data?.detail || "Could not open that conversation"));
    return () => { stop = true; };
  }, [withUser]);

  useEffect(() => {
    const tick = () => { if (!document.hidden) loadList(); };
    const id = setInterval(tick, 30000);
    const onVis = () => { if (!document.hidden) loadList(); };
    document.addEventListener("visibilitychange", onVis);
    return () => { clearInterval(id); document.removeEventListener("visibilitychange", onVis); };
  }, []);

  useEffect(() => {
    if (!openId) { setLive(null); return undefined; }
    let stop = false;
    const pull = () => {
      if (document.hidden) return;
      api.get(`/chat/threads/${openId}`).then(r => { if (!stop) setLive(r.data); }).catch(() => {});
    };
    pull();
    const id = setInterval(pull, 5000);
    const onVis = () => { if (!document.hidden) pull(); };
    document.addEventListener("visibilitychange", onVis);
    return () => { stop = true; clearInterval(id); document.removeEventListener("visibilitychange", onVis); };
  }, [openId, tick]);

  const selected = items?.find(item => threadId(item) === openId) || null;
  useEffect(() => {
    if (!openId || !selected?.unread) return;
    api.post(`/chat/threads/${openId}/read`).then(() => {
      setItems(list => (list || []).map(item => threadId(item) === openId ? { ...item, unread: false } : item));
      window.dispatchEvent(new Event("kelasa-wishes-read"));
    }).catch(() => {});
  }, [openId, selected?.unread]);

  const thread = live?.thread_id === openId ? live : null;

  return (
    <div className="min-h-screen bg-background">
      <AppHeader/>
      <main className="max-w-[1100px] mx-auto px-4 sm:px-6 lg:px-8 py-8" data-testid="wishes-page">
        <div className="label-overline">{t("wish.overline")}</div>
        <h1 className="page-title">{t("wish.title")}</h1>
        <p className="text-sm text-muted-foreground mt-2 max-w-xl">{t("wish.intro")}</p>
        <ChatNotice className="mt-2 max-w-xl"/>
        <RecentCalls/>
        {meta.chat_enabled === false && (
          <p className="mt-3 text-sm text-danger" data-testid="chat-company-off">{t("wish.companyOff")}</p>
        )}
        {meta.chat_disabled && (
          <p className="mt-3 text-sm text-danger" data-testid="chat-account-off">{t("wish.accountOff")}</p>
        )}
        {!items ? <div className="mt-8"><LoadingBlock label={t("common.loading")}/></div> : items.length === 0 ? (
          <EmptyState testid="wishes-empty" className="mt-8 border border-border bg-card">{t("wish.empty")}</EmptyState>
        ) : (
          <div className="mt-8 grid md:grid-cols-[320px_minmax(0,1fr)] gap-6 items-start min-w-0">
            <div className={`border border-border bg-card divide-y divide-border min-w-0 ${openId ? "hidden md:block" : ""}`} data-testid="wishes-list">
              {items.map(item => (
                <ThreadRow key={threadId(item)} item={item} active={threadId(item) === openId} onClick={() => setOpenId(threadId(item))}/>
              ))}
            </div>
            <div className={`min-w-0 ${openId ? "" : "hidden md:block"}`}>
              {openId && (
                <button type="button" className="icon-btn mb-3 md:hidden" data-testid="wish-back" onClick={() => setOpenId(null)}>
                  <CaretLeft size={16} weight="bold"/> {t("common.back")}
                </button>
              )}
              {thread ? (
                <Thread key={openId} thread={thread} me={user?.user_id} onChanged={() => { loadList(); setTick(value => value + 1); }}/>
              ) : (
                <div className="border border-border bg-card empty-state">{openId ? t("common.loading") : t("wish.pick")}</div>
              )}
            </div>
          </div>
        )}
      </main>
    </div>
  );
}

function ThreadRow({ item, active, onClick }) {
  const { t } = useI18n();
  const kindKey = item.kind === "birthday" ? "kind.birthday" : item.kind === "wedding_anniversary" ? "kind.wedding" : item.kind === "work_anniversary" ? "kind.work" : "";
  const id = threadId(item);
  const direct = item.thread_type === "direct";
  const meta = KIND[item.kind] || { label: t("wish.message"), icon: ChatsCircle, color: "#111111" };
  const Icon = direct ? ChatsCircle : meta.icon;
  const color = direct ? "#0047FF" : meta.color;
  const other = direct ? (item.other_name || t("wish.conversation")) : (item.direction === "received" ? item.from_name : item.to_name);
  const label = kindKey ? t(kindKey) : meta.label;
  const subtitle = direct
    ? t("wish.direct")
    : (item.direction === "received" ? t("wish.wishedYou", { label }) : t("wish.youWished", { label }));
  return (
    <button onClick={onClick} data-testid={`wish-thread-${id}`}
      className={`w-full text-left p-3 flex items-start gap-3 transition-colors ${active ? "bg-secondary" : "hover:bg-secondary/50"}`}>
      <span className="w-8 h-8 rounded-full grid place-items-center text-white shrink-0" style={{ background: color }}><Icon size={14} weight="fill"/></span>
      <span className="min-w-0 flex-1">
        <span className="flex items-center gap-2">
          <span className="text-sm font-medium truncate">{other}</span>
          {item.unread && <span className="w-2 h-2 rounded-full bg-primary shrink-0" data-testid={`wish-unread-${id}`}/>}
        </span>
        <span className="block text-[11px] text-muted-foreground">{subtitle}</span>
        <span className="block text-xs text-muted-foreground truncate mt-0.5">{preview(item)}</span>
      </span>
    </button>
  );
}

function Thread({ thread, me, onChanged }) {
  const { t } = useI18n();
  const [msg, setMsg] = useState("");
  const [photo, setPhoto] = useState(null);
  const [busy, setBusy] = useState(false);
  const [reporting, setReporting] = useState(false);
  const [reason, setReason] = useState("");
  const [picked, setPicked] = useState({});
  const fileRef = useRef(null);
  const end = useRef(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [thread.messages?.length]);

  const onFile = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    try { setPhoto(await resizeChatPhoto(file)); }
    catch (err) { toast.error(err.message || t("wish.photoFail")); }
  };
  const send = async () => {
    if (!msg.trim() && !photo) return;
    setBusy(true);
    try {
      await api.post(`/chat/threads/${thread.thread_id}/messages`, { body: msg, image_b64: photo || undefined });
      setMsg("");
      setPhoto(null);
      onChanged();
    } catch (e) { toast.error(e?.response?.data?.detail || t("wish.sendFail")); }
    finally { setBusy(false); }
  };
  const toggleBlock = async () => {
    try {
      if (thread.blocked_by_me) {
        await api.delete(`/chat/blocks/${thread.other_user_id}`);
        toast.success(t("wish.unblocked"));
      } else {
        await api.post("/chat/blocks", { user_id: thread.other_user_id });
        toast.success(t("wish.blocked"));
      }
      onChanged();
    } catch (e) { toast.error(e?.response?.data?.detail || t("wish.blockFail")); }
  };
  const report = async () => {
    if (!reason.trim()) return toast.error(t("wish.reportNeed"));
    const message_ids = Object.keys(picked).filter(id => picked[id]);
    setBusy(true);
    try {
      await api.post("/chat/reports", {
        thread_id: thread.thread_id,
        reason,
        ...(message_ids.length ? { message_ids } : {}),
      });
      toast.success(t("wish.reportSent"));
      setReporting(false);
      setReason("");
      setPicked({});
    } catch (e) { toast.error(e?.response?.data?.detail || t("wish.reportFail")); }
    finally { setBusy(false); }
  };

  const direct = thread.thread_type === "direct";
  const meta = KIND[thread.kind];
  const title = direct
    ? (thread.other_name || "Conversation")
    : (thread.direction === "received" ? `${thread.from_name} → you` : `You → ${thread.to_name}`);

  return (
    <div className="border border-border bg-card flex flex-col min-w-0 w-full" data-testid="wish-conversation">
      <div className="p-4 border-b border-border flex items-center gap-2 flex-wrap">
        <ChatsCircle size={16} weight="bold" className="text-primary"/>
        <span className="text-sm font-medium min-w-0 truncate">{title}</span>
        {!direct && meta && (
          <span className="text-[10px] font-mono text-muted-foreground">{meta.label}{thread.years ? ` · ${thread.years} yrs` : ""} · {thread.occasion_date}</span>
        )}
        <span className="flex flex-wrap items-center justify-end gap-2 min-w-0 w-full sm:ml-auto sm:w-auto">
          {thread.other_user_id && thread.can_send && (
            <CallButtons userId={thread.other_user_id} name={direct ? thread.other_name : (thread.direction === "received" ? thread.from_name : thread.to_name)}/>
          )}
          {thread.blocked_by_me ? (
            <button type="button" onClick={toggleBlock} className="text-[11px] border border-border px-2 py-1" data-testid="chat-unblock-btn">{t("wish.unblock")}</button>
          ) : (
            <button type="button" onClick={toggleBlock} className="text-[11px] border border-border px-2 py-1 inline-flex items-center gap-1" data-testid="chat-block-btn">
              <Prohibit size={12} weight="bold"/> {t("wish.block")}
            </button>
          )}
          <button type="button" onClick={() => setReporting(open => !open)} className="text-[11px] border border-border px-2 py-1" data-testid="chat-report-btn">{t("wish.report")}</button>
        </span>
      </div>
      <div className="p-4 space-y-3 max-h-[420px] overflow-y-auto">
        {(thread.messages || []).map((m) => {
          const mine = m.from_user_id === me;
          const id = m.message_id || m.created_at;
          return (
            <div key={id} className={`flex ${mine ? "justify-end" : "justify-start"}`} data-testid="wish-message-bubble">
              <div className={`max-w-[80%] px-3 py-2 text-sm ${mine ? "bg-foreground text-background" : "bg-secondary"}`}>
                {m.photo_path && (
                  <AuthPhoto path={m.photo_path} alt="Chat photo" className="max-w-full max-h-64 object-contain mb-2 bg-background"/>
                )}
                {!!(m.message || m.body) && <div className="whitespace-pre-wrap break-words">{m.message || m.body}</div>}
                <div className={`text-[10px] mt-1 font-mono ${mine ? "opacity-60" : "text-muted-foreground"}`}>{mine ? t("common.you") : m.from_name} · {fmtWhen(m.created_at)}</div>
                {reporting && (
                  <label className={`mt-1 flex items-center gap-1 text-[10px] ${mine ? "opacity-80" : "text-muted-foreground"}`}>
                    <input type="checkbox" checked={!!picked[id]} onChange={() => setPicked(prev => ({ ...prev, [id]: !prev[id] }))}/>
                    {t("wish.include")}
                  </label>
                )}
              </div>
            </div>
          );
        })}
        <div ref={end}/>
      </div>
      <div className="p-3 border-t border-border space-y-2">
        <ChatNotice/>
        {reporting && (
          <div className="flex gap-2" data-testid="chat-report-form">
            <input value={reason} onChange={e => setReason(e.target.value)} maxLength={500} placeholder={t("wish.why")}
              className="flex-1 bg-background border border-border px-3 py-2 text-sm" data-testid="chat-report-reason"/>
            <button type="button" onClick={report} disabled={busy} className="border border-border px-3 py-2 text-sm" data-testid="chat-report-send">{t("wish.sendReport")}</button>
          </div>
        )}
        {thread.can_send ? (
          <div className="flex gap-2 items-center min-w-0">
            <input ref={fileRef} type="file" accept="image/jpeg,image/png" className="hidden" onChange={onFile}/>
            <button type="button" onClick={() => fileRef.current?.click()} className="border border-border px-2 py-2" data-testid="chat-photo-btn" title={t("wish.attach")}>
              <ImageSquare size={16} weight="bold"/>
            </button>
            <input value={msg} onChange={e => setMsg(e.target.value)} onKeyDown={e => e.key === "Enter" && send()} maxLength={500}
              placeholder={thread.direction === "received" && !direct ? t("wish.thanks") : t("wish.write")}
              className="flex-1 min-w-0 bg-background border border-border px-3 py-2 text-sm" data-testid="wish-reply-input"/>
            <button onClick={send} disabled={busy || (!msg.trim() && !photo)} data-testid="wish-reply-btn"
              className="bg-foreground text-background px-3 py-2 hover:bg-primary transition-colors disabled:opacity-40"><PaperPlaneRight size={16} weight="bold"/></button>
          </div>
        ) : (
          <p className="text-sm text-muted-foreground" data-testid="chat-send-blocked">{thread.send_block || t("wish.cant")}</p>
        )}
        {photo && <button type="button" onClick={() => setPhoto(null)} className="text-[11px] text-muted-foreground" data-testid="chat-photo-clear">{t("wish.removePhoto")}</button>}
      </div>
    </div>
  );
}
