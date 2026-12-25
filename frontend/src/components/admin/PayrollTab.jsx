import { useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { DownloadSimple, Plus, Trash } from "@phosphor-icons/react";
import PayrollSettings from "@/components/admin/PayrollSettings";
import PayslipDesigner from "@/components/admin/PayslipDesigner";
import { useI18n } from "@/lib/i18n";

const field = "bg-background border border-border px-3 py-2 text-sm";
const money = (n) => {
  if (n === null || n === undefined || n === "") return "—";
  const value = Number(n);
  if (Number.isNaN(value)) return String(n);
  return value.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
};

const STATUS_KEY = { draft: "payroll.statusDraft", approved: "payroll.statusApproved", published: "payroll.statusPublished" };

export default function PayrollTab() {
  const { t } = useI18n();
  const [branches, setBranches] = useState([]);
  const [employees, setEmployees] = useState([]);
  const [branchId, setBranchId] = useState("");
  const [month, setMonth] = useState("2026-10");
  const [view, setView] = useState("register");
  const [run, setRun] = useState(null);
  const [lines, setLines] = useState([]);
  const [missing, setMissing] = useState({ structure: [], bank: [] });
  const [selected, setSelected] = useState(null);
  const [ctc, setCtc] = useState("12000");
  const [ctcResult, setCtcResult] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    Promise.all([api.get("/admin/org"), api.get("/admin/employees")]).then(([org, people]) => {
      const sites = org.data.sites || [];
      setBranches(sites);
      setEmployees(people.data.employees || []);
      const stored = sessionStorage.getItem("kelasa-payroll-branch");
      setBranchId(stored && sites.some(s => s.unit_id === stored) ? stored : (sites[0]?.unit_id || ""));
    }).catch(() => toast.error(t("payroll.loadFail")));
  }, []);

  useEffect(() => { if (branchId) sessionStorage.setItem("kelasa-payroll-branch", branchId); }, [branchId]);

  const branch = branches.find(b => b.unit_id === branchId);
  const branchPeople = employees.filter(e => e.site === branch?.name);

  const loadRun = async (id) => {
    const r = await api.get(`/payroll/runs/${id}`);
    setRun(r.data.run);
    setLines(r.data.lines || []);
  };

  const openMonth = async () => {
    if (!branchId) return;
    const r = await api.get("/payroll/runs", { params: { branch_id: branchId, month } });
    const latest = (r.data.runs || [])[0];
    if (latest) await loadRun(latest.run_id);
    else { setRun(null); setLines([]); }
  };
  useEffect(() => { openMonth().catch(() => {}); }, [branchId, month]);

  const generate = async () => {
    setBusy(true);
    try {
      const r = await api.post("/payroll/runs/generate", { branch_id: branchId, month });
      setRun(r.data.run);
      setLines(r.data.lines || []);
      setMissing({ structure: r.data.missing_structure || [], bank: r.data.missing_bank || [] });
      toast.success(r.data.existing ? t("payroll.draftExisting") : t("payroll.draftNew"));
    } catch (e) { toast.error(e?.response?.data?.detail || t("payroll.generateFail")); }
    finally { setBusy(false); }
  };

  const act = async (path, ok) => {
    setBusy(true);
    try {
      await api.post(path);
      await loadRun(run.run_id);
      toast.success(ok);
    } catch (e) { toast.error(e?.response?.data?.detail || t("payroll.updateFail")); }
    finally { setBusy(false); }
  };

  const downloadBlob = async (url, filename, params) => {
    try {
      const res = await api.get(url, { params, responseType: "blob" });
      const objectUrl = URL.createObjectURL(res.data);
      const a = document.createElement("a");
      a.href = objectUrl; a.download = filename; a.click();
      setTimeout(() => URL.revokeObjectURL(objectUrl), 4000);
    } catch { toast.error(t("payroll.downloadFail")); }
  };

  const download = (kind, filename) => downloadBlob(`/payroll/runs/${run.run_id}/export`, filename, { kind });

  const totals = useMemo(() => lines.reduce((acc, line) => {
    acc.gross += Number(line.gross || 0);
    acc.pt += Number(line.pt || 0);
    acc.ded += Number(line.ded_add || 0);
    acc.final += Number(line.final || 0);
    acc.atc += Number(line.atc || 0);
    acc.ctc += Number(line.ctc || 0);
    return acc;
  }, { gross: 0, pt: 0, ded: 0, final: 0, atc: 0, ctc: 0 }), [lines]);

  const codes = lines[0] ? Object.keys(lines[0].earnings || {}) : ["BASIC", "HRA", "TA"];
  const headers = [
    [t("payroll.colSl"), "SL"],
    [t("payroll.colName"), "Name"],
    [t("payroll.colAc"), "A/C"],
    ["UAN", "UAN"],
    [t("payroll.colNwd"), "NWD"],
    [t("payroll.colNdp"), "NDP"],
    ...codes.map(code => [code, code]),
    [t("payroll.colGross"), "GROSS"],
    ["(E)ESI R", "(E)ESI R"],
    ["ESI R", "ESI R"],
    ["E(PF) R", "E(PF) R"],
    ["PF (R)", "PF (R)"],
    ["PT", "PT"],
    [t("payroll.dedAdd"), "DED/ADD"],
    [t("payroll.colFinal"), "FINAL"],
    ["ATC", "ATC"],
    ["CTC", "CTC"],
  ];

  return (
    <div className="space-y-4" data-testid="payroll-tab">
      <div className="flex flex-wrap items-end gap-3">
        <label className="block"><div className="label-overline">{t("dir.branch")}</div>
          <select value={branchId} onChange={e => setBranchId(e.target.value)} className={field} data-testid="payroll-branch">
            {branches.map(b => <option key={b.unit_id} value={b.unit_id}>{b.name}</option>)}
          </select>
        </label>
        <label className="block"><div className="label-overline">{t("payroll.month")}</div>
          <input type="month" value={month} onChange={e => setMonth(e.target.value)} className={field} data-testid="payroll-month"/>
        </label>
        <div className="flex flex-wrap border border-border max-w-full" data-testid="payroll-views">
          {[["register", "payroll.viewRegister"], ["settings", "payroll.viewSettings"], ["template", "payroll.viewTemplate"], ["import", "payroll.viewImport"], ["structures", "payroll.viewStructures"]].map(([id, key]) => (
            <button key={id} onClick={() => setView(id)} data-testid={`payroll-view-${id}`} className={`px-3 py-2 text-sm ${view === id ? "bg-foreground text-background" : ""}`}>{t(key)}</button>
          ))}
        </div>
      </div>

      {view === "settings" && <PayrollSettings branchId={branchId} branches={branches}/>}
      {view === "template" && <PayslipDesigner branchId={branchId} branches={branches}/>}
      {view === "import" && <ImportPanel branchId={branchId} month={month}/>}
      {view === "structures" && (
        <Structures branchId={branchId} people={branchPeople} ctc={ctc} setCtc={setCtc} ctcResult={ctcResult} setCtcResult={setCtcResult} month={month}/>
      )}

      {view === "register" && (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-2">
            <button onClick={generate} disabled={busy || !branchId} data-testid="payroll-generate" className="bg-foreground text-background px-4 py-2 text-sm">{t("payroll.generate")}</button>
            {run?.status === "draft" && <button onClick={() => act(`/payroll/runs/${run.run_id}/approve`, t("approvals.approved"))} data-testid="payroll-approve" className="border border-border px-3 py-2 text-sm">{t("approvals.approve")}</button>}
            {run?.status === "approved" && <button onClick={() => act(`/payroll/runs/${run.run_id}/publish`, t("payroll.published"))} data-testid="payroll-publish" className="bg-primary text-white px-3 py-2 text-sm">{t("payroll.publish")}</button>}
            {run?.status === "published" && <button onClick={async () => { setBusy(true); try { const r = await api.post(`/payroll/runs/${run.run_id}/revise`); setRun(r.data.run); setLines(r.data.lines || []); toast.success(t("payroll.revised")); } catch (e) { toast.error(e?.response?.data?.detail || t("payroll.reviseFail")); } finally { setBusy(false); } }} data-testid="payroll-revise" className="border border-border px-3 py-2 text-sm">{t("payroll.revise")}</button>}
            {run && <button onClick={() => download("register", `salary-${month}.xlsx`)} data-testid="payroll-download-register" className="border border-border px-3 py-2 text-sm inline-flex items-center gap-1"><DownloadSimple size={14}/> {t("payroll.viewRegister")}</button>}
            {run && <button onClick={() => download("values", `salary-${month}-values.xlsx`)} className="border border-border px-3 py-2 text-sm">{t("payroll.values")}</button>}
            {run && <button onClick={() => download("bank", `bank-${month}.csv`)} className="border border-border px-3 py-2 text-sm">{t("payroll.bankFile")}</button>}
            {run && <button onClick={() => download("adjustments", `ded-add-${month}.csv`)} data-testid="payroll-download-adjustments" className="border border-border px-3 py-2 text-sm">{t("payroll.dedAdd")}</button>}
            {run && lines.length > 0 && <button onClick={() => downloadBlob(`/payroll/runs/${run.run_id}/payslips.zip`, `payslips-${branch?.name || "branch"}-${month}.zip`)} data-testid="payroll-download-slips" className="border border-border px-3 py-2 text-sm inline-flex items-center gap-1"><DownloadSimple size={14}/> {t("payroll.slips")}</button>}
          </div>
          {run && <div className="text-xs uppercase tracking-[0.16em]" data-testid="payroll-status">{run.display_name || branch?.name} · {month} · {t(STATUS_KEY[run.status] || run.status)}{run.imported ? ` · ${t("payroll.imported")}` : ""}{run.superseded ? ` · ${t("payroll.superseded")}` : ""} · v{run.version}</div>}
          {(missing.structure.length > 0 || missing.bank.length > 0) && (
            <div className="border border-danger/40 bg-danger/5 p-3 text-sm" data-testid="payroll-missing">
              {missing.structure.length > 0 && <div>{t("payroll.missingStructure", { names: missing.structure.map(p => p.name).join(", ") })}</div>}
              {missing.bank.length > 0 && <div>{t("payroll.missingBank", { names: missing.bank.map(p => p.name).join(", ") })}</div>}
            </div>
          )}
          <div className="stack-wrap overflow-x-auto border border-border bg-card" data-testid="payroll-register">
            <table className="stack-table text-xs min-w-max w-full">
              <thead className="bg-[#0D0D12] text-white">
                <tr>{headers.map(([label, key]) => <th key={key} className="px-2 py-2 text-left font-medium whitespace-nowrap">{label}</th>)}</tr>
              </thead>
              <tbody>
                {lines.map((line, index) => (
                  <tr key={line.line_id} onClick={() => setSelected(line)} data-testid={`payroll-row-${index}`} className={`border-t border-border cursor-pointer ${selected?.line_id === line.line_id ? "bg-primary/10" : "hover:bg-secondary"}`}>
                    <td className="px-2 py-1.5" data-label={t("payroll.colSl")}>{index + 1}</td>
                    <td className="px-2 py-1.5 whitespace-nowrap" data-label={t("payroll.colName")}>
                      {line.name} {(line.overridden || []).length > 0 && <span className="ml-1 border border-border px-1 text-[9px] uppercase" data-testid="payroll-overridden">{t("payroll.overridden")}</span>}{line.warnings?.length > 0 && <span className="ml-1 text-danger">!</span>}
                      <button type="button" onClick={(e) => { e.stopPropagation(); downloadBlob(`/payroll/runs/${run.run_id}/lines/${line.line_id}.pdf`, `payslip-${line.name || "employee"}-${month}.pdf`); }}
                        data-testid={`payroll-slip-${index}`} className="ml-2 border border-border px-1.5 py-0.5 text-[10px] uppercase">{t("payroll.pdf")}</button>
                    </td>
                    <td className="px-2 py-1.5 font-mono" data-label={t("payroll.colAc")}>{line.account_masked}</td>
                    <td className="px-2 py-1.5 font-mono" data-label="UAN">{line.uan || ""}</td>
                    <td className="px-2 py-1.5" data-label={t("payroll.colNwd")}>{line.nwd}</td>
                    <td className="px-2 py-1.5" data-label={t("payroll.colNdp")}>{line.ndp}{line.ndp_overridden ? "*" : ""}</td>
                    {codes.map(code => <td key={code} data-label={code} className="px-2 py-1.5 text-right">{money(line.earnings?.[code])}</td>)}
                    <td className="px-2 py-1.5 text-right" data-label={t("payroll.colGross")}>{money(line.gross)}</td>
                    <td className="px-2 py-1.5 text-right" data-label="(E)ESI R">{line.e_esi_r}</td>
                    <td className="px-2 py-1.5 text-right" data-label="ESI R">{line.esi_r}</td>
                    <td className="px-2 py-1.5 text-right" data-label="E(PF) R">{line.e_pf_r}</td>
                    <td className="px-2 py-1.5 text-right" data-label="PF (R)">{line.pf_r}</td>
                    <td className="px-2 py-1.5 text-right" data-label="PT">{line.pt}</td>
                    <td className="px-2 py-1.5 text-right" data-label={t("payroll.dedAdd")}>{money(line.ded_add)}</td>
                    <td className="px-2 py-1.5 text-right" data-label={t("payroll.colFinal")}>{money(line.final)}</td>
                    <td className="px-2 py-1.5 text-right" data-label="ATC">{line.atc}</td>
                    <td className="px-2 py-1.5 text-right" data-label="CTC">{money(line.ctc)}</td>
                  </tr>
                ))}
                {lines.length > 0 && (
                  <tr className="border-t-2 border-foreground font-medium" data-testid="payroll-totals">
                    <td className="px-2 py-2" colSpan={4}>{t("payroll.total", { count: lines.length })}</td>
                    <td/><td/>
                    {codes.map(code => <td key={code}/>)}
                    <td className="px-2 py-2 text-right" data-label={t("payroll.colGross")}>{money(totals.gross)}</td>
                    <td colSpan={4}/>
                    <td className="px-2 py-2 text-right" data-label="PT">{money(totals.pt)}</td>
                    <td className="px-2 py-2 text-right" data-label={t("payroll.dedAdd")}>{money(totals.ded)}</td>
                    <td className="px-2 py-2 text-right" data-label={t("payroll.colFinal")}>{money(totals.final)}</td>
                    <td className="px-2 py-2 text-right" data-label="ATC">{money(totals.atc)}</td>
                    <td className="px-2 py-2 text-right" data-label="CTC">{money(totals.ctc)}</td>
                  </tr>
                )}
              </tbody>
            </table>
            {lines.length === 0 && <div className="empty-state">{t("payroll.empty")}</div>}
          </div>
          {selected && run?.status === "draft" && <LineEditor line={selected} onSaved={async (updated) => { setLines(rows => rows.map(row => row.line_id === updated.line_id ? updated : row)); setSelected(updated); }}/>}
          {selected && run?.status !== "draft" && <div className="text-sm text-muted-foreground">{t("payroll.locked")}</div>}
        </div>
      )}
    </div>
  );
}

