import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { pushSupported, isIOS, isStandalone, currentSubscription, enablePush, disablePush, updateDevice } from "@/lib/push";
import { DeviceMobile, BellSimpleRinging, BellSimpleSlash, PaperPlaneTilt, SpeakerHigh, SpeakerSlash } from "@phosphor-icons/react";
import { useI18n } from "@/lib/i18n";

const COPY = {
  admin: {
    title: "Phone alerts",
    off: "Get a notification on this phone when someone leaves a branch area — even when the console is closed.",
    on: "This device gets leaving-area alerts and each repeat while they stay outside.",
  },
  employee: {
    title: "Phone notifications",
    off: "Get a notification on this phone when leave is decided, a payslip is ready, or a new announcement is posted.",
    on: "Choose below what this phone should be notified about.",
  },
};

export default function PhoneAlertsCard({ audience = "admin", refreshKey = 0 }) {
  const { t } = useI18n();
  const [state, setState] = useState("loading");
  const [devices, setDevices] = useState(0);
  const [silent, setSilent] = useState(false);
  const [prefs, setPrefs] = useState({
    leave_updates: true, announcements: true, celebrations: true, reminders: true,
    payslips: true, bank_updates: true, attendance_corrections: true, messages: true,
  });
  const [busy, setBusy] = useState(false);
  const copy = audience === "employee"
    ? { title: t("phone.title"), off: t("phone.off"), on: t("phone.on") }
    : { title: t("phone.adminTitle"), off: COPY.admin.off, on: COPY.admin.on };

  const refresh = async () => {
    if (!pushSupported()) return setState(isIOS() && !isStandalone() ? "ios-install" : "unsupported");
    if (Notification.permission === "denied") return setState("denied");
    const sub = await currentSubscription();
    try {
      const { data } = await api.get("/push/status", { params: { endpoint: sub?.endpoint } });
      setDevices(data.devices);
      setSilent(!!data.silent);
      setPrefs({
        leave_updates: data.leave_updates !== false,
        announcements: data.announcements !== false,
        celebrations: data.celebrations !== false,
        reminders: data.reminders !== false,
        payslips: data.payslips !== false,
        bank_updates: data.bank_updates !== false,
        attendance_corrections: data.attendance_corrections !== false,
        messages: data.messages !== false,
      });
      setState(sub && data.this_device ? "on" : "off");
    } catch { setState(sub ? "on" : "off"); }
  };
  useEffect(() => { refresh(); }, [refreshKey]);

  const run = (fn, ok) => async () => {
    setBusy(true);
    try { await fn(); if (ok) toast.success(ok); await refresh(); }
    catch (e) { toast.error(e?.response?.data?.detail || e?.message || "Something went wrong"); await refresh(); }
    finally { setBusy(false); }
  };
  const test = run(async () => {
    const { data } = await api.post("/push/test");
    if (!data.sent) throw new Error(t("phone.testFail"));
    toast.success(t("phone.testSent", { count: data.sent }));
  });
  const toggleSound = run(() => updateDevice({ silent: !silent }), silent ? "Sound on for this phone" : "Silent on this phone");
  const togglePref = (key, label) => run(() => updateDevice({ [key]: !prefs[key] }), `${label} ${prefs[key] ? "off" : "on"}`);
  const personal = [["payslips", t("phone.payslips")], ["bank_updates", t("phone.bank")], ["attendance_corrections", t("phone.corrections")]];
  const switches = audience === "employee"
    ? [["leave_updates", t("phone.leave")], ...personal, ["reminders", t("phone.reminders")], ["announcements", t("phone.announcements")], ["celebrations", t("phone.celebrations")], ["messages", t("phone.messages")]]
    : [...personal, ["announcements", t("phone.announcements")], ["celebrations", t("phone.celebrations")], ["messages", t("phone.messages")]];

  const text = {
    loading: t("phone.checking"),
    unsupported: t("phone.unsupported"),
    "ios-install": t("phone.ios"),
    denied: t("phone.denied"),
    off: copy.off,
    on: copy.on,
  }[state];

  const btn = "border border-border px-3 py-1.5 text-sm inline-flex items-center gap-1.5 hover:border-foreground disabled:opacity-50";

  return (
    <div id="phone-notifications" className="border border-border bg-card p-4 flex items-center justify-between gap-4 flex-wrap" data-testid="phone-alerts-card">
      <div className="flex items-start gap-3 min-w-0">
        <DeviceMobile size={18} weight="bold" className={state === "on" ? "text-[#00A86B] mt-0.5" : "text-primary mt-0.5"}/>
        <div className="min-w-0">
          <div className="text-sm font-medium flex items-center gap-2 flex-wrap">
            {copy.title}
            <span className={`text-[9px] font-mono uppercase tracking-wider px-1.5 py-0.5 ${state === "on" ? "bg-[#00A86B] text-white" : "bg-secondary text-muted-foreground"}`} data-testid="phone-alerts-status">
              {state === "on" ? t("common.on") : t("common.off")}
            </span>
            {state === "on" && (
              <span className="text-[9px] font-mono uppercase tracking-wider px-1.5 py-0.5 border border-border" data-testid="phone-alerts-sound-status">
                {silent ? t("phone.silent") : t("phone.sound")}
              </span>
            )}
            {devices > 0 && <span className="text-[10px] font-mono text-muted-foreground" data-testid="phone-alerts-devices">{t("phone.devices", { count: devices })}</span>}
          </div>
          <div className="text-xs text-muted-foreground max-w-xl">{text}</div>
          {state === "on" && (
            <div className="mt-2 flex flex-wrap gap-2" data-testid="phone-alerts-switches">
              {switches.map(([key, label]) => (
                <button key={key} onClick={togglePref(key, label)} disabled={busy} data-testid={`phone-pref-${key}`}
                  className={`text-[11px] px-2 py-1 border inline-flex items-center gap-1.5 transition-colors disabled:opacity-50 ${prefs[key] ? "border-[#00A86B] text-[#00A86B]" : "border-border text-muted-foreground line-through"}`}>
                  <span className={`w-1.5 h-1.5 ${prefs[key] ? "bg-[#00A86B]" : "bg-muted-foreground"}`}/>
                  {label} · {prefs[key] ? "ON" : "OFF"}
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
      <div className="flex items-center gap-2 flex-wrap">
        {state === "off" && (
          <button onClick={run(enablePush, t("phone.enabled"))} disabled={busy} data-testid="phone-alerts-enable"
            className="bg-foreground text-background px-3 py-1.5 text-sm inline-flex items-center gap-1.5 hover:bg-primary transition-colors disabled:opacity-50">
            <BellSimpleRinging size={14} weight="bold"/> {t("phone.enable")}
          </button>
        )}
        {state === "on" && (
          <>
            <button onClick={toggleSound} disabled={busy} className={btn} data-testid="phone-alerts-sound-toggle">
              {silent ? <SpeakerSlash size={14} weight="bold"/> : <SpeakerHigh size={14} weight="bold"/>}
              {silent ? t("phone.silent") : t("phone.sound")}
            </button>
            <button onClick={test} disabled={busy} className={btn} data-testid="phone-alerts-test">
              <PaperPlaneTilt size={14} weight="bold"/> {t("phone.test")}
            </button>
            <button onClick={run(disablePush, t("phone.disabled"))} disabled={busy} data-testid="phone-alerts-disable"
              className={`${btn} hover:border-[#FF3B30] hover:text-[#FF3B30]`}>
              <BellSimpleSlash size={14} weight="bold"/> {t("phone.disable")}
            </button>
          </>
        )}
      </div>
    </div>
  );
}
