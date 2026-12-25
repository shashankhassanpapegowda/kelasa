import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { X, PaperPlaneRight, ImageSquare } from "@phosphor-icons/react";
import ChatNotice from "@/components/ChatNotice";
import { resizeChatPhoto } from "@/lib/chatPhoto";
import { useI18n } from "@/lib/i18n";

const SUGGEST = {
  birthday: ["Happy birthday! Have a fantastic day!", "Many happy returns of the day!", "Wishing you a great year ahead!"],
  wedding_anniversary: ["Happy anniversary to you both!", "Wishing you many more years of happiness together!"],
  work_anniversary: ["Congratulations on your work anniversary!", "Thanks for all your hard work — here's to many more years!"],
};

export default function WishDialog({ c, onClose, onSent }) {
  const { t } = useI18n();
  const [msg, setMsg] = useState("");
  const [photo, setPhoto] = useState(null);
  const [busy, setBusy] = useState(false);
  const fileRef = useRef(null);
  const onFile = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    try { setPhoto(await resizeChatPhoto(file)); }
    catch (err) { toast.error(err.message || t("wish.photoFail")); }
  };
  const send = async () => {
    if (!msg.trim() && !photo) return toast.error(t("wish.need"));
    setBusy(true);
    try {
      const { data } = await api.post("/wishes", { to_user_id: c.user_id, kind: c.kind, message: msg, image_b64: photo || undefined });
      toast.success(t("wish.sent", { name: c.name?.split(" ")[0] }));
      onSent(data.wish);
    } catch (e) { toast.error(e?.response?.data?.detail || t("wish.sendFail")); }
    finally { setBusy(false); }
  };
  return createPortal(
    <div className="fixed inset-0 z-[1000] bg-black/80 backdrop-blur-sm grid place-items-center p-4" onClick={onClose} data-testid="wish-dialog">
      <div className="bg-card border border-border max-w-md w-full" onClick={e => e.stopPropagation()}>
        <div className="p-4 border-b border-border flex items-center justify-between">
          <div>
            <div className="label-overline">{t("wish.private")}</div>
            <div className="font-semibold mt-0.5">{t("wish.to", { name: c.name })}</div>
          </div>
          <button onClick={onClose} className="p-1 hover:bg-secondary" data-testid="wish-dialog-close"><X size={18} weight="bold"/></button>
        </div>
        <div className="p-4 space-y-3">
          <div className="flex flex-wrap gap-1.5">
            {(SUGGEST[c.kind] || []).map(s => (
              <button key={s} onClick={() => setMsg(s)} className="text-[11px] border border-border px-2 py-1 hover:border-primary hover:text-primary" data-testid="wish-suggestion">{s}</button>
            ))}
          </div>
          <textarea value={msg} onChange={e => setMsg(e.target.value)} rows={4} maxLength={500} autoFocus
            placeholder={t("wish.nice")} className="w-full bg-background border border-border px-3 py-2 text-sm" data-testid="wish-message"/>
          <input ref={fileRef} type="file" accept="image/jpeg,image/png" className="hidden" onChange={onFile}/>
          <div className="flex items-center gap-2">
            <button type="button" onClick={() => fileRef.current?.click()} className="text-[11px] border border-border px-2 py-1 inline-flex items-center gap-1 hover:border-primary" data-testid="wish-photo-btn">
              <ImageSquare size={12} weight="bold"/> {t("wish.photo")}
            </button>
            {photo && <button type="button" onClick={() => setPhoto(null)} className="text-[11px] text-muted-foreground" data-testid="wish-photo-clear">{t("wish.removePhoto")}</button>}
          </div>
          <div className="flex items-end justify-between gap-3">
            <ChatNotice className="max-w-[220px]"/>
            <button onClick={send} disabled={busy || (!msg.trim() && !photo)} data-testid="wish-send-btn"
              className="bg-foreground text-background px-4 py-2 text-sm inline-flex items-center gap-1.5 hover:bg-primary transition-colors disabled:opacity-50 shrink-0">
              <PaperPlaneRight size={14} weight="bold"/> Send wish
            </button>
          </div>
        </div>
      </div>
    </div>,
    document.body
  );
}