function LineEditor({ line, onSaved }) {
  const { t } = useI18n();
  const [ndp, setNdp] = useState(String(line.ndp ?? ""));
  const [reason, setReason] = useState(line.ndp_reason || "");
  const [items, setItems] = useState(line.adjustments || []);
  const [pt, setPt] = useState(line.pt_override || "branch");
  const [esiOn, setEsiOn] = useState(line.esi_applicable !== false);
  const [pfOn, setPfOn] = useState(line.pf_applicable !== false);
  useEffect(() => {
    setNdp(String(line.ndp ?? "")); setReason(line.ndp_reason || ""); setItems(line.adjustments || []);
    setPt(line.pt_override || "branch"); setEsiOn(line.esi_applicable !== false); setPfOn(line.pf_applicable !== false);
  }, [line.line_id]);

  const save = async () => {
    if (items.some(item => !(item.label || "").trim())) { toast.error(t("payroll.needReason")); return; }
    try {
      const r = await api.patch(`/payroll/runs/${line.run_id}/lines/${line.line_id}`, { ndp, ndp_reason: reason, adjustments: items, pt_override: pt, esi_applicable: esiOn, pf_applicable: pfOn });
      toast.success(t("payroll.lineUpdated"));
      onSaved(r.data);
    } catch (e) { toast.error(e?.response?.data?.detail || t("payroll.saveFail")); }
  };

  return (
    <div className="border border-border bg-card p-4 space-y-3" data-testid="payroll-line-editor">
      <div className="font-medium">{line.name}</div>
      {(line.warnings || []).map((w, i) => <div key={i} className="text-sm text-danger">{w}</div>)}
      <div className="flex flex-wrap gap-3 items-end">
        <label className="block"><div className="text-[10px] uppercase tracking-[0.14em] text-muted-foreground">{t("payroll.daysPaid")}</div><input value={ndp} onChange={e => setNdp(e.target.value)} className={field} data-testid="payroll-ndp"/></label>
        <label className="block flex-1 min-w-[12rem]"><div className="text-[10px] uppercase tracking-[0.14em] text-muted-foreground">{t("payroll.overrideReason")}</div><input value={reason} onChange={e => setReason(e.target.value)} className={`${field} w-full`} data-testid="payroll-ndp-reason"/></label>
        <label className="block"><div className="text-[10px] uppercase tracking-[0.14em] text-muted-foreground">{t("payroll.pt")}</div>
          <select value={pt} onChange={e => setPt(e.target.value)} className={field} data-testid="payroll-pt-override"><option value="branch">{t("payroll.branchRule")}</option><option value="none">{t("payroll.none")}</option><option value="fixed">{t("payroll.fixed")}</option></select>
        </label>
        <label className="text-sm flex items-center gap-2"><input type="checkbox" checked={esiOn} onChange={e => setEsiOn(e.target.checked)}/> {t("payroll.esi")}</label>
        <label className="text-sm flex items-center gap-2"><input type="checkbox" checked={pfOn} onChange={e => setPfOn(e.target.checked)}/> {t("payroll.pf")}</label>
      </div>
      <div className="space-y-2" data-testid="payroll-adjustments">
        {items.map((item, index) => (
          <div key={index} className="flex flex-wrap gap-2">
            <select value={item.type} onChange={e => setItems(items.map((it, i) => i === index ? { ...it, type: e.target.value } : it))} className={field}><option value="deduction">{t("payroll.deduction")}</option><option value="addition">{t("payroll.addition")}</option></select>
            <input value={item.amount} onChange={e => setItems(items.map((it, i) => i === index ? { ...it, amount: e.target.value } : it))} className={`${field} w-28`} placeholder={t("payroll.amount")}/>
            <input value={item.label || ""} onChange={e => setItems(items.map((it, i) => i === index ? { ...it, label: e.target.value } : it))} className={`${field} flex-1 min-w-[10rem]`} placeholder={t("leave.reason")} data-testid={`payroll-adj-reason-${index}`}/>
            <button onClick={() => setItems(items.filter((_, i) => i !== index))} className="border border-border px-2" aria-label={t("payroll.removeItem")}><Trash size={14}/></button>
          </div>
        ))}
        <button onClick={() => setItems([...items, { type: "deduction", amount: "", label: "", category: "Other" }])} className="text-xs border border-border px-2 py-1 inline-flex items-center gap-1" data-testid="payroll-add-adjustment"><Plus size={12}/> {t("payroll.addAdj")}</button>
      </div>
      <button onClick={save} data-testid="payroll-line-save" className="bg-foreground text-background px-4 py-2 text-sm">{t("payroll.updateLine")}</button>
    </div>
  );
}

