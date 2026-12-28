import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { fmtAgo } from "@/lib/format";
import { geofenceAlertSignals, hideAcknowledged, pendingGeofenceAlerts } from "@/lib/geofenceAlerts.mjs";
import { Siren, SpeakerHigh, SpeakerSlash, Check, MapTrifold } from "@phosphor-icons/react";
import { useI18n } from "@/lib/i18n";
import { useAuth } from "@/lib/auth";
import OooAckDialog from "@/components/OooAckDialog";

const POLL_MS = 15000;

const beep = () => {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    [0, 0.25].forEach((t) => {
      const o = ctx.createOscillator(); const g = ctx.createGain();
      o.type = "square"; o.frequency.value = 880;
      g.gain.setValueAtTime(0.15, ctx.currentTime + t);
      g.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + t + 0.2);
      o.connect(g); g.connect(ctx.destination);
      o.start(ctx.currentTime + t); o.stop(ctx.currentTime + t + 0.2);
    });
  } catch { /* audio not available */ }
};

export default function GeofenceAlerts({ onShowMap }) {
  const { t } = useI18n();
  const { user } = useAuth();
  const [alerts, setAlerts] = useState([]);
  const [pendingAck, setPendingAck] = useState(null);
  const [acking, setAcking] = useState(false);
  const [muted, setMuted] = useState(() => localStorage.getItem("kelasa_alert_muted") === "1");
  const seen = useRef(null);
  const acked = useRef(new Set());

  useEffect(() => {
    const load = async () => {
      try {
        const { data } = await api.get("/admin/geofence-alerts");
        const active = hideAcknowledged(data.active || [], acked.current);
        const { fresh, escalated } = geofenceAlertSignals(seen.current, active);
        if (fresh.length || escalated.length) {
          if (localStorage.getItem("kelasa_alert_muted") !== "1") beep();
          fresh.forEach(a => toast.error(t("geo.left", { name: a.name })));
          escalated.forEach(a => toast.error(t("geo.still", { name: a.name, mins: a.minutes_outside })));
        }
        seen.current = new Map(active.map(a => [a.alert_id, a.escalation_level]));
        setAlerts(active);
      } catch { /* silent polling */ }
    };
    load();
    const id = setInterval(load, POLL_MS);
    return () => clearInterval(id);
  }, []);

  const toggleMute = () => {
    const next = !muted;
    setMuted(next);
    localStorage.setItem("kelasa_alert_muted", next ? "1" : "0");
    if (!next) beep();
  };

  const ack = async (a) => {
    setAcking(true);
    acked.current.add(a.alert_id);
    setAlerts(list => hideAcknowledged(list, acked.current));
    try {
      await api.post(`/admin/geofence-alerts/${a.alert_id}/ack`);
      setPendingAck(null);
    } catch (e) {
      acked.current.delete(a.alert_id);
      setAlerts(list => list.map(x => x.alert_id === a.alert_id ? { ...x, needs_attention: true } : x));
      toast.error(e?.response?.data?.detail || t("geo.ackFail"));
    } finally {
      setAcking(false);
    }
  };

  const pending = pendingGeofenceAlerts(alerts);
  if (!pending.length) return null;

  return (
    <div className="mt-6 border-2 border-danger bg-danger/5" data-testid="geofence-alerts">
      <div className="p-3 border-b border-danger/30 flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-danger">
          <Siren size={16} weight="fill" className="animate-pulse"/>
          <span className="label-overline text-danger">{t("geo.title", { count: pending.length })}</span>
        </div>
        <button onClick={toggleMute} className="text-[10px] label-overline inline-flex items-center gap-1 hover:text-foreground shrink-0" data-testid="geofence-alerts-mute">
          {muted ? <SpeakerSlash size={13} weight="bold"/> : <SpeakerHigh size={13} weight="bold"/>} {muted ? t("geo.soundOff") : t("geo.soundOn")}
        </button>
      </div>
      <div className="divide-y divide-[#FF3B30]/20">
        {pending.map(a => (
          <div key={a.alert_id} className="p-3 flex items-center justify-between gap-3 flex-wrap" data-testid={`geofence-alert-${a.alert_id}`}>
            <div className="min-w-0">
              <div className="text-sm font-medium flex items-center gap-2 flex-wrap">
                {a.name}
                {a.escalation_level > 0 && (
                  <span className="text-[9px] font-mono uppercase tracking-wider bg-danger text-white px-1.5 py-0.5" data-testid={`geofence-alert-escalated-${a.alert_id}`}>
                    {t("geo.stillBadge", { mins: a.minutes_outside })}
                  </span>
                )}
              </div>
              <div className="text-xs text-muted-foreground font-mono">
                {t("geo.detail", { metres: a.distance_m, branch: a.nearest_branch, left: fmtAgo(a.created_at, t), seen: fmtAgo(a.last_seen_at, t) })}
              </div>
            </div>
            <div className="flex items-center gap-3">
              <button onClick={onShowMap} className="text-[10px] label-overline inline-flex items-center gap-1 hover:text-primary" data-testid={`geofence-alert-map-${a.alert_id}`}>
                <MapTrifold size={12} weight="bold"/> {t("geo.map")}
              </button>
              <button onClick={() => setPendingAck(a)} className="text-[10px] label-overline inline-flex items-center gap-1 border border-border bg-card px-2 py-1 hover:border-foreground" data-testid={`geofence-alert-ack-${a.alert_id}`}>
                <Check size={12} weight="bold"/> {t("geo.ack")}
              </button>
            </div>
          </div>
        ))}
      </div>
      <OooAckDialog alert={pendingAck} role={user?.role} busy={acking} onClose={() => { if (!acking) setPendingAck(null); }} onConfirm={() => pendingAck && ack(pendingAck)}/>
    </div>
  );
}
