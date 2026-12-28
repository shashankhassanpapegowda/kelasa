import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { useAuth } from "@/lib/auth";
import AppHeader from "@/components/AppHeader";
import AuthPhoto from "@/components/AuthPhoto";
import ProfileNudge from "@/components/ProfileNudge";
import CelebrationBanner from "@/components/CelebrationBanner";
import { Camera, Trash, Bank, IdentificationCard, CalendarHeart, Clock, CheckCircle, XCircle, AddressBook, Scan } from "@phosphor-icons/react";
import SelfieCapture from "@/components/SelfieCapture";
import { Switch } from "@/components/ui/switch";
import PhoneAlertsCard from "@/components/admin/PhoneAlertsCard";
import LanguageToggle from "@/components/LanguageToggle";
import { useI18n } from "@/lib/i18n";
import { maskAccount } from "@/lib/format";
import DocumentVault from "@/components/DocumentVault";

const inputCls = "w-full bg-background border border-border px-3 py-2 text-sm";
const maxDate = new Date().toLocaleDateString("en-CA");

export const Field = ({ label, children, hint }) => (
  <div>
    <label className="label-overline mb-1.5 block">{label}</label>
    {children}
    {hint && <div className="text-xs text-muted-foreground mt-1">{hint}</div>}
  </div>
);

export const Section = ({ icon: Icon, title, children, testid, right }) => (
  <div className="border border-border bg-card" data-testid={testid}>
    <div className="p-4 border-b border-border flex items-center justify-between gap-2">
      <div className="flex items-center gap-2"><Icon size={16} weight="bold" className="text-primary"/><span className="label-overline">{title}</span></div>
      {right}
    </div>
    <div className="p-4 space-y-4">{children}</div>
  </div>
);

const resizeToJpeg = (file) => new Promise((resolve, reject) => {
  const img = new Image();
  img.onload = () => {
    const side = Math.min(img.width, img.height);
    const c = document.createElement("canvas");
    c.width = c.height = 512;
    c.getContext("2d").drawImage(img, (img.width - side) / 2, (img.height - side) / 2, side, side, 0, 0, 512, 512);
    URL.revokeObjectURL(img.src);
    resolve(c.toDataURL("image/jpeg", 0.85));
  };
  img.onerror = () => reject(new Error("Could not read that image"));
  img.src = URL.createObjectURL(file);
});

export default function ProfilePage() {
  const { user, setUser } = useAuth();
  const { t } = useI18n();
  const [p, setP] = useState(null);
  const load = () => api.get("/profile/me").then(r => setP(r.data)).catch(() => toast.error(t("profile.loadFail")));
  useEffect(() => { load(); }, []);
  useEffect(() => {
    if (window.location.hash !== "#phone-notifications") return;
    document.getElementById("phone-notifications")?.scrollIntoView({ block: "start" });
  }, []);

  return (
    <div className="min-h-screen bg-background">
      <AppHeader/>
      <main className="max-w-[1100px] mx-auto px-4 sm:px-6 lg:px-8 py-8" data-testid="profile-page">
        <div className="label-overline">{t("profile.overline")}</div>
        <h1 className="page-title">{t("profile.title")}</h1>
        <div className="mt-4 border border-border bg-card p-4 flex items-center justify-between gap-3 flex-wrap" data-testid="profile-language">
          <div className="min-w-0">
            <div className="text-sm font-medium">{t("profile.language")}</div>
            <p className="text-xs text-muted-foreground mt-1 max-w-md">{t("profile.languageHelp")}</p>
          </div>
          <LanguageToggle/>
        </div>
        <CelebrationBanner/>
        <ProfileNudge profile={p} compact/>
        <div className="mt-6">
          <PhoneAlertsCard audience={user?.role === "admin" || user?.role === "sub_admin" ? "admin" : "employee"}/>
        </div>
        {!p ? <div className="mt-8 text-sm text-muted-foreground">{t("common.loading")}</div> : (
          <div className="mt-8 grid lg:grid-cols-2 gap-6 items-start">
            <AvatarSection p={p} onChange={(path) => { setP({ ...p, avatar_path: path }); setUser({ ...user, avatar_path: path }); }}/>
            <FaceEnrollSection p={p} onEnrolled={(path) => {
              const next = { face_enrolled: true, face_needs_reenroll: false, face_photo_path: path };
              setP({ ...p, ...next });
              setUser({ ...user, ...next });
            }}/>
            <DirectorySection p={p} onSaved={setP}/>
            <DatesSection p={p} onSaved={setP}/>
            <StatutorySection key={`${p.esi_not_applicable ? "na" : "esi"}-${p.epf_not_applicable ? "na" : "epf"}`} p={p} onSaved={setP}/>
            <BankSection p={p} reload={load}/>
            <div className="lg:col-span-2"><DocumentVault/></div>
          </div>
        )}
      </main>
    </div>
  );
}

