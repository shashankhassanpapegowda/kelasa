import { useEffect, useState } from "react";
import AppHeader from "@/components/AppHeader";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { DownloadSimple } from "@phosphor-icons/react";
import { useI18n } from "@/lib/i18n";

const money = (n) => Number(n || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const monthName = (ym, locale) => {
  if (!ym) return "";
  const [y, m] = ym.split("-");
  return new Date(Number(y), Number(m) - 1, 1).toLocaleDateString(locale || "en-IN", { month: "long", year: "numeric" });
};

export default function SalaryPage() {
  const { t, locale } = useI18n();
  const [data, setData] = useState({ payslips: [], structure: null });
  const [bank, setBank] = useState(null);
  const [fy, setFy] = useState(String(new Date().getMonth() >= 3 ? new Date().getFullYear() : new Date().getFullYear() - 1));
  const [queryFor, setQueryFor] = useState(null);
  const [message, setMessage] = useState("");

  const load = () => {
    api.get("/me/payslips").then(r => setData(r.data)).catch(() => {
      api.get("/me/payslip-hub").then(r => setData({ payslips: r.data.payslips || [], structure: null })).catch(() => toast.error(t("salary.loadFail")));
    });
    api.get("/me/payslip-hub").then(r => setBank(r.data.bank || null)).catch(() => setBank(null));
  };
  useEffect(() => { load(); }, []);

  const download = async (line) => {
    try {
      const res = await api.get(`/me/payslips/${line.line_id}.pdf`, { responseType: "blob" });
      const url = URL.createObjectURL(res.data);
      const a = document.createElement("a");
      a.href = url; a.download = `payslip-${line.month}.pdf`; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 4000);
    } catch { toast.error(t("salary.downloadFail")); }
  };

  const zip = async () => {
    try {
      const res = await api.get(`/me/payslips/financial-year/${fy}.zip`, { responseType: "blob" });
      const url = URL.createObjectURL(res.data);
      const a = document.createElement("a");
      a.href = url; a.download = `payslips-${fy}.zip`; a.click();
    } catch { toast.error(t("salary.zipFail")); }
  };

  const send = async () => {
    if (!message.trim()) return;
    try {
      await api.post(`/me/payslips/${queryFor.line_id}/query`, { message });
      toast.success(t("salary.querySent"));
      setQueryFor(null); setMessage("");
    } catch (e) { toast.error(e?.response?.data?.detail || t("salary.sendFail")); }
  };

  const fixed = data.structure?.fixed || {};

  return (
    <div className="min-h-screen bg-background flex flex-col">
      <AppHeader/>
      <main className="flex-1 px-4 sm:px-6 py-6 space-y-6 max-w-3xl">
        <div>
          <div className="label-overline">{t("salary.overline")}</div>
          <h1 className="page-title">{t("hub.payslipsTitle")}</h1>
        </div>
        <section className="border border-border bg-card p-4" data-testid="payslip-bank-status">
          <div className="label-overline mb-2">{t("hub.bankStatus")}</div>
          {bank?.status === "saved" ? (
            <div className="text-sm">
              <div data-testid="payslip-bank-masked">{bank.account_masked}</div>
              <div className="text-xs text-muted-foreground mt-1">{bank.bank_name || t("hub.bankSaved")}{bank.ifsc ? ` · ${bank.ifsc}` : ""}</div>
            </div>
          ) : bank?.status === "pending" ? (
            <div className="text-sm" data-testid="payslip-bank-pending">{t("hub.bankPending")} {bank.pending_masked}</div>
          ) : (
            <div className="text-sm text-muted-foreground" data-testid="payslip-bank-missing">{t("hub.bankMissing")}</div>
          )}
        </section>
        <section className="border border-border bg-card p-4" data-testid="salary-structure">
          <div className="label-overline mb-2">{t("salary.structure")}</div>
          {data.structure ? (
            <div className="grid grid-cols-3 gap-3 text-sm">
              <div><div className="text-muted-foreground text-xs">{t("salary.basic")}</div><div data-testid="salary-basic">₹{money(fixed.BASIC)}</div></div>
              <div><div className="text-muted-foreground text-xs">{t("salary.hra")}</div><div>₹{money(fixed.HRA)}</div></div>
              <div><div className="text-muted-foreground text-xs">{t("salary.ta")}</div><div data-testid="salary-ta">₹{money(fixed.TA)}</div></div>
            </div>
          ) : <div className="text-sm text-muted-foreground">{t("salary.none")}</div>}
        </section>
        <section className="border border-border bg-card" data-testid="salary-list">
          <div className="p-4 border-b border-border flex items-center justify-between gap-3 flex-wrap">
            <div className="label-overline">{t("salary.published")}</div>
            <div className="flex items-center gap-2">
              <input value={fy} onChange={e => setFy(e.target.value)} className="bg-background border border-border px-2 py-1 text-sm w-24" data-testid="salary-fy"/>
              <button onClick={zip} className="border border-border px-3 py-1.5 text-sm inline-flex items-center gap-1" data-testid="salary-zip"><DownloadSimple size={14}/> {t("salary.zip")}</button>
            </div>
          </div>
          <div className="divide-y divide-border">
            {(data.payslips || []).map(line => (
              <div key={line.line_id} className="p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3" data-testid={`salary-row-${line.month}`}>
                <div className="min-w-0">
                  <div className="font-medium break-words">{monthName(line.month, locale)}{line.superseded && <span className="ml-2 text-xs border border-border px-1">{t("salary.superseded")}</span>}{line.imported && <span className="ml-2 text-xs border border-border px-1">{t("salary.imported")}</span>}</div>
                  <div className="text-xs text-muted-foreground">{t("salary.daysPaid", { days: line.ndp, net: money(line.atc) })}</div>
                </div>
                <div className="flex gap-2">
                  <button onClick={() => download(line)} className="flex-1 sm:flex-none border border-border px-3 text-sm" data-testid={`salary-download-${line.month}`}>{t("salary.download")}</button>
                  <button onClick={() => setQueryFor(line)} className="flex-1 sm:flex-none border border-border px-3 text-sm" data-testid={`salary-query-${line.month}`}>{t("salary.query")}</button>
                </div>
              </div>
            ))}
            {(data.payslips || []).length === 0 && <div className="empty-state">{t("salary.empty")}</div>}
          </div>
        </section>
        {queryFor && (
          <div className="border border-border bg-card p-4 space-y-2" data-testid="salary-query-box">
            <div className="text-sm font-medium">{t("salary.queryFor", { month: monthName(queryFor.month, locale) })}</div>
            <textarea value={message} onChange={e => setMessage(e.target.value)} className="bg-background border border-border px-3 py-2 text-sm w-full" rows={3} data-testid="salary-query-message"/>
            <button onClick={send} className="bg-foreground text-background px-3 py-2 text-sm" data-testid="salary-query-send">{t("common.send")}</button>
          </div>
        )}
      </main>
    </div>
  );
}
