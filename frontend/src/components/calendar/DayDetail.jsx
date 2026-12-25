import { useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { fmtTime, fmtDuration } from "@/lib/format";
import { STATUS } from "./CalendarGrid";
import { dayHasSelfies, dayPhotoShots } from "./dayPhotos.mjs";
import { FaceVerifiedBadge } from "@/components/FaceVerified";
import { faceProof } from "@/lib/punchPhoto.mjs";
import { Camera, Coffee, SignIn, SignOut, Warning, PencilSimple, X } from "@phosphor-icons/react";
import { useI18n } from "@/lib/i18n";
import { VisitList } from "@/components/VisitLog";
import ProxyBadge from "@/components/ProxyBadge";

const hhmm = (iso) => (iso ? new Date(iso).toTimeString().slice(0, 5) : "");

const shotLabel = (shot, t) => {
  if (shot.kind === "punch_in") return t("photo.punchIn");
  if (shot.kind === "punch_out") return t("photo.punchOut");
  if (shot.kind === "break_start") return shot.breakIndex ? t("photo.breakNStart", { n: shot.breakIndex }) : t("photo.breakStart");
  if (shot.kind === "break_resume") return shot.breakIndex ? t("photo.breakNResume", { n: shot.breakIndex }) : t("photo.breakResume");
  return shot.label;
};

const shotNote = (shot, t) => {
  if (!shot?.note) return "";
  if (shot.note === "Photo deleted after retention period") return t("photo.purged");
  if (shot.note === "Still on break") return t("photo.stillOnBreak");
  if (shot.note === "Closed automatically — no resume selfie") return t("photo.closedNoResume");
  if (shot.note === "No resume selfie") return t("photo.noResume");
  if (shot.note === "No photo") return t("photo.noPhoto");
  if (shot.note === "Not checked out") return t("photo.notOut");
  return shot.note;
};

const shotPlace = (place, t) => (place === "Location not recorded" ? t("photo.noLocation") : place);

export { shotLabel, shotNote, shotPlace };

const CorrectionForm = ({ day, onDone, onCancel }) => {
  const { t } = useI18n();
  const s = day.sessions[0];
  const [f, setF] = useState({ check_in: hhmm(s?.check_in) || "09:00", check_out: (s?.check_out && !s.auto_closed && hhmm(s.check_out)) || "18:00", reason: "" });
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    setBusy(true);
    try {
      await api.post("/regularizations", { date: day.date, ...f });
      toast.success(t("day.sent"));
      onDone();
    } catch (e) { toast.error(e?.response?.data?.detail || t("day.sendFail")); }
    finally { setBusy(false); }
  };
  const input = "w-full bg-background border border-border px-3 py-2 text-sm";
  return (
    <div className="border border-border p-4 space-y-3 bg-secondary/40" data-testid="correction-form">
      <div className="flex items-center justify-between">
        <span className="label-overline">{t("day.requestTitle")}</span>
        <button onClick={onCancel} className="p-1 hover:bg-secondary" data-testid="correction-form-cancel"><X size={14}/></button>
      </div>
      <div className="grid grid-cols-2 gap-3">
        <label className="text-xs text-muted-foreground">{t("day.correctIn")}
          <input type="time" value={f.check_in} onChange={e => setF({ ...f, check_in: e.target.value })} className={`${input} font-mono mt-1`} data-testid="correction-in"/>
        </label>
        <label className="text-xs text-muted-foreground">{t("day.correctOut")}
          <input type="time" value={f.check_out} onChange={e => setF({ ...f, check_out: e.target.value })} className={`${input} font-mono mt-1`} data-testid="correction-out"/>
        </label>
      </div>
      <textarea rows={2} value={f.reason} onChange={e => setF({ ...f, reason: e.target.value })} placeholder={t("day.reasonPh")}
        className={input} data-testid="correction-reason"/>
      <button onClick={submit} disabled={busy} data-testid="correction-submit"
        className="w-full bg-foreground text-background py-2.5 text-sm hover:bg-primary transition-colors disabled:opacity-50">
        {busy ? t("day.sending") : t("day.sendManager")}
      </button>
    </div>
  );
};