function AvatarSection({ p, onChange }) {
  const { t } = useI18n();
  const ref = useRef(null);
  const [busy, setBusy] = useState(false);
  const pick = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    if (!file.type.startsWith("image/")) return toast.error(t("profile.chooseImage"));
    setBusy(true);
    try {
      const image_b64 = await resizeToJpeg(file);
      const { data } = await api.post("/profile/me/avatar", { image_b64 });
      onChange(data.avatar_path);
      toast.success(t("profile.photoUpdated"));
    } catch (err) { toast.error(err?.response?.data?.detail || err.message || t("profile.uploadFail")); }
    finally { setBusy(false); }
  };
  const remove = async () => {
    try { await api.delete("/profile/me/avatar"); onChange(null); toast.success(t("profile.photoRemoved")); }
    catch { toast.error(t("profile.removeFail")); }
  };
  return (
    <Section icon={Camera} title={t("profile.photo")} testid="profile-avatar-section">
      <div className="flex items-center gap-5">
        <AuthPhoto key={p.avatar_path || "none"} path={p.avatar_path} title={p.name} caption={t("profile.photo")} className="w-24 h-24 rounded-full object-cover border border-border"
          fallback={<div className="w-24 h-24 rounded-full bg-secondary grid place-items-center text-3xl font-semibold">{p.name?.[0]}</div>}/>
        <div className="space-y-2">
          <div className="text-sm font-medium" data-testid="profile-name">{p.name}</div>
          <div className="text-xs text-muted-foreground">{p.email}{p.site ? ` · ${p.site}` : ""}</div>
          <div className="flex gap-2">
            <input ref={ref} type="file" accept="image/*" className="hidden" onChange={pick} data-testid="profile-avatar-input"/>
            <button onClick={() => ref.current?.click()} disabled={busy} data-testid="profile-avatar-upload"
              className="bg-foreground text-background px-3 py-1.5 text-sm hover:bg-primary transition-colors disabled:opacity-50">
              {busy ? t("profile.uploading") : p.avatar_path ? t("profile.changePhoto") : t("profile.uploadPhoto")}
            </button>
            {p.avatar_path && (
              <button onClick={remove} className="border border-border px-2 py-1.5 hover:text-danger" data-testid="profile-avatar-remove"><Trash size={14} weight="bold"/></button>
            )}
          </div>
        </div>
      </div>
    </Section>
  );
}

function FaceEnrollSection({ p, onEnrolled }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const save = async ({ image_b64 }) => {
    setBusy(true);
    try {
      const { data } = await api.post("/profile/me/face-enroll", { image_b64 });
      onEnrolled(data.face_photo_path);
      setOpen(false);
      toast.success(t("face.enrollDone"));
    } catch (err) {
      toast.error(err?.response?.data?.detail || t("face.enrollFail"));
      throw err;
    } finally {
      setBusy(false);
    }
  };
  return (
    <Section icon={Scan} title={t("face.enrollTitle")} testid="profile-face-enroll">
      <p className="text-sm text-muted-foreground">{p.face_enrolled ? t("face.enrolled") : t("face.enrollHelp")}</p>
      <div className="flex items-center gap-4">
        {p.face_photo_path && (
          <AuthPhoto path={p.face_photo_path} title={p.name} caption={t("face.enrollTitle")} className="w-16 h-16 object-cover border border-border" fallback={<div className="w-16 h-16 bg-secondary"/>}/>
        )}
        <button type="button" onClick={() => setOpen(true)} disabled={busy} data-testid="profile-face-enroll-btn"
          className="bg-foreground text-background px-3 py-2 text-sm hover:bg-primary disabled:opacity-50">
          {p.face_enrolled ? t("face.reenroll") : t("face.enroll")}
        </button>
      </div>
      <SelfieCapture open={open} title={t("face.enrollTitle")} subtitle={t("face.enrollHelp")} cta={t("face.enroll")}
        onClose={() => setOpen(false)} onCapture={save}/>
    </Section>
  );
}