function Structures({ branchId, people, ctc, setCtc, ctcResult, setCtcResult, month }) {
  const { t } = useI18n();
  const [userId, setUserId] = useState("");
  const [fixed, setFixed] = useState({ BASIC: "", HRA: "", TA: "" });
  const [esi, setEsi] = useState(true);
  const preview = async () => {
    try {
      const r = await api.post("/payroll/structures/preview-ctc", { monthly_ctc: ctc, esi_applicable: esi, branch_id: branchId, month });
      setCtcResult(r.data);
      setFixed({ BASIC: r.data.fixed.BASIC, HRA: r.data.fixed.HRA, TA: r.data.fixed.TA });
    } catch (e) { toast.error(e?.response?.data?.detail || t("payroll.ctcFail")); }
  };
  const save = async () => {
    if (!userId) { toast.error(t("payroll.needEmployee")); return; }
    try {
      await api.post("/payroll/structures", { user_id: userId, branch_id: branchId, effective_from: `${month}-01`, fixed, monthly_ctc: ctc, esi_applicable: esi, pf_applicable: true, pt_override: "branch" });
      toast.success(t("payroll.structureSaved"));
    } catch (e) { toast.error(e?.response?.data?.detail || t("payroll.saveFail")); }
  };
  return (
    <div className="border border-border bg-card p-4 space-y-3" data-testid="payroll-structures">
      <div className="label-overline">{t("payroll.structure")}</div>
      <div className="flex flex-wrap gap-3 items-end">
        <label className="block"><div className="text-[10px] uppercase tracking-[0.14em] text-muted-foreground">{t("overview.employee")}</div>
          <select value={userId} onChange={e => setUserId(e.target.value)} className={field} data-testid="payroll-structure-employee"><option value="">{t("payroll.select")}</option>{people.map(p => <option key={p.user_id} value={p.user_id}>{p.name}</option>)}</select>
        </label>
        <label className="block"><div className="text-[10px] uppercase tracking-[0.14em] text-muted-foreground">{t("payroll.ctc")}</div><input value={ctc} onChange={e => setCtc(e.target.value)} className={field} data-testid="payroll-ctc"/></label>
        <label className="text-sm flex items-center gap-2"><input type="checkbox" checked={esi} onChange={e => setEsi(e.target.checked)}/> {t("payroll.esiOn")}</label>
        <button onClick={preview} className="border border-border px-3 py-2 text-sm" data-testid="payroll-ctc-preview">{t("payroll.buildCtc")}</button>
        <button onClick={save} className="bg-foreground text-background px-3 py-2 text-sm" data-testid="payroll-structure-save">{t("payroll.saveVersion")}</button>
      </div>
      <div className="grid grid-cols-3 gap-3">
        {["BASIC", "HRA", "TA"].map(code => (
          <label key={code} className="block"><div className="text-[10px] uppercase tracking-[0.14em] text-muted-foreground">{code === "TA" ? t("salary.ta") : code === "HRA" ? t("salary.hra") : t("salary.basic")}</div>
            <input value={fixed[code]} onChange={e => setFixed({ ...fixed, [code]: e.target.value })} className={`${field} w-full`} data-testid={`payroll-fixed-${code}`}/>
          </label>
        ))}
      </div>
      {ctcResult && <div className="text-sm" data-testid="payroll-ctc-result">{t("payroll.provisional", { gross: ctcResult.provisional_gross, pt: ctcResult.pt, ta: ctcResult.fixed.TA })}</div>}
    </div>
  );
}