const FaceLine = ({ proof }) => (
  proof.verified ? <FaceVerifiedBadge matchPercent={proof.matchPercent} liveness={proof.liveness}/> : null
);

const Session = ({ s }) => {
  const { t } = useI18n();
  const punchIn = faceProof(s, "check_in");
  const punchOut = faceProof(s, "check_out");
  return (
  <div className="border border-border p-3 space-y-2" data-testid={`day-session-${s.record_id}`}>
    <div className="flex items-center justify-between text-sm">
      <span className="inline-flex items-center gap-1.5"><SignIn size={14} className="text-[#16A34A]"/> <span className="font-mono">{fmtTime(s.check_in)}</span></span>
      <span className="text-muted-foreground">→</span>
      <span className="inline-flex items-center gap-1.5"><SignOut size={14} className="text-[#DC2626]"/> <span className="font-mono">{s.check_out ? fmtTime(s.check_out) : t("day.onDuty")}</span></span>
      <span className="font-mono font-semibold">{fmtDuration(s.net_work_minutes || 0, t)}</span>
    </div>
    {(punchIn.verified || punchOut.verified) && (
      <div className="flex flex-wrap gap-2" data-testid={`day-face-${s.record_id}`}>
        {punchIn.verified && <FaceLine proof={punchIn}/>}
        {punchOut.verified && <FaceLine proof={punchOut}/>}
      </div>
    )}
    <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted-foreground">
      {s.check_in_branch && <span>{t("day.at", { place: s.check_in_branch })}</span>}
      {(s.late_by_minutes || 0) > 0 && <span className="text-[#C2410C]">{t("day.late", { mins: s.late_by_minutes })}</span>}
      {(s.early_by_minutes || 0) > 0 && <span className="text-[#B45309]">{t("day.early", { mins: s.early_by_minutes })}</span>}
      {(s.total_break_minutes || 0) > 0 && <span className="inline-flex items-center gap-1"><Coffee size={12}/> {t("day.break", { mins: s.total_break_minutes })}{s.over_break ? ` ${t("day.overBreak")}` : ""}</span>}
      {s.regularized && <span className="text-[#1D4ED8]">{t("day.corrected")}</span>}
      <ProxyBadge record={s}/>
      {(s.offline_synced || s.check_out_offline_synced) && <span className="text-[#5B21B6]">{t("day.offline")}</span>}
      {s.auto_closed && !s.regularized && <span className="text-[#A16207] inline-flex items-center gap-1"><Warning size={12} weight="fill"/> {t("day.missed")}</span>}
    </div>
    {(s.breaks || []).length > 0 && (
      <div className="text-[11px] font-mono text-muted-foreground" data-testid={`day-breaks-${s.record_id}`}>
        {s.breaks.map((b, i) => {
          const started = faceProof(b, "start");
          const resumed = faceProof(b, "end");
          return (
            <span key={b.break_id || i} className="mr-3 inline-flex items-center gap-1">
              {t("day.breakSpan", { start: fmtTime(b.start), end: b.end ? fmtTime(b.end) : "…" })}
              {started.verified && <FaceLine proof={started}/>}
              {resumed.verified && <FaceLine proof={resumed}/>}
            </span>
          );
        })}
      </div>
    )}
  </div>
  );
};

