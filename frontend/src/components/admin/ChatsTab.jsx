import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import AuthPhoto from "@/components/AuthPhoto";
import ChatNotice from "@/components/ChatNotice";

const fmtWhen = (iso) => iso ? new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";

export default function ChatsTab() {
  const [q, setQ] = useState("");
  const [threads, setThreads] = useState(null);
  const [openId, setOpenId] = useState(null);
  const [thread, setThread] = useState(null);
  const [reports, setReports] = useState([]);
  const [enabled, setEnabled] = useState(true);
  const [peopleQ, setPeopleQ] = useState("");
  const [people, setPeople] = useState([]);

  const loadThreads = (query = q) => {
    api.get("/admin/chats", { params: query.trim() ? { q: query.trim() } : {} })
      .then(r => setThreads(r.data.threads || []))
      .catch(e => { setThreads([]); toast.error(e?.response?.data?.detail || "Could not load chats"); });
  };
  const loadReports = () => api.get("/admin/chat/reports").then(r => setReports(r.data.reports || [])).catch(() => setReports([]));
  const loadSettings = () => api.get("/admin/chat/settings").then(r => setEnabled(r.data.chat_enabled !== false)).catch(() => {});

  useEffect(() => {
    loadSettings();
    loadReports();
    loadThreads("");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!openId) { setThread(null); return; }
    api.get(`/admin/chats/${openId}`).then(r => setThread(r.data)).catch(() => { setThread(null); toast.error("Could not open that conversation"); });
  }, [openId]);

  const searchPeople = (value) => {
    setPeopleQ(value);
    if (!value.trim()) { setPeople([]); return; }
    api.get("/admin/chat/people", { params: { q: value.trim() } })
      .then(r => setPeople(r.data.people || []))
      .catch(() => setPeople([]));
  };

  const setCompany = async (on) => {
    try {
      await api.patch("/admin/chat/settings", { chat_enabled: on });
      setEnabled(on);
      toast.success(on ? "Chat is on" : "Chat is off for the company");
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not update chat"); }
  };

  const setPerson = async (person, disabled) => {
    try {
      await api.patch(`/admin/users/${person.user_id}/chat`, { chat_disabled: disabled });
      toast.success(disabled ? `Chat off for ${person.name}` : `Chat on for ${person.name}`);
      setPeople(list => list.map(item => item.user_id === person.user_id ? { ...item, chat_disabled: disabled } : item));
      if (thread) {
        setThread({
          ...thread,
          participants: (thread.participants || []).map(item => item.user_id === person.user_id ? { ...item, chat_disabled: disabled } : item),
        });
      }
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not update that person"); }
  };

  const handleReport = async (report) => {
    try {
      await api.post(`/admin/chat/reports/${report.report_id}/handle`, { status: "handled" });
      toast.success("Report marked handled");
      loadReports();
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not update the report"); }
  };

  return (
    <div className="space-y-6" data-testid="admin-chats">
      <section className="border border-border bg-card p-4 flex items-center justify-between gap-4 flex-wrap">
        <div>
          <div className="label-overline">Company</div>
          <p className="text-sm mt-1">When chat is off, nobody can send. Existing messages stay until the 7-day purge.</p>
          <ChatNotice className="mt-2"/>
        </div>
        <button type="button" onClick={() => setCompany(!enabled)} data-testid="admin-chat-company"
          className={`px-3 py-2 text-sm border ${enabled ? "border-[#00A86B] text-[#00A86B]" : "border-[#FF3B30] text-[#FF3B30]"}`}>
          Chat {enabled ? "on" : "off"}
        </button>
      </section>

      <section className="border border-border bg-card p-4">
        <div className="label-overline">Turn chat off for one person</div>
        <input value={peopleQ} onChange={e => searchPeople(e.target.value)} placeholder="Search by name" data-testid="admin-chat-people-search"
          className="mt-2 w-full max-w-sm bg-background border border-border px-3 py-2 text-sm"/>
        <div className="mt-2 divide-y divide-border">
          {people.map(person => (
            <div key={person.user_id} className="py-2 flex items-center justify-between gap-3 text-sm">
              <span className="truncate">{person.name}{person.site ? ` · ${person.site}` : ""}</span>
              <button type="button" data-testid={`admin-chat-disable-${person.user_id}`} onClick={() => setPerson(person, !person.chat_disabled)}
                className="text-[11px] border border-border px-2 py-1 shrink-0">
                {person.chat_disabled ? "Turn on" : "Turn off"}
              </button>
            </div>
          ))}
        </div>
      </section>

      <div className="grid lg:grid-cols-[320px_1fr] gap-6 items-start">
        <div>
          <input value={q} onChange={e => { setQ(e.target.value); loadThreads(e.target.value); }} placeholder="Search by name" data-testid="admin-chat-search"
            className="w-full bg-card border border-border px-3 py-2 text-sm mb-3"/>
          <div className="border border-border bg-card divide-y divide-border max-h-[520px] overflow-y-auto" data-testid="admin-chat-list">
            {!threads ? <div className="p-4 text-sm text-muted-foreground">Loading…</div> : threads.length === 0 ? (
              <div className="p-4 text-sm text-muted-foreground">No conversations.</div>
            ) : threads.map(item => (
              <button key={item.thread_id} type="button" onClick={() => setOpenId(item.thread_id)} data-testid={`admin-chat-thread-${item.thread_id}`}
                className={`w-full text-left p-3 ${openId === item.thread_id ? "bg-secondary" : "hover:bg-secondary/50"}`}>
                <div className="text-sm font-medium truncate">{item.title || "Conversation"}</div>
                <div className="text-[11px] text-muted-foreground">{item.thread_type === "wish" ? "Wish" : "Direct"} · {fmtWhen(item.updated_at)}</div>
                <div className="text-xs text-muted-foreground truncate">{item.preview}</div>
              </button>
            ))}
          </div>
        </div>
        <div className="border border-border bg-card min-h-[240px]" data-testid="admin-chat-reader">
          {!thread ? <div className="p-6 text-sm text-muted-foreground">Open a conversation to read it. Sending stays with the two people in it.</div> : (
            <div>
              <div className="p-4 border-b border-border">
                <div className="text-sm font-medium">{(thread.participants || []).map(p => p.name).filter(Boolean).join(" · ")}</div>
                <ChatNotice className="mt-1"/>
                <div className="mt-2 flex flex-wrap gap-2">
                  {(thread.participants || []).map(person => (
                    <button key={person.user_id} type="button" onClick={() => setPerson(person, !person.chat_disabled)}
                      data-testid={`admin-chat-person-${person.user_id}`}
                      className="text-[11px] border border-border px-2 py-1">
                      {person.name}: chat {person.chat_disabled ? "off" : "on"}
                    </button>
                  ))}
                </div>
              </div>
              <div className="p-4 space-y-3 max-h-[480px] overflow-y-auto" data-testid="admin-chat-messages">
                {(thread.messages || []).map(m => (
                  <div key={m.message_id || m.created_at} className="text-sm">
                    <div className="text-[11px] text-muted-foreground">{m.from_name} · {fmtWhen(m.created_at)}</div>
                    {m.photo_path && <AuthPhoto path={m.photo_path} alt="Chat photo" className="max-w-full max-h-64 object-contain my-1"/>}
                    {!!(m.body || m.message) && <div className="whitespace-pre-wrap break-words">{m.body || m.message}</div>}
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>

      <section className="border border-border bg-card" data-testid="admin-chat-reports">
        <div className="p-4 border-b border-border label-overline">Reports</div>
        {reports.length === 0 ? <div className="p-4 text-sm text-muted-foreground">No reports.</div> : (
          <div className="divide-y divide-border">
            {reports.map(report => (
              <div key={report.report_id} className="p-4 text-sm" data-testid={`admin-chat-report-${report.report_id}`}>
                <div className="flex items-center justify-between gap-3">
                  <div className="font-medium">{report.reporter_name} · {report.status}</div>
                  {report.status !== "handled" && (
                    <button type="button" onClick={() => handleReport(report)} className="text-[11px] border border-border px-2 py-1" data-testid={`admin-chat-report-handle-${report.report_id}`}>
                      Mark handled
                    </button>
                  )}
                </div>
                <p className="mt-1">{report.reason}</p>
                <div className="mt-2 space-y-1 text-xs text-muted-foreground">
                  {(report.snapshot || []).map((item, index) => (
                    <div key={item.message_id || index}>{item.from_name}: {item.body || (item.photo_path ? "Photo" : "")}</div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
