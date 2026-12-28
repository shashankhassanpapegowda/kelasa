import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { useI18n } from "@/lib/i18n";
import AuthPhoto from "@/components/AuthPhoto";
import { Camera, MapPin, NotePencil } from "@phosphor-icons/react";

export const VISIT_PURPOSE_KEYS = [
  ["school_visit", "visit.school"],
  ["client_meeting", "visit.client"],
  ["document_delivery", "visit.delivery"],
  ["bank_errand", "visit.bank"],
  ["other", "visit.other"],
];

export function purposeLabel(visit, t) {
  if (!visit) return "";
  if (visit.purpose === "other" && visit.purpose_text) return visit.purpose_text;
  const key = VISIT_PURPOSE_KEYS.find(([id]) => id === visit.purpose)?.[1];
  return key ? t(key) : (visit.purpose_label || visit.purpose || "");
}

const fileToJpeg = (file) => new Promise((resolve, reject) => {
  const img = new Image();
  img.onload = () => {
    const max = 1280;
    const scale = Math.min(1, max / Math.max(img.width, 1));
    const c = document.createElement("canvas");
    c.width = Math.max(1, Math.round(img.width * scale));
    c.height = Math.max(1, Math.round(img.height * scale));
    c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
    URL.revokeObjectURL(img.src);
    resolve(c.toDataURL("image/jpeg", 0.82));
  };
  img.onerror = () => reject(new Error("photo"));
  img.src = URL.createObjectURL(file);
});

