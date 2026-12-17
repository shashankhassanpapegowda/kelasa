import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import AuthPhoto from "@/components/AuthPhoto";
import { useI18n } from "@/lib/i18n";
import { pdfRejection } from "@/lib/documentFile.mjs";
import { FileText, Trash, DownloadSimple, Eye } from "@phosphor-icons/react";

const TYPE_KEY = {
  aadhaar: "docs.aadhaar",
  pan: "docs.pan",
  offer_letter: "docs.offer",
  certificate: "docs.certificate",
  other: "docs.other",
};
const MAX_BYTES = 10 * 1024 * 1024;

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
  const [requirements, setRequirements] = useState([]);
  const [docType, setDocType] = useState("");
  const [busy, setBusy] = useState(false);
  const ref = useRef(null);

  const load = () => api.get(listUrl).then(r => {
    const listed = r.data.requirements || [];
    setRequirements(listed);
    setDocs(r.data.documents || []);
    setDocType(current => (listed.some(item => item.key === current) ? current : (listed[0]?.key || "")));
  }).catch(() => {
    toast.error(t("docs.loadFail"));
    setDocs([]);
    setRequirements([]);
  });
  useEffect(() => { load(); }, [listUrl]);

  const upload = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    if (pdfRejection(file)) return toast.error(t("docs.badType"));
    if (file.size > MAX_BYTES) return toast.error(t("docs.tooBig"));
    if (!docType) return toast.error(t("docs.pick"));
    setBusy(true);
    try {
      const file_b64 = await readFile(file);
      await api.post(listUrl, {
        doc_type: docType,
        file_b64,
        filename: file.name,
        content_type: file.type || "application/pdf",
      });
      toast.success(t("docs.uploaded"));
      load();
      onChange?.();
    } catch (err) {
      toast.error(err?.response?.data?.detail || t("docs.uploadFail"));
    } finally {
      setBusy(false);
    }
  };

  const nameFor = (doc) => {
    const listed = requirements.find(item => item.key === doc.doc_type);
    if (listed?.name) return listed.name;
    if (doc.label) return doc.label;
    return t(TYPE_KEY[doc.doc_type] || "docs.other");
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
        {requirements.length === 0 ? (
          <p className="text-sm text-muted-foreground" data-testid="document-none-listed">{t("docs.noneListed")}</p>
        ) : (
          <div className="flex flex-col sm:flex-row sm:items-end gap-3">
            <label className="block flex-1">
              <span className="label-overline mb-1.5 block">{t("docs.type")}</span>
              <select value={docType} onChange={e => setDocType(e.target.value)} data-testid="document-type"
                className="w-full bg-background border border-border px-3 py-2 text-sm">
                {requirements.map(item => <option key={item.key} value={item.key}>{item.name}</option>)}
              </select>
            </label>
            <div>
              <input ref={ref} type="file" accept="application/pdf" className="hidden" onChange={upload} data-testid="document-file"/>
              <button type="button" onClick={() => ref.current?.click()} disabled={busy || !docType} data-testid="document-upload"
                className="bg-foreground text-background px-4 py-2 text-sm hover:bg-primary transition-colors disabled:opacity-50">
                {busy ? t("docs.uploading") : t("docs.upload")}
              </button>
              <div className="text-[10px] text-muted-foreground mt-1">{t("docs.pdfOnly")}</div>
            </div>
          </div>
        )}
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
                  <div className="text-sm font-medium truncate">{nameFor(doc)}</div>
                  <div className="text-[10px] font-mono text-muted-foreground truncate">
                    {doc.filename} · {when(doc.created_at)}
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
