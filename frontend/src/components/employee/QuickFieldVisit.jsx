import { useRef, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { useI18n } from "@/lib/i18n";
import { gpsPayload, visitNoteOk } from "@/lib/employeeHub.mjs";
import { Camera, MapPin, NotePencil } from "@phosphor-icons/react";

const MAX_BYTES = 2 * 1024 * 1024;
const OK_TYPES = ["image/jpeg", "image/png", "image/webp"];

const fileToDataUrl = (file) => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(reader.result);
  reader.onerror = () => reject(new Error("photo"));
  reader.readAsDataURL(file);
});

export default function QuickFieldVisit({ active, livePos, onLogged }) {
  const { t } = useI18n();
  const [note, setNote] = useState("");
  const [photo, setPhoto] = useState(null);
  const [busy, setBusy] = useState(false);
  const cameraRef = useRef(null);
  const fileRef = useRef(null);

  const onFile = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    if (!OK_TYPES.includes(file.type) && !/\.(jpe?g|png|webp)$/i.test(file.name || "")) {
      toast.error(t("hub.photoType"));
      return;
    }
    if (file.size > MAX_BYTES) {
      toast.error(t("hub.photoBig"));
      return;
    }
    try { setPhoto(await fileToDataUrl(file)); }
    catch { toast.error(t("visit.photoFail")); }
  };

  const save = async () => {
    if (!active) return toast.error(t("visit.needCheckIn"));
    if (!visitNoteOk(note)) return toast.error(t("hub.noteRequired"));
    setBusy(true);
    try {
      const { data } = await api.post("/field-visits", {
        note: note.trim(),
        image_b64: photo || undefined,
        ...gpsPayload(livePos),
      });
      toast.success(t("visit.saved"));
      setNote("");
      setPhoto(null);
      onLogged?.(data.visit);
    } catch (e) {
      toast.error(e?.response?.data?.detail || t("day.sendFail"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="border border-border bg-card" data-testid="quick-field-visit">
      <div className="p-4 border-b border-border flex items-center gap-2">
        <NotePencil size={16} weight="bold" className="text-primary"/>
        <span className="label-overline">{t("hub.visitTitle")}</span>
      </div>
      <div className="p-4 space-y-3">
        <p className="text-xs text-muted-foreground">{active ? t("hub.visitHelp") : t("visit.needCheckIn")}</p>
        <label className="block text-xs text-muted-foreground">{t("hub.visitNote")}
          <input value={note} onChange={(e) => setNote(e.target.value)} disabled={!active || busy} maxLength={160}
            placeholder={t("hub.visitNotePh")} data-testid="quick-visit-note"
            className="mt-1 w-full bg-background border border-border px-3 py-2 text-sm text-foreground disabled:opacity-50"/>
        </label>
        <div>
          <div className="text-xs text-muted-foreground mb-1.5">{t("visit.photo")}</div>
          <input ref={cameraRef} type="file" accept="image/jpeg,image/png,image/webp" capture="environment" className="hidden" onChange={onFile} data-testid="quick-visit-camera-input"/>
          <input ref={fileRef} type="file" accept="image/jpeg,image/png,image/webp" className="hidden" onChange={onFile} data-testid="quick-visit-file-input"/>
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" onClick={() => cameraRef.current?.click()} disabled={!active || busy} data-testid="quick-visit-camera"
              className="border border-border px-3 py-2 text-sm inline-flex items-center gap-1.5 hover:bg-secondary disabled:opacity-50">
              <Camera size={14} weight="bold"/> {t("visit.camera")}
            </button>
            <button type="button" onClick={() => fileRef.current?.click()} disabled={!active || busy} data-testid="quick-visit-upload"
              className="border border-border px-3 py-2 text-sm hover:bg-secondary disabled:opacity-50">
              {t("visit.upload")}
            </button>
            {photo && <button type="button" onClick={() => setPhoto(null)} className="text-xs underline text-muted-foreground">{t("visit.removePhoto")}</button>}
          </div>
          {photo && <img src={photo} alt="" className="mt-2 w-full max-h-40 object-cover border border-border" data-testid="quick-visit-preview"/>}
        </div>
        <div className="text-[11px] font-mono text-muted-foreground inline-flex items-center gap-1" data-testid="quick-visit-gps">
          <MapPin size={12}/>
          {livePos?.lat != null ? t("hub.gpsOn") : t("hub.gpsOff")}
        </div>
        <button type="button" onClick={save} disabled={!active || busy} data-testid="quick-visit-save"
          className="w-full bg-foreground text-background px-4 py-3 text-sm font-medium hover:bg-primary disabled:opacity-50">
          {busy ? t("visit.saving") : t("hub.visitSave")}
        </button>
      </div>
    </div>
  );
}
