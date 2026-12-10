import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import AuthPhoto from "@/components/AuthPhoto";
import { fmtTime } from "@/lib/format";
import { Camera, CaretLeft, CaretRight } from "@phosphor-icons/react";
import { FaceVerifiedBadge } from "@/components/FaceVerified";
import { faceProof } from "@/lib/punchPhoto.mjs";

const retentionLine = (months) => {
  const n = Number.isFinite(Number(months)) ? Number(months) : 1;
  if (n <= 0) return "Check-in, check-out and break selfies are kept for the current calendar month, then deleted.";
  if (n === 1) return "Check-in, check-out and break selfies are kept for the current and previous calendar month, then deleted.";
  return `Check-in, check-out and break selfies are kept for the current month and the previous ${n} calendar months, then deleted.`;
};

const Shot = ({ path, label, time, purged, empty, verified, matchPercent, liveness }) => (
  <div className="flex-1 min-w-0">
    <div className="flex items-baseline justify-between mb-1">
      <span className="label-overline">{label}</span>
      {time && <span className="font-mono text-[11px] text-muted-foreground">{fmtTime(time)}</span>}
    </div>
    {path ? (
      <AuthPhoto path={path} className="w-full aspect-[4/3] object-cover bg-black" fallback={<div className="w-full aspect-[4/3] bg-secondary"/>}/>
    ) : verified && !purged ? (
      <div className="w-full aspect-[4/3] bg-[#E7F7EE] grid place-items-center px-2" data-testid="selfie-face-verified">
        <FaceVerifiedBadge matchPercent={matchPercent} liveness={liveness}/>
      </div>
    ) : (
      <div className="w-full aspect-[4/3] bg-secondary grid place-items-center text-[11px] text-muted-foreground text-center px-2 leading-snug">
        {purged && !path ? "Photo deleted after retention period" : (empty || (time ? "No photo" : "Not checked out"))}
      </div>
    )}
  </div>
);

const resumeEmpty = (b) => {
  if (!b.end) return "Still on break";
  if (!b.end_photo_path && !b.end_photo_purged && b.closed_without_selfie) return "Closed automatically — no resume selfie";
  return "No resume selfie";
};

export default function SelfiesTab() {
  const [data, setData] = useState({ items: [], total: 0, page: 1, page_size: 24, retention_months: 1 });
  const [employees, setEmployees] = useState([]);
  const [f, setF] = useState({ person: "", from: "", to: "", page: 1 });

  useEffect(() => {
    const params = new URLSearchParams({ page: f.page, ...(f.person ? { person: f.person } : {}),
      ...(f.from ? { from: f.from } : {}), ...(f.to ? { to: f.to } : {}) });
    api.get(`/admin/face-checks?${params}`).then(r => setData(r.data)).catch(() => toast.error("Failed to load selfies"));
  }, [f]);
  useEffect(() => { api.get("/admin/employees").then(r => setEmployees(r.data.employees || [])).catch(() => {}); }, []);

  const set = (patch) => setF({ ...f, page: 1, ...patch });
  const pages = Math.max(1, Math.ceil(data.total / data.page_size));

  return (
    <div className="border border-border bg-card" data-testid="selfies-tab">
      <div className="p-4 border-b border-border flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-2">
          <Camera size={16} weight="bold" className="text-primary"/>
          <span className="label-overline">Selfies</span>
          <span className="font-mono text-xs text-muted-foreground" data-testid="selfies-total">{data.total}</span>
        </div>
        <div className="flex items-center gap-2 flex-wrap text-sm">
          <select value={f.person} onChange={e => set({ person: e.target.value })} data-testid="selfies-person-filter"
            className="bg-background border border-border px-2 py-1.5">
            <option value="">Everyone</option>
            {employees.map(e => <option key={e.user_id} value={e.user_id}>{e.name || e.email}</option>)}
          </select>
          <input type="date" value={f.from} onChange={e => set({ from: e.target.value })} data-testid="selfies-from" className="bg-background border border-border px-2 py-1.5 font-mono"/>
          <input type="date" value={f.to} onChange={e => set({ to: e.target.value })} data-testid="selfies-to" className="bg-background border border-border px-2 py-1.5 font-mono"/>
        </div>
      </div>
      <div className="p-4 grid gap-4 md:grid-cols-2 xl:grid-cols-3" data-testid="selfies-list">
        {data.items.map(item => (
          <div key={item.record_id} className="border border-border p-3 space-y-3" data-testid={`selfie-card-${item.record_id}`}>
            <div className="flex items-baseline justify-between gap-2">
              <div className="font-medium truncate">{item.name}</div>
              <div className="font-mono text-xs text-muted-foreground">{item.date}</div>
            </div>
            <div className="flex gap-2">
              <Shot path={item.check_in_photo_path} label="In" time={item.check_in} purged={!!item.photos_purged_at && !item.check_in_photo_path} {...faceProof(item, "check_in")}/>
              <Shot path={item.check_out_photo_path} label="Out" time={item.check_out} purged={!!item.photos_purged_at && !item.check_out_photo_path && !!item.check_out} {...faceProof(item, "check_out")}/>
            </div>
            {(item.breaks || []).length > 0 && (
              <div className="space-y-2" data-testid={`selfie-breaks-${item.record_id}`}>
                {item.breaks.map((b, i) => (
                  <div key={b.break_id || i} className="flex gap-2">
                    <Shot path={b.start_photo_path} label={item.breaks.length > 1 ? `Break ${i + 1}` : "Break"} time={b.start} purged={b.start_photo_purged} empty="No photo" {...faceProof(b, "start")}/>
                    <Shot path={b.end_photo_path} label="Resume" time={b.end} purged={b.end_photo_purged} empty={resumeEmpty(b)} {...faceProof(b, "end")}/>
                  </div>
                ))}
              </div>
            )}
          </div>
        ))}
        {data.items.length === 0 && <div className="col-span-full p-8 text-center text-sm text-muted-foreground">No selfies in this range.</div>}
      </div>
      <div className="p-3 border-t border-border flex items-center justify-between text-xs text-muted-foreground">
        <span>{retentionLine(data.retention_months)}</span>
        <span className="inline-flex items-center gap-2">
          <button disabled={f.page <= 1} onClick={() => setF({ ...f, page: f.page - 1 })} data-testid="selfies-prev" className="p-1 disabled:opacity-30"><CaretLeft size={14}/></button>
          <span className="font-mono" data-testid="selfies-page">{f.page} / {pages}</span>
          <button disabled={f.page >= pages} onClick={() => setF({ ...f, page: f.page + 1 })} data-testid="selfies-next" className="p-1 disabled:opacity-30"><CaretRight size={14}/></button>
        </span>
      </div>
    </div>
  );
}