function DirectorySection({ p, onSaved }) {
  const { t } = useI18n();
  const toggle = async (flag, on) => {
    try {
      const { data } = await api.patch("/profile/me/directory", { [flag]: on });
      onSaved(data);
      toast.success(on ? t("profile.shown") : t("profile.hidden"));
    } catch (err) {
      toast.error(err?.response?.data?.detail || t("profile.couldNotSave"));
    }
  };
  return (
    <Section icon={AddressBook} title={t("profile.directory")} testid="profile-directory-section">
      <p className="text-[11px] text-muted-foreground">{t("profile.directoryHelp")}</p>
      <OptIn
        id="profile-show-phone"
        label={t("profile.showPhone")}
        value={p.phone || t("profile.notOnFile")}
        checked={!!p.directory_show_phone}
        onChange={(on) => toggle("directory_show_phone", on)}
      />
      <OptIn
        id="profile-show-email"
        label={t("profile.showEmail")}
        value={p.email || t("profile.notOnFile")}
        checked={!!p.directory_show_email}
        onChange={(on) => toggle("directory_show_email", on)}
      />
    </Section>
  );
}

function OptIn({ id, label, value, checked, onChange }) {
  return (
    <div className="flex items-center justify-between gap-3 border border-border px-3 py-3">
      <div className="min-w-0">
        <label htmlFor={id} className="text-sm font-medium">{label}</label>
        <div className="text-xs text-muted-foreground truncate mt-0.5">{value}</div>
      </div>
      <Switch id={id} checked={checked} onCheckedChange={onChange} data-testid={id}/>
    </div>
  );
}

function useSaver(fields, p, onSaved) {
  const { t } = useI18n();
  const [f, setF] = useState(() => Object.fromEntries(fields.map(k => [k, p[k] || ""])));
  const [busy, setBusy] = useState(false);
  const dirty = fields.some(k => (p[k] || "") !== f[k]);
  const save = async () => {
    setBusy(true);
    try {
      const { data } = await api.put("/profile/me", f);
      setF(Object.fromEntries(fields.map(k => [k, data[k] || ""])));
      onSaved(data); toast.success(t("common.saved"));
    }
    catch (e) { toast.error(e?.response?.data?.detail || t("profile.couldNotSave")); }
    finally { setBusy(false); }
  };
  const bind = (k) => ({ value: f[k], onChange: (e) => setF({ ...f, [k]: e.target.value }) });
  return { bind, save, busy, dirty };
}

const SaveBtn = ({ s, testid }) => {
  const { t } = useI18n();
  return (
  <button onClick={s.save} disabled={s.busy || !s.dirty} data-testid={testid}
    className="bg-foreground text-background px-4 py-2 text-sm hover:bg-primary transition-colors disabled:opacity-40">{t("common.save")}</button>
  );
};

function DatesSection({ p, onSaved }) {
  const { t } = useI18n();
  const s = useSaver(["dob", "wedding_anniversary", "date_of_joining"], p, onSaved);
  return (
    <Section icon={CalendarHeart} title={t("profile.dates")} testid="profile-dates-section">
      <div className="grid sm:grid-cols-3 gap-3">
        <Field label={t("profile.dob")}><input type="date" max={maxDate} className={inputCls} {...s.bind("dob")} data-testid="profile-dob"/></Field>
        <Field label={t("profile.wedding")}><input type="date" max={maxDate} className={inputCls} {...s.bind("wedding_anniversary")} data-testid="profile-wedding"/></Field>
        <Field label={t("profile.joining")}><input type="date" max={maxDate} className={inputCls} {...s.bind("date_of_joining")} data-testid="profile-joining"/></Field>
      </div>
      <p className="text-[11px] text-muted-foreground">{t("profile.datesHelp")}</p>
      <SaveBtn s={s} testid="profile-dates-save"/>
    </Section>
  );
}

