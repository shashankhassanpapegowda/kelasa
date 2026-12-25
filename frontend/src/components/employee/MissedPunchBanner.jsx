import { useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { useI18n } from "@/lib/i18n";
import { canRequestCorrection, missedPunchVisible } from "@/lib/employeeHub.mjs";
import { WarningCircle, X } from "@phosphor-icons/react";

const STATUS_STYLE = {
  pending: "bg-yellow-400 text-black",
  approved: "bg-ok text-black",
  rejected: "bg-danger text-white",
};

export default function MissedPunchBanner({ missed, onChanged }) {
  const { t, locale } = useI18n();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState(null);

  if (!missedPunchVisible(missed)) return null;

  const startForm = () => {
    setForm({
      check_in: missed.check_in || "09:00",
      check_out: missed.check_out || "18:00",
      reason: missed.reason || t("hub.missedReason"),
    });
    setOpen(true);
  };

  const submit = async () => {
    if (!form) return;
    setBusy(true);
    try {
      await api.post("/regularizations", { date: missed.date, ...form });
      toast.success(t("day.sent"));
      setOpen(false);
      onChanged?.();
    } catch (e) {
      toast.error(e?.response?.data?.detail || t("day.sendFail"));
    } finally {
      setBusy(false);
    }
  };

  const dayLabel = new Date(`${missed.date}T00:00:00`).toLocaleDateString(locale, {
    weekday: "short", day: "2-digit", month: "short",
  });

  return (
    <section className="mt-6 border border-danger/40 bg-danger/5 p-4" data-testid="missed-punch-banner">
      <div className="flex items-start gap-3">
        <WarningCircle size={18} weight="bold" className="text-danger mt-0.5 shrink-0"/>
        <div className="min-w-0 flex-1">
          <div className="text-sm font-medium">{t("hub.missedTitle")}</div>
          <p className="text-sm text-muted-foreground mt-0.5">
            {missed.status === "pending" ? t("hub.missedPending", { date: dayLabel }) : t("hub.missedBody", { date: dayLabel })}
          </p>
          {missed.status && (
            <div className="mt-2 flex items-center gap-2 flex-wrap">
              <span className={`text-[10px] font-medium px-1.5 py-0.5 ${STATUS_STYLE[missed.status] || ""}`} data-testid="missed-punch-status">
                {t(`status.${missed.status}`)}
              </span>
              {missed.manager_note && <span className="text-xs text-muted-foreground">“{missed.manager_note}”</span>}
            </div>
          )}
          {canRequestCorrection(missed) && !open && (
            <button type="button" onClick={startForm} data-testid="missed-punch-request"
              className="mt-3 bg-foreground text-background px-4 py-2 text-sm font-medium hover:bg-primary">
              {t("hub.missedCta")}
            </button>
          )}
        </div>
      </div>
      {open && form && (
        <div className="mt-4 border border-border bg-card p-4 space-y-3" data-testid="missed-punch-form">
          <div className="flex items-center justify-between">
            <span className="label-overline">{t("day.requestTitle")}</span>
            <button type="button" onClick={() => setOpen(false)} className="p-1 hover:bg-secondary" data-testid="missed-punch-cancel">
              <X size={14}/>
            </button>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <label className="text-xs text-muted-foreground">{t("day.correctIn")}
              <input type="time" value={form.check_in} onChange={(e) => setForm({ ...form, check_in: e.target.value })}
                className="mt-1 w-full bg-background border border-border px-3 py-2 text-sm font-mono" data-testid="missed-punch-in"/>
            </label>
            <label className="text-xs text-muted-foreground">{t("day.correctOut")}
              <input type="time" value={form.check_out} onChange={(e) => setForm({ ...form, check_out: e.target.value })}
                className="mt-1 w-full bg-background border border-border px-3 py-2 text-sm font-mono" data-testid="missed-punch-out"/>
            </label>
          </div>
          <textarea rows={2} value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })}
            className="w-full bg-background border border-border px-3 py-2 text-sm" data-testid="missed-punch-reason"/>
          <button type="button" onClick={submit} disabled={busy} data-testid="missed-punch-submit"
            className="w-full bg-foreground text-background py-2.5 text-sm hover:bg-primary disabled:opacity-50">
            {busy ? t("day.sending") : t("hub.missedSend")}
          </button>
        </div>
      )}
    </section>
  );
}