export const DayDetail = ({ day, today, onChanged, onOpenPhotos }) => {
  const { t, locale } = useI18n();
  const [form, setForm] = useState(false);
  if (!day) return null;
  const st = STATUS[day.status] || STATUS.future;
  const shots = dayPhotoShots(day);
  const showPhotos = dayHasSelfies(day);
  const ageDays = today && day.date ? Math.round((new Date(`${today}T00:00:00`) - new Date(`${day.date}T00:00:00`)) / 86400000) : 0;
  const tooOld = ageDays > 7;
  const canCorrect = day.date <= today && !tooOld && !["holiday", "weekly_off", "leave", "future", "not_joined"].includes(day.status) && day.regularization?.status !== "pending";
  const label = new Date(`${day.date}T00:00:00`).toLocaleDateString(locale, { weekday: "long", day: "numeric", month: "long" });
  return (
    <div className="space-y-3" data-testid="day-detail">
      <div className="flex items-center justify-between gap-2">
        <div>
          <div className="font-semibold">{label}</div>
          <div className="text-xs text-muted-foreground">{day.holiday || (day.leave ? `${(!day.leave.leave_type || day.leave.leave_type === "Leave") ? t("day.leaveFallback") : day.leave.leave_type}${day.leave.half_day ? ` (${t("day.halfDay")})` : ""}` : "")}</div>
        </div>
        <span className={`text-xs px-2 py-1 rounded ${st.cell}`} data-testid="day-status">{t(`status.${day.status}`)}</span>
      </div>
      {day.timing && (
        <div className="text-sm font-mono" data-testid="day-timing">
          {day.timing.off || !day.timing.working
            ? t("day.timingOff")
            : `${t("day.timing", { start: day.timing.start, end: day.timing.end })}${day.timing.break_minutes != null ? ` · ${t("day.break", { mins: day.timing.break_minutes })}` : ""}`}
        </div>
      )}
      {day.sessions.length ? day.sessions.map(s => <Session key={s.record_id} s={s}/>)
        : <div className="text-sm text-muted-foreground border border-dashed border-border p-4 text-center">{t("day.noPunches")}</div>}
      {(day.visits || []).length > 0 && (
        <div data-testid="day-visits">
          <div className="text-xs label-overline mb-1">{t("visit.day")}</div>
          <VisitList visits={day.visits}/>
        </div>
      )}
      {showPhotos && (
        <div className="space-y-2" data-testid="day-photo-triggers">
          <button type="button" onClick={() => onOpenPhotos?.(0)} data-testid="day-photos-open"
            className="w-full min-h-11 border border-border py-2 text-sm inline-flex items-center justify-center gap-2 hover:bg-secondary">
            <Camera size={16} weight="bold"/> {t("day.viewSelfies")}
          </button>
          <div className="flex gap-2 overflow-x-auto pb-1">
            {shots.map((s) => (
              <button key={s.id} type="button" onClick={() => onOpenPhotos?.(s.index)} data-testid={`day-photo-open-${s.index}`}
                className="shrink-0 min-h-11 px-3 border border-border text-xs inline-flex items-center gap-1.5 hover:bg-secondary">
                <Camera size={14} weight="bold"/> {shotLabel(s, t)}
              </button>
            ))}
          </div>
        </div>
      )}
      {day.sessions.length > 0 && <div className="text-sm flex justify-between"><span className="text-muted-foreground">{t("day.total")}</span><span className="font-mono font-semibold" data-testid="day-total">{fmtDuration(day.net_work_minutes, t)}</span></div>}
      {day.regularization && (
        <div className="text-xs border border-border p-2" data-testid="day-correction-status">
          {t("day.correction")} {day.regularization.check_in}–{day.regularization.check_out}: <b>{t(`status.${day.regularization.status}`)}</b>
          {day.regularization.decided_by_name && <span className="text-muted-foreground"> — {t("day.decidedBy", { name: day.regularization.decided_by_name })}</span>}
          {day.regularization.manager_note && <span className="text-muted-foreground"> — “{day.regularization.manager_note}”</span>}
        </div>
      )}
      {tooOld && day.date <= today && (
        <p className="text-xs text-muted-foreground" data-testid="correction-window">{t("day.tooOld")}</p>
      )}
      {form ? <CorrectionForm day={day} onCancel={() => setForm(false)} onDone={() => { setForm(false); onChanged(); }}/>
        : canCorrect && (
          <button onClick={() => setForm(true)} data-testid="request-correction-btn"
            className="w-full border border-border py-2.5 text-sm inline-flex items-center justify-center gap-2 hover:bg-secondary transition-colors">
            <PencilSimple size={14} weight="bold"/> {t("day.request")}
          </button>
        )}
    </div>
  );
};