export function VisitList({ visits = [], onOpenPhoto }) {
  const { t, locale } = useI18n();
  if (!visits.length) return <div className="p-4 text-sm text-muted-foreground" data-testid="visit-empty">{t("visit.none")}</div>;
  return (
    <div className="divide-y divide-border" data-testid="visit-list">
      {visits.map((v) => (
        <div key={v.visit_id} className="p-3 flex gap-3" data-testid={`visit-${v.visit_id}`}>
          {v.photo_path ? (
            <button type="button" onClick={() => onOpenPhoto?.(v)} className="shrink-0" data-testid={`visit-photo-${v.visit_id}`}>
              <AuthPhoto path={v.photo_path} alt={v.place_name} title={v.place_name} expandable={!onOpenPhoto} className="w-14 h-14 object-cover border border-border" fallback={<div className="w-14 h-14 bg-secondary border border-border"/>}/>
            </button>
          ) : (
            <div className="w-14 h-14 border border-dashed border-border grid place-items-center text-muted-foreground shrink-0"><MapPin size={16}/></div>
          )}
          <div className="min-w-0 flex-1">
            <div className="text-sm font-medium truncate">{v.place_name}</div>
            {purposeLabel(v, t) && purposeLabel(v, t) !== v.place_name && !(v.quick && v.purpose === "other" && !v.purpose_text) && (
              <div className="text-xs text-muted-foreground">{purposeLabel(v, t)}</div>
            )}
            <div className="font-mono text-[11px] text-muted-foreground mt-0.5">
              {v.visited_at ? new Date(v.visited_at).toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" }) : ""}
              {v.accuracy != null ? ` · ${t("visit.accuracy", { m: Math.round(v.accuracy) })}` : ""}
            </div>
            {v.note && v.note !== v.place_name && <div className="text-xs mt-1 break-words">{v.note}</div>}
          </div>
        </div>
      ))}
    </div>
  );
}

export default function VisitLog({ active, acquirePosition, onLogged }) {
  const { t } = useI18n();
  const [place, setPlace] = useState("");
  const [purpose, setPurpose] = useState("school_visit");
  const [purposeText, setPurposeText] = useState("");
  const [note, setNote] = useState("");
  const [photo, setPhoto] = useState(null);
  const [busy, setBusy] = useState(false);
  const cameraRef = useRef(null);
  const fileRef = useRef(null);

  useEffect(() => { if (!active) { setPhoto(null); } }, [active]);

  const onFile = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    try { setPhoto(await fileToJpeg(file)); }
    catch { toast.error(t("visit.photoFail")); }
  };

  const save = async () => {
    if (!active) return toast.error(t("visit.needCheckIn"));
    if (place.trim().length < 2) return toast.error(t("visit.placeRequired"));
    if (purpose === "other" && purposeText.trim().length < 2) return toast.error(t("visit.otherRequired"));
    setBusy(true);
    try {
      const g = await acquirePosition();
      const { data } = await api.post("/visits", {
        place_name: place.trim(),
        purpose,
        purpose_text: purposeText.trim() || undefined,
        note: note.trim() || undefined,
        lat: g.lat,
        lng: g.lng,
        accuracy: g.accuracy,
        image_b64: photo || undefined,
      });
      toast.success(t("visit.saved"));
      setPlace(""); setPurposeText(""); setNote(""); setPhoto(null); setPurpose("school_visit");
      onLogged?.(data.visit);
    } catch (e) {
      toast.error(e?.response?.data?.detail || e?.message || t("day.sendFail"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="border border-border bg-card" data-testid="visit-log">
      <div className="p-4 border-b border-border flex items-center gap-2">
        <NotePencil size={16} weight="bold" className="text-primary"/>
        <span className="label-overline">{t("visit.title")}</span>
      </div>
      <div className="p-4 space-y-3">
        <p className="text-xs text-muted-foreground">{active ? t("visit.help") : t("visit.needCheckIn")}</p>
        <label className="block text-xs text-muted-foreground">{t("visit.place")}
          <input value={place} onChange={(e) => setPlace(e.target.value)} disabled={!active || busy} maxLength={120} placeholder={t("visit.placePh")}
            data-testid="visit-place" className="mt-1 w-full bg-background border border-border px-3 py-2 text-sm text-foreground disabled:opacity-50"/>
        </label>
        <label className="block text-xs text-muted-foreground">{t("visit.purpose")}
          <select value={purpose} onChange={(e) => setPurpose(e.target.value)} disabled={!active || busy} data-testid="visit-purpose"
            className="mt-1 w-full bg-background border border-border px-3 py-2 text-sm text-foreground disabled:opacity-50">
            {VISIT_PURPOSE_KEYS.map(([id, key]) => <option key={id} value={id}>{t(key)}</option>)}
          </select>
        </label>
        {purpose === "other" && (
          <input value={purposeText} onChange={(e) => setPurposeText(e.target.value)} disabled={!active || busy} maxLength={160} placeholder={t("visit.purposeText")}
            data-testid="visit-purpose-text" className="w-full bg-background border border-border px-3 py-2 text-sm disabled:opacity-50"/>
        )}
        <label className="block text-xs text-muted-foreground">{t("visit.note")}
          <textarea value={note} onChange={(e) => setNote(e.target.value)} disabled={!active || busy} rows={2} maxLength={500} placeholder={t("visit.notePh")}
            data-testid="visit-note" className="mt-1 w-full bg-background border border-border px-3 py-2 text-sm text-foreground disabled:opacity-50"/>
        </label>
        <div>
          <div className="text-xs text-muted-foreground mb-1.5">{t("visit.photo")}</div>
          <input ref={cameraRef} type="file" accept="image/*" capture="environment" className="hidden" onChange={onFile} data-testid="visit-camera-input"/>
          <input ref={fileRef} type="file" accept="image/*" className="hidden" onChange={onFile} data-testid="visit-file-input"/>
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" onClick={() => cameraRef.current?.click()} disabled={!active || busy} data-testid="visit-camera"
              className="border border-border px-3 py-2 text-sm inline-flex items-center gap-1.5 hover:bg-secondary disabled:opacity-50">
              <Camera size={14} weight="bold"/> {t("visit.camera")}
            </button>
            <button type="button" onClick={() => fileRef.current?.click()} disabled={!active || busy} data-testid="visit-upload"
              className="border border-border px-3 py-2 text-sm inline-flex items-center gap-1.5 hover:bg-secondary disabled:opacity-50">
              {t("visit.upload")}
            </button>
            {photo && <button type="button" onClick={() => setPhoto(null)} className="text-xs text-muted-foreground underline" data-testid="visit-remove-photo">{t("visit.removePhoto")}</button>}
          </div>
          {photo && <img src={photo} alt="" className="mt-2 w-full max-h-40 object-cover border border-border" data-testid="visit-photo-preview"/>}
        </div>
        <button type="button" onClick={save} disabled={!active || busy} data-testid="visit-save"
          className="w-full bg-foreground text-background px-4 py-3 text-sm font-medium hover:bg-primary disabled:opacity-50">
          {busy ? t("visit.saving") : t("visit.save")}
        </button>
      </div>
    </div>
  );
}
