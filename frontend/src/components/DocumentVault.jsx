import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import AuthPhoto from "@/components/AuthPhoto";
import { useI18n } from "@/lib/i18n";
import { FileText, Trash, DownloadSimple, Eye } from "@phosphor-icons/react";

const TYPES = ["aadhaar", "pan", "offer_letter", "certificate", "other"];
const TYPE_KEY = {
  aadhaar: "docs.aadhaar",
  pan: "docs.pan",
  offer_letter: "docs.offer",
  certificate: "docs.certificate",
  other: "docs.other",
};
const MAX_BYTES = 10 * 1024 * 1024;
const ACCEPT = ".pdf,.jpg,.jpeg,.png,.webp,application/pdf,image/jpeg,image/png,image/webp";

const readFile = (file) => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(reader.result);
  reader.onerror = () => reject(new Error("read"));
  reader.readAsDataURL(file);
});

export async function openDocument(path, filename, download) {
  const res = await api.get(`/files/${path}`, { responseType: "blob" });
  const url = URL.createObjectURL(res.data);
  if (download) {
    const a = document.createElement("a");
    a.href = url;
    a.download = filename || "document";
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
    return;
  }
  window.open(url, "_blank", "noopener");
}

export default function DocumentVault({ userId, canDelete = false, onChange }) {
  const { t, locale } = useI18n();
  const listUrl = userId ? `/admin/employees/${userId}/documents` : "/profile/me/documents";
  const [docs, setDocs] = useState(null);
  const [docType, setDocType] = useState("aadhaar");
  const [label, setLabel] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const ref = useRef(null);

  const load = () => api.get(listUrl).then(r => setDocs(r.data.documents || [])).catch(() => {
    toast.error(t("docs.loadFail"));
    setDocs([]);
  });
  useEffect(() => { load(); }, [listUrl]);

  const upload = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    const ext = (file.name.split(".").pop() || "").toLowerCase();
    const okType = ["application/pdf", "image/jpeg", "image/png", "image/webp"].includes(file.type)
      || ["pdf", "jpg", "jpeg", "png", "webp"].includes(ext);
    if (!okType) return toast.error(t("docs.badType"));
    if (file.size > MAX_BYTES) return toast.error(t("docs.tooBig"));
    setBusy(true);
    try {
      const file_b64 = await readFile(file);
      await api.post(listUrl, {
        doc_type: docType,
        file_b64,
        filename: file.name,
        label: label.trim() || null,
        note: note.trim() || null,
      });
      setLabel("");
      setNote("");
      toast.success(t("docs.uploaded"));
      load();
      onChange?.();
    } catch (err) {
      toast.error(err?.response?.data?.detail || t("docs.uploadFail"));
    } finally {
      setBusy(false);
    }
  };

  const remove = async (doc) => {
    try {
      await api.delete(`/admin/employees/${doc.user_id}/documents/${doc.document_id}`);
      toast.success(t("docs.removed"));
      load();
      onChange?.();
    } catch (err) {
      toast.error(err?.response?.data?.detail || t("docs.removeFail"));
    }
  };

  const when = (iso) => {
    try { return new Date(iso).toLocaleDateString(locale, { day: "numeric", month: "short", year: "numeric" }); }
    catch { return ""; }
  };

  return (
    <div className="border border-border bg-card" data-testid={userId ? "employee-documents" : "profile-documents"}>
      <div className="p-4 border-b border-border flex items-center gap-2">
        <FileText size={16} weight="bold" className="text-primary"/>
        <span className="label-overline">{t("docs.title")}</span>
      </div>
      <div className="p-4 space-y-4">
        <p className="text-[11px] text-muted-foreground">{t("docs.help")}</p>
        <div className="grid sm:grid-cols-2 gap-3">
          <label className="block">
            <span className="label-overline mb-1.5 block">{t("docs.type")}</span>
            <select value={docType} onChange={e => setDocType(e.target.value)} data-testid="document-type"
              className="w-full bg-background border border-border px-3 py-2 text-sm">
              {TYPES.map(key => <option key={key} value={key}>{t(TYPE_KEY[key])}</option>)}
            </select>
          </label>
          <label className="block">
            <span className="label-overline mb-1.5 block">{t("docs.label")}</span>
            <input value={label} onChange={e => setLabel(e.target.value)} placeholder={t("docs.labelPh")} data-testid="document-label"
              className="w-full bg-background border border-border px-3 py-2 text-sm"/>
          </label>
        </div>
        <label className="block">
          <span className="label-overline mb-1.5 block">{t("docs.note")}</span>
          <input value={note} onChange={e => setNote(e.target.value)} placeholder={t("docs.notePh")} data-testid="document-note"
            className="w-full bg-background border border-border px-3 py-2 text-sm"/>
        </label>
        <div>
          <input ref={ref} type="file" accept={ACCEPT} className="hidden" onChange={upload} data-testid="document-file"/>
          <button type="button" onClick={() => ref.current?.click()} disabled={busy} data-testid="document-upload"
            className="bg-foreground text-background px-4 py-2 text-sm hover:bg-primary transition-colors disabled:opacity-50">
            {busy ? t("docs.uploading") : t("docs.upload")}
          </button>
        </div>
        <div className="divide-y divide-border border border-border" data-testid="document-list">
          {(docs || []).map(doc => {
            const image = (doc.content_type || "").startsWith("image/");
            return (
              <div key={doc.document_id} className="p-3 flex items-center gap-3" data-testid={`document-${doc.document_id}`}>
                {image ? (
                  <AuthPhoto path={doc.path} className="w-12 h-12 object-cover border border-border" alt=""
                    fallback={<div className="w-12 h-12 bg-secondary"/>}/>
                ) : (
                  <div className="w-12 h-12 border border-border grid place-items-center text-muted-foreground"><FileText size={18} weight="bold"/></div>
                )}
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-medium truncate">{doc.label || t(TYPE_KEY[doc.doc_type] || "docs.other")}</div>
                  <div className="text-[10px] font-mono text-muted-foreground truncate">
                    {t(TYPE_KEY[doc.doc_type] || "docs.other")} · {doc.filename} · {when(doc.created_at)}
                  </div>
                  {doc.note && <div className="text-xs text-muted-foreground mt-0.5 truncate">{doc.note}</div>}
                </div>
                <button type="button" onClick={() => openDocument(doc.path, doc.filename, false)} className="p-1.5 hover:text-primary" title={t("docs.preview")} data-testid={`document-preview-${doc.document_id}`}>
                  <Eye size={16} weight="bold"/>
                </button>
                <button type="button" onClick={() => openDocument(doc.path, doc.filename, true)} className="p-1.5 hover:text-primary" title={t("docs.download")} data-testid={`document-download-${doc.document_id}`}>
                  <DownloadSimple size={16} weight="bold"/>
                </button>
                {canDelete && (
                  <button type="button" onClick={() => remove(doc)} className="p-1.5 text-muted-foreground hover:text-[#FF3B30]" title={t("docs.remove")} data-testid={`document-delete-${doc.document_id}`}>
                    <Trash size={16} weight="bold"/>
                  </button>
                )}
              </div>
            );
          })}
          {docs && docs.length === 0 && <div className="p-6 text-sm text-muted-foreground text-center">{t("docs.empty")}</div>}
          {!docs && <div className="p-6 text-sm text-muted-foreground text-center">{t("common.loading")}</div>}
        </div>
      </div>
    </div>
  );
}
