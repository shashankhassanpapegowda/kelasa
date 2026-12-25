import { useEffect, useState } from "react";
import AppHeader from "@/components/AppHeader";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { fmtDay, today } from "@/lib/format";
import PhoneAlertsCard from "@/components/admin/PhoneAlertsCard";
import { pushSupported, currentSubscription, enablePush } from "@/lib/push";
import { AirplaneTilt, CalendarBlank, Megaphone, PushPin, X } from "@phosphor-icons/react";
import { useI18n } from "@/lib/i18n";

const STATUS_STYLE = {
  pending: "bg-yellow-400 text-black",
  approved: "bg-ok text-black",
  rejected: "bg-danger text-white",
  cancelled: "bg-secondary text-muted-foreground",
};

export default function LeavePage() {
  const { t, locale } = useI18n();
  const [types, setTypes] = useState([]);
  const [balances, setBalances] = useState([]);
  const [requests, setRequests] = useState([]);
  const [holidays, setHolidays] = useState([]);
  const [notices, setNotices] = useState([]);
  const [acking, setAcking] = useState(null);
  const [f, setF] = useState({ type_id: "", start_date: today(), end_date: today(), half_day: false, reason: "" });
  const [busy, setBusy] = useState(false);
  const [pushKey, setPushKey] = useState(0);
  const [sandwich, setSandwich] = useState(false);
  const [preview, setPreview] = useState(null);

  const load = async () => {
    try {
      const [t, b, r, h, n] = await Promise.all([
        api.get("/leave/types"),
        api.get("/leave/balance"),
        api.get("/leave/me"),
        api.get("/holidays"),
        api.get("/announcements", { params: { limit: 100 } }),
      ]);
      const offered = (t.data.types || []).filter(x => x.code === "LV" || x.policy === "monthly_reset");
      setTypes(offered);
      setBalances(b.data.balances || []);
      setSandwich(!!b.data.leave_sandwich_lop);
      setRequests(r.data.requests || []);
      setHolidays((h.data.holidays || []).filter(x => x.date >= today()).slice(0, 6));
      setNotices(n.data.announcements || []);
      setF(prev => ({ ...prev, type_id: prev.type_id || (offered[0]?.type_id ?? "") }));
    } catch { toast.error(t("leave.loadFail")); }
  };

  useEffect(() => { load(); }, []);

  useEffect(() => {
    if (!f.start_date || !f.end_date) return;
    let cancelled = false;
    api.get("/leave/preview", { params: { start_date: f.start_date, end_date: f.half_day ? f.start_date : f.end_date, half_day: f.half_day } })
      .then(r => { if (!cancelled) { setPreview(r.data); setSandwich(!!r.data.leave_sandwich_lop); } })
      .catch(() => { if (!cancelled) setPreview(null); });
    return () => { cancelled = true; };
  }, [f.start_date, f.end_date, f.half_day]);

  const apply = async () => {
    if (!f.type_id) return toast.error(t("leave.pickType"));
    setBusy(true);
    try {
      await api.post("/leave/request", { ...f, end_date: f.half_day ? f.start_date : f.end_date });
      toast.success(t("leave.sent"));
      setF({ ...f, reason: "" });
      load();
      setTimeout(offerPush, 1800);
    } catch (e) { toast.error(e?.response?.data?.detail || t("leave.submitFail")); }
    finally { setBusy(false); }
  };

  const offerPush = async () => {
    if (!pushSupported() || Notification.permission === "denied" || await currentSubscription()) return;
    toast(t("leave.pushTitle"), {
      description: t("leave.pushBody"),
      duration: 12000,
      action: {
        label: t("leave.pushOn"),
        onClick: async () => {
          try { await enablePush(); toast.success(t("phone.enabled")); setPushKey(k => k + 1); }
          catch (e) { toast.error(e?.response?.data?.detail || e?.message || t("leave.pushFail")); }
        },
      },
    });
  };

  const cancel = async (r) => {
    if (!window.confirm(t("leave.cancelConfirm"))) return;
    try { await api.post(`/leave/${r.leave_id}/cancel`); toast.success(t("leave.cancelled")); load(); }
    catch (e) { toast.error(e?.response?.data?.detail || t("leave.cancelFail")); }
  };

  return (
    <div className="min-h-screen bg-background flex flex-col">
      <AppHeader/>
      <main className="flex-1">
        <div className="px-4 sm:px-6 py-6">
          <div className="label-overline" data-testid="leave-overline">{t("leave.overline")}</div>
          <h1 className="page-title">{t("leave.title")}</h1>

          <div className="mt-6"><PhoneAlertsCard audience="employee" refreshKey={pushKey}/></div>

          {holidays[0] && (
            <div className="mt-6 border border-border bg-card p-4" data-testid="leave-next-holiday">
              <div className="label-overline mb-1">{t("hub.nextHoliday")}</div>
              <div className="text-sm">{fmtDay(holidays[0].date, locale)} · {holidays[0].name}</div>
            </div>
          )}

          <div className="mt-6 grid grid-cols-2 lg:grid-cols-4 gap-0 border border-border bg-card" data-testid="leave-balance-cards">
            {balances.map(b => (
              <div key={b.type_id} className="p-5 border-b lg:border-b-0 border-r last:border-r-0 border-border" data-testid={`balance-${b.code}`}>
                <div className="flex items-center justify-between gap-2">
                  <span className="label-overline">{b.name === "Leave" ? t("leave.typeFallback") : b.name}</span>
                  <span className="w-2 h-2" style={{ background: b.color }}/>
                </div>
                <div className="stat-value mt-3">{b.available}</div>
                <div className="text-[10px] font-mono text-muted-foreground mt-1" data-testid="leave-balance-caption">
                  {t("leave.balance", { available: b.available, used: b.used })}{b.pending ? ` · ${t("leave.pending", { count: b.pending })}` : ""}
                </div>
              </div>
            ))}
            {balances.length === 0 && <div className="p-6 text-sm text-muted-foreground col-span-4">{t("leave.none")}</div>}
          </div>

          <div className="mt-6 grid lg:grid-cols-3 gap-6 items-start">
            <div className="border border-border bg-card">
              <div className="p-4 border-b border-border flex items-center gap-2">
                <AirplaneTilt size={16} weight="bold" className="text-primary"/>
                <span className="label-overline">{t("leave.apply")}</span>
              </div>
              <div className="p-4 space-y-3">
                <div>
                  <label className="label-overline mb-1.5 block">{t("leave.type")}</label>
                  <div className="text-sm" data-testid="leave-type-select">{t("leave.typeHelp", { name: (!types[0]?.name || types[0].name === "Leave") ? t("leave.typeFallback") : types[0].name })}</div>
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="label-overline mb-1.5 block">{t("leave.from")}</label>
                    <input type="date" value={f.start_date} data-testid="leave-start"
                      onChange={e => setF({ ...f, start_date: e.target.value, end_date: e.target.value > f.end_date ? e.target.value : f.end_date })}
                      className="w-full bg-background border border-border px-3 py-2 text-sm font-mono"/>
                  </div>
                  <div>
                    <label className="label-overline mb-1.5 block">{t("leave.to")}</label>
                    <input type="date" value={f.half_day ? f.start_date : f.end_date} disabled={f.half_day} data-testid="leave-end"
                      onChange={e => setF({ ...f, end_date: e.target.value })}
                      className="w-full bg-background border border-border px-3 py-2 text-sm font-mono disabled:opacity-50"/>
                  </div>
                </div>
                <label className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={f.half_day} onChange={e => setF({ ...f, half_day: e.target.checked })} data-testid="leave-half-day"/>
                  {t("leave.half")}
                </label>
                <p className="text-xs text-muted-foreground">{t("leave.rule")}</p>
                {sandwich && preview?.warning_dates?.length > 0 && (
                  <div className="text-sm border border-danger/40 bg-danger/10 px-3 py-2" data-testid="sandwich-lop-warning">
                    {t("leave.sandwich", { dates: preview.warning_dates.map(d => fmtDay(d, locale)).join(", ") })}
                  </div>
                )}
                <div>
                  <label className="label-overline mb-1.5 block">{t("leave.reason")}</label>
                  <textarea value={f.reason} onChange={e => setF({ ...f, reason: e.target.value })} rows={3} data-testid="leave-reason"
                    placeholder={t("leave.reasonPh")} className="w-full bg-background border border-border px-3 py-2 text-sm"/>
                </div>
                <button onClick={apply} disabled={busy} data-testid="submit-leave-btn"
                  className="w-full bg-foreground text-background px-4 py-3 hover:bg-primary transition-colors font-medium disabled:opacity-50">
                  {t("leave.submit")}
                </button>
              </div>
            </div>

            <div className="lg:col-span-2 border border-border bg-card">
              <div className="p-4 border-b border-border flex items-center justify-between">
                <span className="label-overline">{t("leave.requests")}</span>
                <span className="font-mono text-xs text-muted-foreground">{requests.length}</span>
              </div>
              <div className="divide-y divide-border max-h-[420px] overflow-y-auto" data-testid="my-leave-list">
                {requests.map(r => (
                  <div key={r.leave_id} className="p-4 flex items-start gap-3" data-testid={`my-leave-${r.leave_id}`}>
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="text-sm font-medium">{r.type_name}</span>
                        <span className={`text-[9px] font-medium px-1.5 py-0.5 ${STATUS_STYLE[r.status]}`}>{t(`status.${r.status}`)}</span>
                      </div>
                      <div className="font-mono text-sm mt-1">
                        {fmtDay(r.start_date, locale)} → {fmtDay(r.end_date, locale)} <span className="text-muted-foreground">· {t("leave.daysLine", { days: r.days, paid: r.paid_days, unpaid: r.lop_days || 0 })}</span>
                      </div>
                      {r.reason && <div className="text-xs text-muted-foreground italic mt-1">“{r.reason}”</div>}
                      {r.status === "cancelled" && r.cancelled_by_name && (
                        <div className="text-[10px] font-mono text-muted-foreground mt-1">
                          {t("leave.cancelledBy", { name: r.cancelled_by_name })}
                        </div>
                      )}
                      {r.status !== "cancelled" && r.decided_by_name && (
                        <div className="text-[10px] font-mono text-muted-foreground mt-1">
                          {t("leave.decidedBy", { status: t(`status.${r.status}`), name: r.decided_by_name })}{r.decision_note ? ` · ${r.decision_note}` : ""}
                        </div>
                      )}
                    </div>
                    {(r.status === "pending" || r.status === "approved") && (
                      <button onClick={() => cancel(r)} className="text-[10px] label-overline text-muted-foreground hover:text-danger inline-flex items-center gap-1" data-testid={`cancel-leave-${r.leave_id}`}>
                        <X size={11} weight="bold"/> {t("leave.cancel")}
                      </button>
                    )}
                  </div>
                ))}
                {requests.length === 0 && <div className="empty-state">{t("leave.empty")}</div>}
              </div>
            </div>
          </div>

          <div className="mt-6 grid lg:grid-cols-2 gap-6 items-start">
            <div className="border border-border bg-card">
              <div className="p-4 border-b border-border flex items-center gap-2">
                <CalendarBlank size={16} weight="bold" className="text-primary"/>
                <span className="label-overline">{t("leave.holidays")}</span>
              </div>
              <div className="divide-y divide-border" data-testid="upcoming-holidays">
                {holidays.map(h => (
                  <div key={h.holiday_id} className="p-3 flex items-center gap-3">
                    <span className="font-mono text-xs text-muted-foreground w-28">{fmtDay(h.date, locale)}</span>
                    <span className="text-sm">{h.name}</span>
                  </div>
                ))}
                {holidays.length === 0 && <div className="p-6 text-sm text-muted-foreground">{t("leave.noHolidays")}</div>}
              </div>
            </div>

            <div className="border border-border bg-card">
              <div className="p-4 border-b border-border flex items-center gap-2">
                <Megaphone size={16} weight="bold" className="text-primary"/>
                <span className="label-overline">{t("leave.notices")}</span>
                {notices.some(a => a.unread) && (
                  <span className="bg-danger text-white text-[9px] font-mono px-1.5 py-0.5" data-testid="notices-unread-badge">
                    {t("notice.unreadCount", { count: notices.filter(a => a.unread).length })}
                  </span>
                )}
              </div>
              <div className="divide-y divide-border max-h-[420px] overflow-y-auto" data-testid="employee-notices">
                {notices.map(a => (
                  <div key={a.announcement_id} className="p-4" data-testid={`employee-notice-${a.announcement_id}`}>
                    <div className="flex items-center gap-2 flex-wrap">
                      {a.pinned && <PushPin size={13} weight="fill" className="text-primary"/>}
                      <span className="text-sm font-medium">{a.title}</span>
                      {a.unread && <span className="bg-danger text-white text-[9px] font-mono px-1.5 py-0.5" data-testid={`notice-unread-${a.announcement_id}`}>{t("notice.unread")}</span>}
                    </div>
                    {a.body && <p className="text-sm text-muted-foreground mt-1 whitespace-pre-wrap">{a.body}</p>}
                    <div className="text-[10px] font-mono text-muted-foreground mt-2 flex items-center gap-2 flex-wrap">
                      <span>{a.author_name} · {new Date(a.created_at).toLocaleDateString(locale || "en-IN", { timeZone: "Asia/Kolkata" })}</span>
                      {a.unread ? (
                        <button type="button" disabled={acking === a.announcement_id} data-testid={`notice-ack-${a.announcement_id}`}
                          className="underline text-foreground disabled:opacity-50"
                          onClick={async () => {
                            setAcking(a.announcement_id);
                            try {
                              const { data } = await api.post(`/notices/${a.announcement_id}/read`);
                              setNotices(prev => prev.map(n => n.announcement_id === a.announcement_id ? { ...n, unread: false, read_at: data.read_at } : n));
                              toast.success(t("notice.acked"));
                            } catch { toast.error(t("notice.ackFail")); }
                            finally { setAcking(null); }
                          }}>{acking === a.announcement_id ? t("notice.acking") : t("notice.ack")}</button>
                      ) : (
                        <span>{t("notice.acked")}</span>
                      )}
                    </div>
                  </div>
                ))}
                {notices.length === 0 && <div className="p-6 text-sm text-muted-foreground">{t("leave.noNotices")}</div>}
              </div>
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}
