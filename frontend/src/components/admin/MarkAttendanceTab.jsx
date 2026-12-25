import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { fmtTime } from "@/lib/format";
import ProxyBadge from "@/components/ProxyBadge";
import {
  PROXY_REASONS, dateAllowed, defaultAction, filterStaff, hmInZone, localToday, minMarkDate, nowHm, reasonKey,
} from "@/lib/proxyAttendance.mjs";
import { MagnifyingGlass, SignIn, SignOut } from "@phosphor-icons/react";

const STATUS_CLASS = {
  not_in: "bg-secondary text-muted-foreground",
  checked_in: "bg-ok/15 text-[#00A152]",
  checked_out: "bg-foreground/10 text-foreground",
};

export default function MarkAttendanceTab() {
  const { t } = useI18n();
  const { user } = useAuth();
  const tz = user?.timezone || "Asia/Kolkata";
  const today = localToday(new Date(), tz);
  const [date, setDate] = useState(today);
  const [staff, setStaff] = useState([]);
  const [bounds, setBounds] = useState({ today, min_date: minMarkDate(today) });
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("all");
  const [branch, setBranch] = useState("all");
  const [selected, setSelected] = useState(null);
  const [action, setAction] = useState("check_in");
  const [checkIn, setCheckIn] = useState(nowHm());
  const [checkOut, setCheckOut] = useState(nowHm());
  const [reason, setReason] = useState("forgot_phone");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const formRef = useRef(null);

  const load = (day = date) => {
    setLoading(true);
    api.get("/proxy-attendance", { params: { date: day } })
      .then((r) => {
        setStaff(r.data.staff || []);
        setBounds({ today: r.data.today || today, min_date: r.data.min_date || minMarkDate(today) });
      })
      .catch((e) => toast.error(e?.response?.data?.detail || t("proxy.loadFail")))
      .finally(() => setLoading(false));
  };

  useEffect(() => { load(date); }, [date]); // eslint-disable-line react-hooks/exhaustive-deps

  const branches = useMemo(
    () => [...new Set(staff.map((row) => row.site).filter(Boolean))].sort(),
    [staff],
  );
  const visible = useMemo(() => filterStaff(staff, { query, status, branch }), [staff, query, status, branch]);

  const pick = (row) => {
    setSelected(row);
    const next = defaultAction(row.status, date, bounds.today);
    setAction(next);
    const live = date === bounds.today ? nowHm(new Date(), tz) : "09:00";
    setCheckIn(row.check_in ? hmInZone(row.check_in, tz) : live);
    setCheckOut(date === bounds.today ? nowHm(new Date(), tz) : "18:00");
    setReason("forgot_phone");
    setNote("");
    window.requestAnimationFrame(() => formRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" }));
  };

  const submit = async () => {
    if (!selected) return;
    if (!dateAllowed(date, bounds.today)) {
      toast.error(t("proxy.badDate"));
      return;
    }
    setBusy(true);
    try {
      await api.post("/proxy-attendance", {
        user_id: selected.user_id,
        date,
        action,
        check_in: action === "check_out" ? undefined : checkIn,
        check_out: action === "check_in" ? undefined : checkOut,
        reason,
        note,
      });
      toast.success(t("proxy.saved", { name: selected.name }));
      setSelected(null);
      load(date);
    } catch (e) {
      toast.error(e?.response?.data?.detail || t("proxy.saveFail"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4 max-w-4xl" data-testid="mark-attendance-tab">
      <p className="text-sm text-muted-foreground">{t("proxy.help")}</p>

      <div className="border border-border bg-card p-4 space-y-3">
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <label className="text-xs text-muted-foreground">
            {t("proxy.date")}
            <input
              type="date"
              value={date}
              min={bounds.min_date}
              max={bounds.today}
              onChange={(e) => { setDate(e.target.value); setSelected(null); }}
              className="mt-1 w-full min-h-11 bg-background border border-border px-3 py-2 text-sm font-mono"
              data-testid="proxy-date"
            />
          </label>
          <label className="text-xs text-muted-foreground">
            {t("proxy.search")}
            <span className="relative mt-1 block">
              <MagnifyingGlass size={14} weight="bold" className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground"/>
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={t("proxy.searchPh")}
                className="w-full min-h-11 bg-background border border-border pl-8 pr-3 py-2 text-sm"
                data-testid="proxy-search"
              />
            </span>
          </label>
        </div>
        <div className="flex flex-wrap gap-2" data-testid="proxy-status-filter">
          {["all", "not_in", "checked_in", "checked_out"].map((key) => (
            <button
              key={key}
              type="button"
              onClick={() => setStatus(key)}
              data-testid={`proxy-filter-${key}`}
              className={`min-h-11 px-3 text-xs border ${status === key ? "bg-foreground text-background border-foreground" : "border-border hover:bg-secondary"}`}
            >
              {t(`proxy.status.${key}`)}
            </button>
          ))}
        </div>
        {branches.length > 1 && (
          <select
            value={branch}
            onChange={(e) => setBranch(e.target.value)}
            className="w-full sm:w-56 min-h-11 bg-background border border-border px-3 py-2 text-sm"
            data-testid="proxy-branch-filter"
          >
            <option value="all">{t("proxy.allBranches")}</option>
            {branches.map((name) => <option key={name} value={name}>{name}</option>)}
          </select>
        )}
      </div>

      <div className="border border-border bg-card divide-y divide-border" data-testid="proxy-staff-list">
        {loading && <div className="p-4 text-sm text-muted-foreground">{t("common.loading")}</div>}
        {!loading && visible.map((row) => (
          <button
            key={row.user_id}
            type="button"
            onClick={() => pick(row)}
            data-testid={`proxy-staff-${row.user_id}`}
            className={`w-full text-left p-4 min-h-11 hover:bg-secondary/50 ${selected?.user_id === row.user_id ? "bg-secondary" : ""}`}
          >
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="font-medium break-words">{row.name}</div>
                <div className="text-xs text-muted-foreground break-all">{row.email}</div>
                <div className="text-[11px] text-muted-foreground mt-1">{row.site || t("proxy.noBranch")}{row.department ? ` · ${row.department}` : ""}</div>
              </div>
              <span className={`shrink-0 text-[10px] uppercase tracking-wide px-2 py-1 ${STATUS_CLASS[row.status] || STATUS_CLASS.not_in}`}>
                {t(`proxy.status.${row.status}`)}
              </span>
            </div>
            {(row.check_in || row.proxy_marked) && (
              <div className="mt-2 flex flex-wrap items-center gap-2 text-xs font-mono text-muted-foreground">
                {row.check_in && <span className="inline-flex items-center gap-1"><SignIn size={12}/> {fmtTime(row.check_in)}</span>}
                {row.check_out && <span className="inline-flex items-center gap-1"><SignOut size={12}/> {fmtTime(row.check_out)}</span>}
                <ProxyBadge record={row}/>
              </div>
            )}
          </button>
        ))}
        {!loading && visible.length === 0 && <div className="empty-state">{t("proxy.empty")}</div>}
      </div>

      {selected && (
        <div ref={formRef} className="border border-border bg-card p-4 space-y-3" data-testid="proxy-mark-form">
          <div>
            <div className="label-overline">{t("proxy.markFor")}</div>
            <div className="font-medium break-words">{selected.name}</div>
            <div className="text-xs text-muted-foreground">{t(`proxy.status.${selected.status}`)}</div>
          </div>
          {selected.status === "checked_in" && (
            <p className="text-xs text-muted-foreground" data-testid="proxy-keep-checkin">{t("proxy.keepCheckIn")}</p>
          )}
          <div className="grid grid-cols-3 gap-2" data-testid="proxy-action">
            {["check_in", "check_out", "both"].map((key) => (
              <button
                key={key}
                type="button"
                onClick={() => setAction(key)}
                data-testid={`proxy-action-${key}`}
                className={`min-h-11 px-2 text-xs border ${action === key ? "bg-foreground text-background border-foreground" : "border-border"}`}
              >
                {t(`proxy.action.${key}`)}
              </button>
            ))}
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {action !== "check_out" && (
              <label className="text-xs text-muted-foreground">
                {t("proxy.checkIn")}
                <input type="time" value={checkIn} onChange={(e) => setCheckIn(e.target.value)}
                  className="mt-1 w-full min-h-11 bg-background border border-border px-3 py-2 text-sm font-mono" data-testid="proxy-check-in"/>
              </label>
            )}
            {action !== "check_in" && (
              <label className="text-xs text-muted-foreground">
                {t("proxy.checkOut")}
                <input type="time" value={checkOut} onChange={(e) => setCheckOut(e.target.value)}
                  className="mt-1 w-full min-h-11 bg-background border border-border px-3 py-2 text-sm font-mono" data-testid="proxy-check-out"/>
              </label>
            )}
          </div>
          <div className="flex flex-wrap gap-2" data-testid="proxy-reason">
            {PROXY_REASONS.map((key) => (
              <button
                key={key}
                type="button"
                onClick={() => setReason(key)}
                data-testid={`proxy-reason-${key}`}
                className={`min-h-11 px-3 text-xs border ${reason === key ? "bg-foreground text-background border-foreground" : "border-border"}`}
              >
                {t(reasonKey(key))}
              </button>
            ))}
          </div>
          <label className="text-xs text-muted-foreground block">
            {t("proxy.note")}
            <input
              value={note}
              onChange={(e) => setNote(e.target.value)}
              maxLength={200}
              placeholder={t("proxy.notePh")}
              className="mt-1 w-full min-h-11 bg-background border border-border px-3 py-2 text-sm"
              data-testid="proxy-note"
            />
          </label>
          <div className="flex flex-col sm:flex-row gap-2">
            <button
              type="button"
              onClick={submit}
              disabled={busy}
              data-testid="proxy-submit"
              className="flex-1 min-h-11 bg-foreground text-background px-4 py-2 text-sm disabled:opacity-50"
            >
              {busy ? t("proxy.saving") : t("proxy.save")}
            </button>
            <button type="button" onClick={() => setSelected(null)} className="min-h-11 border border-border px-4 py-2 text-sm" data-testid="proxy-cancel">
              {t("common.cancel")}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