function ImportPanel({ branchId, month }) {
  const { t } = useI18n();
  const [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null);
  const [sheet, setSheet] = useState("");
  const load = async () => {
    if (!file) return;
    const b64 = await fileToB64(file);
    try {
      const r = await api.post("/payroll/import/preview", { branch_id: branchId, file_b64: b64 });
      setPreview(r.data);
      setSheet(r.data.sheets?.[0]?.sheet || "");
    } catch (e) { toast.error(e?.response?.data?.detail || t("payroll.readFail")); }
  };
  const current = (preview?.sheets || []).find(s => s.sheet === sheet);
  return (
    <div className="border border-border bg-card p-4 space-y-3" data-testid="payroll-import">
      <div className="label-overline">{t("payroll.importTitle")}</div>
      <p className="text-sm text-muted-foreground">{t("payroll.importHelp")}</p>
      <input type="file" accept=".xlsx" onChange={e => setFile(e.target.files?.[0] || null)} data-testid="payroll-import-file"/>
      <button onClick={load} className="border border-border px-3 py-2 text-sm" data-testid="payroll-import-preview">{t("payroll.preview")}</button>
      {preview && (
        <label className="block"><div className="text-[10px] uppercase tracking-[0.14em] text-muted-foreground">{t("payroll.sheet")}</div>
          <select value={sheet} onChange={e => setSheet(e.target.value)} className={field}>{preview.sheets.map(s => <option key={s.sheet} value={s.sheet}>{s.sheet} {s.month ? `(${s.month})` : ""}</option>)}</select>
        </label>
      )}
      {current && <div className="text-sm" data-testid="payroll-import-summary">{t("payroll.importSummary", { rows: current.row_count, matched: current.matched.length, unmatched: current.unmatched.length })}{current.month ? ` · ${t("payroll.importDetected", { month: current.month })}` : ""}</div>}
    </div>
  );
}

function fileToB64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1]);
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}