function NotApplicable({ field, label, p, onSaved }) {
  const { t } = useI18n();
  const key = `${field}_not_applicable`;
  return (
    <label className="flex items-center gap-2 text-sm cursor-pointer" data-testid={`profile-${field}-na`}>
      <input type="checkbox" checked={!!p[key]} data-testid={`profile-${field}-na-checkbox`} className="accent-[#0047FF]"
        onChange={async (e) => {
          const on = e.target.checked;
          try { const { data } = await api.put("/profile/me", { [key]: on }); onSaved(data); toast.success(on ? t("profile.naOn", { label }) : t("profile.naOff", { label })); }
          catch (err) { toast.error(err?.response?.data?.detail || t("profile.couldNotSave")); }
        }}/>
      {t("profile.naMe", { label })}
    </label>
  );
}

function StatutorySection({ p, onSaved }) {
  const { t } = useI18n();
  const s = useSaver(["uan", "esi"], p, onSaved);
  return (
    <Section icon={IdentificationCard} title={t("profile.epfTitle")} testid="profile-statutory-section">
      <div className="grid sm:grid-cols-2 gap-3">
        <Field label={t("profile.uan")} hint={p.epf_not_applicable ? t("profile.markedNa") : t("profile.uanHint")}>
          <input inputMode="numeric" maxLength={14} disabled={!!p.epf_not_applicable} className={`${inputCls} font-mono disabled:opacity-40`} {...s.bind("uan")}
            placeholder={p.epf_not_applicable ? t("profile.notApplicable") : t("profile.uanPh")} data-testid="profile-uan"/>
        </Field>
        <Field label={t("profile.esi")} hint={p.esi_not_applicable ? t("profile.markedNa") : t("profile.esiHint")}>
          <input inputMode="numeric" maxLength={19} disabled={!!p.esi_not_applicable} className={`${inputCls} font-mono disabled:opacity-40`} {...s.bind("esi")}
            placeholder={p.esi_not_applicable ? t("profile.notApplicable") : t("profile.esiPh")} data-testid="profile-esi"/>
        </Field>
      </div>
      <NotApplicable field="epf" label="EPF" p={p} onSaved={onSaved}/>
      <NotApplicable field="esi" label="ESI" p={p} onSaved={onSaved}/>
      <p className="text-[11px] text-muted-foreground">{t("profile.statutoryHelp")}</p>
      <SaveBtn s={s} testid="profile-statutory-save"/>
    </Section>
  );
}

export const BankView = ({ bank }) => {
  const { t } = useI18n();
  return (
  <div className="grid grid-cols-2 gap-3 text-sm" data-testid="bank-current">
    <div><div className="label-overline mb-1">{t("profile.holder")}</div>{bank.account_holder}</div>
    <div><div className="label-overline mb-1">{t("profile.bankName")}</div>{bank.bank_name || "—"}</div>
    <div><div className="label-overline mb-1">{t("profile.account")}</div><span className="font-mono">{maskAccount(bank.account_number)}</span></div>
    <div><div className="label-overline mb-1">{t("profile.ifsc")}</div><span className="font-mono">{bank.ifsc}</span></div>
  </div>
  );
};

function BankSection({ p, reload }) {
  const { t } = useI18n();
  const [editing, setEditing] = useState(false);
  const [f, setF] = useState({ account_holder: p.name || "", account_number: "", confirm: "", ifsc: "", bank_name: "" });
  const [busy, setBusy] = useState(false);
  const pending = p.pending_bank;
  const last = p.last_bank_decision;

  const submit = async () => {
    if (f.account_number.replace(/\s/g, "") !== f.confirm.replace(/\s/g, "")) return toast.error(t("profile.mismatch"));
    setBusy(true);
    try {
      const { confirm, ...body } = f;
      await api.post("/profile/me/bank", body);
      toast.success(t("profile.bankSent"));
      setEditing(false); reload();
    } catch (e) { toast.error(e?.response?.data?.detail || t("profile.bankFail")); }
    finally { setBusy(false); }
  };
  const cancel = async () => {
    try { await api.delete("/profile/me/bank"); toast.success(t("profile.withdrawn")); reload(); }
    catch { toast.error(t("profile.withdrawFail")); }
  };
  const bind = (k, upper) => ({ value: f[k], onChange: (e) => setF({ ...f, [k]: upper ? e.target.value.toUpperCase() : e.target.value }) });

  return (
    <Section icon={Bank} title={t("profile.bank")} testid="profile-bank-section"
      right={!editing && !pending && (
        <button onClick={() => setEditing(true)} className="text-[10px] label-overline hover:text-primary" data-testid="bank-edit-btn">
          {p.bank ? t("profile.requestChange") : t("profile.addDetails")}
        </button>
      )}>
      {p.bank ? <BankView bank={p.bank}/> : !pending && !editing && <div className="text-sm text-muted-foreground">{t("profile.noBank")}</div>}

      {pending && (
        <div className="border border-yellow-500/50 bg-yellow-500/5 p-3 text-sm" data-testid="bank-pending">
          <div className="flex items-center gap-2 font-medium"><Clock size={14} weight="bold" className="text-yellow-600"/> {t("profile.waitingAdmin")}</div>
          <div className="text-xs text-muted-foreground mt-1 font-mono">{pending.account_holder} · ••{pending.account_number.slice(-4)} · {pending.ifsc}</div>
          <button onClick={cancel} className="mt-2 text-[10px] label-overline hover:text-danger" data-testid="bank-withdraw-btn">{t("profile.withdraw")}</button>
        </div>
      )}
      {!pending && last && ["approved", "rejected"].includes(last.status) && (
        <div className="text-xs flex items-start gap-1.5" data-testid="bank-last-decision">
          {last.status === "approved" ? <CheckCircle size={14} weight="fill" className="text-ok-ink"/> : <XCircle size={14} weight="fill" className="text-danger"/>}
          <span>{t("profile.lastChange", { last4: last.account_number.slice(-4), status: last.status, by: last.decided_by })}{last.note ? ` — "${last.note}"` : ""}</span>
        </div>
      )}

      {editing && (
        <div className="space-y-3 border-t border-border pt-4" data-testid="bank-form">
          <div className="grid sm:grid-cols-2 gap-3">
            <Field label={t("profile.holderName")}><input className={inputCls} {...bind("account_holder")} data-testid="bank-holder"/></Field>
            <Field label={t("profile.bankOptional")}><input className={inputCls} {...bind("bank_name")} data-testid="bank-name"/></Field>
            <Field label={t("profile.account")}><input inputMode="numeric" className={`${inputCls} font-mono`} {...bind("account_number")} data-testid="bank-number"/></Field>
            <Field label={t("profile.confirmAccount")}><input inputMode="numeric" className={`${inputCls} font-mono`} {...bind("confirm")} data-testid="bank-number-confirm"/></Field>
            <Field label={t("profile.ifscCode")} hint={t("profile.ifscHint")}><input maxLength={11} className={`${inputCls} font-mono`} {...bind("ifsc", true)} data-testid="bank-ifsc"/></Field>
          </div>
          <p className="text-[11px] text-muted-foreground">{t("profile.bankHelp")}</p>
          <div className="flex gap-2">
            <button onClick={submit} disabled={busy} data-testid="bank-submit-btn"
              className="bg-foreground text-background px-4 py-2 text-sm hover:bg-primary transition-colors disabled:opacity-50">{t("profile.sendApproval")}</button>
            <button onClick={() => setEditing(false)} className="border border-border px-4 py-2 text-sm hover:bg-secondary">{t("common.cancel")}</button>
          </div>
        </div>
      )}
    </Section>
  );
}
