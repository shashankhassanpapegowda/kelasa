import { useEffect, useRef, useState } from "react";
import AppHeader from "@/components/AppHeader";
import CelebrationsCard from "@/components/CelebrationsCard";
import ProfileNudge from "@/components/ProfileNudge";
import CelebrationBanner from "@/components/CelebrationBanner";
import MapView from "@/components/MapView";
import SelfieCapture from "@/components/SelfieCapture";
import AuthPhoto from "@/components/AuthPhoto";
import { FaceVerifiedBadge } from "@/components/FaceVerified";
import { faceProof } from "@/lib/punchPhoto.mjs";
import { faceEnrollmentRequired } from "@/lib/requiredSetup.mjs";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { useAuth } from "@/lib/auth";
import { getAccuratePosition, startLiveWatch } from "@/lib/geo";
import { decideSample } from "@/lib/trackSample.mjs";
import { startDutyWakeLock } from "@/lib/wakeLock.mjs";
import { Link } from "react-router-dom";
import AbsentToday from "@/components/AbsentToday";
import VisitLog, { VisitList } from "@/components/VisitLog";
import OfflineBanner from "@/components/OfflineBanner";
import { PhotoModal } from "@/components/admin/PhotoModal";
import { useI18n } from "@/lib/i18n";
import { useOfflinePunch } from "@/lib/offlinePunch";
import { Camera, Clock, Path as PathIcon, MapPin, ArrowsClockwise, GpsFix, WarningCircle, Coffee, ArrowCounterClockwise, Megaphone, PushPin } from "@phosphor-icons/react";

const distM = (a, b) => {
  const R = 6371000, rad = (d) => d * Math.PI / 180;
  const dLat = rad(b.lat - a.lat), dLng = rad(b.lng - a.lng);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
};

const zoneFor = (fence, pos) => {
  if (!fence || fence.field_staff || !fence.branches.length || !pos) return null;
  const slack = Math.min(pos.accuracy || 0, fence.tolerance_m);
  let best = null;
  for (const b of fence.branches) {
    const gap = distM(pos, b) - b.radius_m;
    if (!best || gap < best.gap) best = { name: b.name, gap, inside: gap <= slack };
  }
  return best;
};

const fmtTime = (iso, locale) => iso ? new Date(iso).toLocaleTimeString(locale, { hour: '2-digit', minute: '2-digit' }) : "—";
const fmtDate = (iso, locale) => iso ? new Date(iso).toLocaleDateString(locale, { day: '2-digit', month: 'short' }) : "—";
const fmtDuration = (mins) => {
  if (mins == null) return "—";
  const h = Math.floor(mins / 60); const m = mins % 60;
  return `${h}h ${m}m`;
};
const fmtAccuracy = (m) => {
  if (m == null) return "—";
  if (m < 1000) return `±${Math.round(m)}m`;
  return `±${(m/1000).toFixed(1)}km`;
};
const accClass = (m) => {
  if (m == null) return "text-muted-foreground";
  if (m > 200) return "text-[#FF3B30]";
  if (m > 100) return "text-yellow-600";
  return "text-[#00E676]";
};

export default function Dashboard() {
  const { user } = useAuth();
  const { t, locale } = useI18n();
  const { submitPunch } = useOfflinePunch();
  const [active, setActive] = useState(null);
  const [todayRecords, setTodayRecords] = useState([]);
  const [pings, setPings] = useState([]);
  const [visits, setVisits] = useState([]);
  const [history, setHistory] = useState([]);
  const [visitPhoto, setVisitPhoto] = useState(null);
  const [busy, setBusy] = useState(false);
  const [elapsed, setElapsed] = useState("00:00:00");
  const [faceOpen, setFaceOpen] = useState(false);
  const [faceMode, setFaceMode] = useState("in");
  const [pendingGeo, setPendingGeo] = useState(null);
  const [livePos, setLivePos] = useState(null);
  const [notice, setNotice] = useState(null);
  const [unreadNotices, setUnreadNotices] = useState(0);
  const [fence, setFence] = useState(null);
  const [profile, setProfile] = useState(null);
  const [todayTiming, setTodayTiming] = useState(null);
  const [zone, setZone] = useState(null);
  const pingTimer = useRef(null);
  const tickTimer = useRef(null);
  const liveStopRef = useRef(null);
  const wakeStopRef = useRef(null);
  const lastSentRef = useRef(null);
  const postingRef = useRef(false);
  const lastFixRef = useRef(null);
  const [screenOn, setScreenOn] = useState(false);


  const refresh = async () => {
    const [todayRes, loc, hist, visitRes] = await Promise.all([
      api.get("/attendance/today"),
      api.get("/location/today"),
      api.get("/attendance/me?limit=20"),
      api.get("/visits/me"),
    ]);
    setActive(todayRes.data.active);
    setTodayRecords(todayRes.data.today_records || []);
    setTodayTiming(todayRes.data.timing || null);
    setPings(loc.data.pings || []);
    setHistory(hist.data.records || []);
    setVisits(visitRes.data.visits || []);
  };

  useEffect(() => { refresh(); }, []);
  useEffect(() => {
    const onSynced = () => { refresh(); };
    window.addEventListener("kelasa-punches-synced", onSynced);
    return () => window.removeEventListener("kelasa-punches-synced", onSynced);
  }, []);

  useEffect(() => {
    api.get("/attendance/geofence").then(r => setFence(r.data)).catch(() => {});
    api.get("/profile/me").then(r => setProfile(r.data)).catch(() => {});
  }, []);

  useEffect(() => {
    api.get("/announcements")
      .then(r => {
        const items = r.data.announcements || [];
        setNotice(items.find(a => a.pinned) || items[0] || null);
        setUnreadNotices(r.data.unread_count || 0);
      })
      .catch(() => {});
  }, []);

  // Elapsed clock + live watcher when active
  useEffect(() => {
    if (pingTimer.current) { clearInterval(pingTimer.current); pingTimer.current = null; }
    if (tickTimer.current) { clearInterval(tickTimer.current); tickTimer.current = null; }
    if (liveStopRef.current) { liveStopRef.current(); liveStopRef.current = null; }
    if (wakeStopRef.current) { wakeStopRef.current(); wakeStopRef.current = null; }
    lastSentRef.current = null;
    postingRef.current = false;
    if (!active) { setElapsed("00:00:00"); setLivePos(null); setScreenOn(false); return; }

    const tick = () => {
      const start = new Date(active.check_in).getTime();
      const diff = Math.max(0, Math.floor((Date.now() - start) / 1000));
      const h = String(Math.floor(diff / 3600)).padStart(2, "0");
      const m = String(Math.floor((diff % 3600) / 60)).padStart(2, "0");
      const s = String(diff % 60).padStart(2, "0");
      setElapsed(`${h}:${m}:${s}`);
    };
    tick();
    tickTimer.current = setInterval(tick, 1000);

    if (!active.on_break) {
      // watchPosition while the page is open. Sample faster when the fix
      // actually moves, and hold the screen awake so the phone keeps GPS.
      wakeStopRef.current = startDutyWakeLock(setScreenOn);
      liveStopRef.current = startLiveWatch(async (p) => {
        setLivePos(p);
        if ((p.accuracy ?? 999) <= 150) lastFixRef.current = { ...p, at: Date.now() };
        const now = Date.now();
        const decision = decideSample(p, lastSentRef.current, now);
        if (decision.action !== "send" || postingRef.current) return;
        const previous = lastSentRef.current;
        const sent = { lat: p.lat, lng: p.lng, accuracy: p.accuracy, timestamp: p.timestamp, at: now };
        lastSentRef.current = sent;
        postingRef.current = true;
        try {
          await api.post("/location/ping", { lat: p.lat, lng: p.lng, accuracy: p.accuracy });
          const l = await api.get("/location/today");
          setPings(l.data.pings || []);
        } catch (e) {
          if (lastSentRef.current === sent) lastSentRef.current = previous;
          console.warn("ping failed", e?.response?.data?.detail || e.message);
        } finally {
          postingRef.current = false;
        }
      });
    } else {
      setScreenOn(false);
    }

    return () => {
      if (pingTimer.current) clearInterval(pingTimer.current);
      if (tickTimer.current) clearInterval(tickTimer.current);
      if (liveStopRef.current) liveStopRef.current();
      if (wakeStopRef.current) wakeStopRef.current();
    };
  }, [active?.record_id, active?.on_break]);

  const locationError = (e) => (/timeout/i.test(e?.message || "")
    ? t("dash.locTimeout")
    : (e?.message || t("dash.locFail")));

  const acquirePosition = async () => {
    const recent = lastFixRef.current;
    const g = recent && Date.now() - recent.at < 60000 && (recent.accuracy ?? 999) <= 150
      ? recent : await getAccuratePosition({ desiredAccuracy: 30, fallbackAccuracy: 150, maxWait: 15000 });
    if (g.accuracy > 200) {
      toast.warning(t("dash.lowGps", { m: Math.round(g.accuracy) }));
    }
    return g;
  };

  const startCheck = async (mode) => {
    setBusy(true);
    try {
      const g = await acquirePosition();
      const z = zoneFor(fence, g);
      setZone(z);
      if (z && !z.inside) {
        toast.error(t("dash.outsidePunch", { gap: Math.round(z.gap), name: z.name, mode: mode === "in" ? t("dash.modeIn") : t("dash.modeOut") }));
        return;
      }
      setPendingGeo(g);
      setFaceMode(mode);
      setFaceOpen(true);
    } catch (e) {
      toast.error(locationError(e));
    } finally {
      setBusy(false);
    }
  };

  const startBreak = async (action) => {
    setBusy(true);
    try {
      const g = await acquirePosition();
      setPendingGeo(g);
      setFaceMode(action === "start" ? "break_start" : "break_end");
      setFaceOpen(true);
    } catch (e) {
      toast.error(locationError(e));
    } finally {
      setBusy(false);
    }
  };

  const handleFaceCapture = async ({ image_b64 }) => {
    const type = faceMode === "in" ? "checkin" : faceMode === "out" ? "checkout" : faceMode;
    const result = await submitPunch({
      type, lat: pendingGeo.lat, lng: pendingGeo.lng, accuracy: pendingGeo.accuracy, image_b64,
    });
    if (result.queued) {
      toast.message(t("offline.saved"));
      setFaceOpen(false);
      setPendingGeo(null);
      return;
    }
    const res = { data: result.data };
    if (faceMode === "break_start" || faceMode === "break_end") {
      toast.success(faceMode === "break_start" ? t("dash.breakStarted") : t("dash.breakEnded"));
    } else if (faceMode === "in") {
      if (res.data.late_by_minutes > 0) toast.warning(t("dash.checkedInLate", { mins: res.data.late_by_minutes }));
      else toast.success(t("dash.checkedIn"));
    } else {
      toast.success(t("dash.checkedOut"));
    }
    setFaceOpen(false);
    setPendingGeo(null);
    await refresh();
  };

  const todayMinutes = todayRecords.reduce((acc, r) => acc + (r.net_work_minutes || r.duration_minutes || 0), 0);
  const todayBreakMinutes = todayRecords.reduce((acc, r) => acc + (r.total_break_minutes || 0), 0);
  const onBreak = !!active?.on_break;
  const lateBy = todayRecords[0]?.late_by_minutes ?? null;

  const faceCopy = {
    in: { title: t("face.inTitle"), subtitle: t("face.inSub"), cta: t("face.inCta") },
    out: { title: t("face.outTitle"), subtitle: t("face.outSub"), cta: t("face.outCta") },
    break_start: { title: t("face.breakStartTitle"), subtitle: t("face.breakStartSub"), cta: t("face.breakStartCta") },
    break_end: { title: t("face.breakEndTitle"), subtitle: t("face.breakEndSub"), cta: t("face.breakEndCta") },
  };
  const faceEnrolled = profile?.face_enrolled ?? user?.face_enrolled;

  return (
    <div className="min-h-screen bg-background flex flex-col">
      <AppHeader/>
      <main className="flex-1">
        <div className="px-4 sm:px-6 py-6">
          <div className="flex items-end justify-between gap-4 flex-wrap">
            <div>
              <div className="label-overline" data-testid="dashboard-overline">{t("dash.myDay")}</div>
              <h1 className="text-3xl sm:text-4xl font-semibold tracking-tight mt-1">{new Date().toLocaleDateString(locale, { weekday:'long', day:'2-digit', month:'long' })}</h1>
              {todayTiming ? (
                <div className="mt-2 text-xs font-mono text-muted-foreground" data-testid="today-timing">
                  {todayTiming.off || !todayTiming.working
                    ? t("dash.scheduledOff")
                    : <>{t("dash.todayTiming")} · <span className="text-foreground">{todayTiming.start}</span>{todayTiming.end ? ` – ${todayTiming.end}` : ""}
                      {todayTiming.break_minutes != null ? ` · ${t("dash.breakLimit")} ${todayTiming.break_minutes}m` : ""}
                      {todayTiming.grace_minutes != null ? ` · ${t("dash.lateAfter")} ${todayTiming.grace_minutes}m` : ""}</>}
                </div>
              ) : user?.shift_start && (
                <div className="mt-2 text-xs font-mono text-muted-foreground">
                  {t("dash.shift")} · <span className="text-foreground">{user.shift_start}</span>{user.shift_end ? ` – ${user.shift_end}` : ""} · {t("dash.breakLimitWord")} {user.break_max_minutes ?? 60}m
                </div>
              )}
            </div>
            <button onClick={refresh} className="text-xs label-overline flex items-center gap-2 hover:text-foreground" data-testid="refresh-btn">
              <ArrowsClockwise size={14} weight="bold"/> {t("common.refresh")}
            </button>
          </div>

          <CelebrationBanner/>
          {/* Status card */}
          {notice && (
            <div className="mt-6 border border-border bg-card p-4 flex items-start gap-3" data-testid="dashboard-notice">
              {notice.pinned ? <PushPin size={16} weight="fill" className="text-primary mt-0.5 shrink-0"/> : <Megaphone size={16} weight="bold" className="text-primary mt-0.5 shrink-0"/>}
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2 flex-wrap">
                  <div className="text-sm font-medium">{notice.title}</div>
                  {notice.unread && <span className="bg-[#FF3B30] text-white text-[9px] font-mono px-1.5 py-0.5" data-testid="dashboard-notice-unread">{t("notice.unread")}</span>}
                </div>
                {notice.body && <p className="text-sm text-muted-foreground mt-0.5 line-clamp-2">{notice.body}</p>}
                <div className="text-[10px] font-mono text-muted-foreground mt-1 flex items-center gap-2 flex-wrap">
                  <span>{notice.author_name}</span>
                  <Link to="/leave" className="underline" data-testid="notice-see-all">{t("dash.seeAll")}</Link>
                  {unreadNotices > (notice.unread ? 1 : 0) && (
                    <span data-testid="dashboard-notice-more">{t("notice.unreadCount", { count: unreadNotices })}</span>
                  )}
                  {notice.unread ? (
                    <button type="button" className="underline text-foreground" data-testid="dashboard-notice-ack"
                      onClick={async () => {
                        try {
                          const { data } = await api.post(`/announcements/${notice.announcement_id}/read`);
                          setNotice({ ...notice, unread: false, read_at: data.read_at });
                          setUnreadNotices(n => Math.max(0, n - 1));
                          toast.success(t("notice.acked"));
                        } catch { toast.error(t("notice.ackFail")); }
                      }}>{t("notice.ack")}</button>
                  ) : (
                    <span data-testid="dashboard-notice-read">{t("notice.acked")}</span>
                  )}
                </div>
              </div>
            </div>
          )}

          <div className="mt-6"><OfflineBanner detailed/></div>
          <div className="mt-6"><AbsentToday heading={t("dash.absent")}/></div>

          <div className="mt-6 grid lg:grid-cols-3 gap-0 border border-border bg-card">
            <div className="lg:col-span-2 p-6 sm:p-8 border-b lg:border-b-0 lg:border-r border-border">
              <div className="flex items-center gap-3 flex-wrap">
                <span className={`inline-block w-2.5 h-2.5 rounded-full ${onBreak ? "bg-yellow-400" : active ? "bg-[#00E676]" : "bg-[#52525B]"}`} data-testid="duty-indicator"/>
                <span className="label-overline" data-testid="duty-status">{onBreak ? t("dash.onBreak") : active ? t("dash.onDuty") : t("dash.offDuty")}</span>
                {livePos && !onBreak && (
                  <span className={`text-[10px] font-mono inline-flex items-center gap-1 ${accClass(livePos.accuracy)}`} data-testid="live-accuracy">
                    <GpsFix size={12} className="animate-pulse"/>
                    {livePos.accuracy > 50
                      ? t("dash.gpsWeak", { m: Math.round(livePos.accuracy) })
                      : t("dash.liveFix", { acc: fmtAccuracy(livePos.accuracy) })}
                  </span>
                )}
                {screenOn && !onBreak && (
                  <span className="text-[10px] font-mono text-muted-foreground" data-testid="screen-wake">{t("dash.screenOn")}</span>
                )}
                {lateBy > 0 && (
                  <span className="text-[10px] font-mono uppercase tracking-wider bg-[#FF3B30] text-white px-1.5 py-0.5">
                    {t("dash.lateBy", { mins: lateBy })}
                  </span>
                )}
              </div>
              <div className="mt-6 flex items-end gap-6 flex-wrap">
                <div>
                  <div className="label-overline mb-1">{t("dash.elapsed")}</div>
                  <div className="font-mono text-5xl font-semibold tracking-tight" data-testid="elapsed-time">{elapsed}</div>
                </div>
                {active && (
                  <div>
                    <div className="label-overline mb-1">{t("dash.started")}</div>
                    <div className="font-mono text-lg" data-testid="start-time">{fmtTime(active.check_in, locale)}</div>
                  </div>
                )}
                {active && (
                  <div>
                    <div className="label-overline mb-1">{t("dash.breaksToday")}</div>
                    <div className="font-mono text-lg" data-testid="break-total">{todayBreakMinutes}m</div>
                  </div>
                )}
              </div>

              <div className="mt-8 flex flex-wrap items-center gap-3">
                {!active ? (
                  <button onClick={() => startCheck("in")} disabled={busy} data-testid="check-in-btn"
                    className="bg-foreground text-background px-6 py-4 inline-flex items-center gap-3 hover:bg-primary disabled:opacity-50 transition-colors">
                    <Camera size={18} weight="bold"/>
                    <span className="font-medium">{t("dash.checkIn")}</span>
                  </button>
                ) : (
                  <>
                    <button onClick={() => startCheck("out")} disabled={busy || onBreak} data-testid="check-out-btn"
                      className="bg-[#FF3B30] text-white px-6 py-4 inline-flex items-center gap-3 hover:bg-[#d93128] disabled:opacity-50 transition-colors">
                      <Camera size={18} weight="bold"/>
                      <span className="font-medium">{t("dash.checkOut")}</span>
                    </button>
                    {!onBreak ? (
                      <button onClick={() => startBreak("start")} disabled={busy} data-testid="break-start-btn"
                        className="border border-border bg-card px-5 py-4 inline-flex items-center gap-2 hover:bg-secondary disabled:opacity-50">
                        <Coffee size={16} weight="bold"/>
                        <span className="font-medium">{t("dash.startBreak")}</span>
                      </button>
                    ) : (
                      <button onClick={() => startBreak("end")} disabled={busy} data-testid="break-end-btn"
                        className="bg-yellow-400 text-black px-5 py-4 inline-flex items-center gap-2 hover:bg-yellow-300 disabled:opacity-50">
                        <ArrowCounterClockwise size={16} weight="bold"/>
                        <span className="font-medium">{t("dash.endBreak")}</span>
                      </button>
                    )}
                  </>
                )}
                {busy && <div className="loading-bar w-full mt-2"/>}
              </div>
              {user && faceEnrollmentRequired({ role: user.role }) && faceEnrolled === false && (
                <Link to="/profile" className="mt-4 inline-flex text-sm text-muted-foreground hover:text-foreground" data-testid="enroll-face-prompt">
                  {t("face.enrollPrompt")}
                </Link>
              )}
              {fence && (
                <div className="mt-4 text-xs font-mono flex items-center gap-1.5" data-testid="geofence-zone">
                  <MapPin size={13} weight="bold" className={zone ? (zone.inside ? "text-[#00E676]" : "text-[#FF3B30]") : "text-muted-foreground"}/>
                  {fence.field_staff
                    ? <span className="text-muted-foreground">{t("dash.fieldStaff")}</span>
                    : !fence.branches.length
                      ? <span className="text-muted-foreground">{t("dash.noBranch")}</span>
                      : zone
                        ? zone.inside
                          ? <span className="text-[#00E676]">{t("dash.inside", { name: zone.name })}</span>
                          : <span className="text-[#FF3B30]">{t("dash.outside", { gap: Math.round(zone.gap), name: zone.name })}</span>
                        : <span className="text-foreground/80" data-testid="geofence-allowed-branches">{t("dash.canCheckIn", { names: fence.branches.map(b => b.name).join(", ") })}</span>}
                </div>
              )}
              <p className="mt-3 text-xs text-muted-foreground flex items-start gap-1.5 max-w-md">
                <WarningCircle size={14} weight="bold" className="mt-0.5 shrink-0"/>
                <span>{t("dash.selfieHint")}</span>
              </p>
            </div>

            <div className="grid grid-cols-2 lg:grid-cols-1">
              <Stat label={t("dash.sessions")} value={todayRecords.length} testid="stat-sessions"/>
              <Stat label={t("dash.netWork")} value={fmtDuration(todayMinutes)} testid="stat-worked"/>
              <Stat label={t("dash.pings")} value={pings.length} testid="stat-pings" full/>
            </div>
          </div>

          <div className="mt-6 grid lg:grid-cols-2 gap-6 items-start">
            <VisitLog active={active} acquirePosition={acquirePosition} onLogged={() => refresh()}/>
            <div className="border border-border bg-card">
              <div className="p-4 border-b border-border"><span className="label-overline">{t("visit.today")}</span></div>
              <VisitList visits={visits} onOpenPhoto={(v) => setVisitPhoto({ path: v.photo_path, label: t("visit.title"), record: v, kind: "visit" })}/>
            </div>
          </div>

          <ProfileNudge profile={profile}/>
          <CelebrationsCard/>

          {/* Map + history */}
          <div className="mt-6 grid lg:grid-cols-3 gap-0 border border-border bg-card">
            <div className="lg:col-span-2 border-b lg:border-b-0 lg:border-r border-border">
              <div className="p-4 flex items-center justify-between border-b border-border">
                <div className="flex items-center gap-2">
                  <PathIcon size={16} weight="bold" className="text-primary"/>
                  <span className="label-overline">{t("dash.route")}</span>
                </div>
                <span className="font-mono text-xs text-muted-foreground">{t("dash.points", { count: pings.length })}</span>
              </div>
              <div className="h-[420px]">
                {pings.length === 0 && visits.length === 0 ? (
                  <div className="h-full grid place-items-center text-sm text-muted-foreground p-6 text-center">
                    <div>
                      <MapPin size={28} weight="thin" className="mx-auto mb-3 opacity-50"/>
                      {t("dash.noRoute")}
                    </div>
                  </div>
                ) : <MapView pings={pings} visits={visits} onOpenVisit={(v) => v.photo_path && setVisitPhoto({ path: v.photo_path, label: t("visit.title"), record: v, kind: "visit" })}/>}
              </div>
            </div>

            <div>
              <div className="p-4 flex items-center justify-between border-b border-border">
                <div className="flex items-center gap-2">
                  <Clock size={16} weight="bold" className="text-primary"/>
                  <span className="label-overline">{t("dash.recent")}</span>
                </div>
              </div>
              <div className="divide-y divide-border max-h-[420px] overflow-y-auto" data-testid="history-list">
                {history.length === 0 && <div className="p-6 text-sm text-muted-foreground">{t("dash.noHistory")}</div>}
                {history.map(r => {
                  const proof = faceProof(r, "check_in");
                  const outProof = faceProof(r, "check_out");
                  return (
                  <div key={r.record_id} className="p-4 flex items-center gap-3">
                    {proof.verified ? (
                      <FaceVerifiedBadge matchPercent={proof.matchPercent} liveness={proof.liveness}/>
                    ) : (
                      <AuthPhoto path={proof.path} className="w-12 h-12 object-cover border border-border"
                        fallback={<div className="w-12 h-12 bg-secondary border border-border"/>}/>
                    )}
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2 flex-wrap">
                        <div className="text-sm font-medium">{fmtDate(r.check_in, locale)}</div>
                        {r.late_by_minutes > 0 && <span className="text-[9px] font-mono uppercase bg-[#FF3B30]/15 text-[#FF3B30] px-1">+{r.late_by_minutes}m</span>}
                        {r.over_break && <span className="text-[9px] font-mono uppercase bg-yellow-500/20 text-yellow-700 px-1">{t("day.overBreak")}</span>}
                        {r.offline_synced && <span className="text-[9px] font-medium bg-[#EDE9FE] text-[#5B21B6] px-1">{t("offline.badge")}</span>}
                      </div>
                      <div className="font-mono text-xs text-muted-foreground mt-0.5">
                        {fmtTime(r.check_in, locale)} → {r.check_out ? fmtTime(r.check_out, locale) : t("dash.active")}
                        {r.total_break_minutes > 0 && <span> · {r.total_break_minutes}m</span>}
                      </div>
                      {outProof.verified && (
                        <div className="mt-1"><FaceVerifiedBadge matchPercent={outProof.matchPercent} liveness={outProof.liveness}/></div>
                      )}
                    </div>
                    <div className="text-right">
                      <div className="font-mono text-sm font-semibold">{fmtDuration(r.net_work_minutes ?? r.duration_minutes)}</div>
                      <div className="text-[10px] label-overline mt-0.5">{r.status}</div>
                    </div>
                  </div>
                  );
                })}
              </div>
            </div>
          </div>
        </div>
      </main>

      <SelfieCapture
        open={faceOpen}
        title={faceCopy[faceMode].title}
        subtitle={faceCopy[faceMode].subtitle}
        cta={faceCopy[faceMode].cta}
        onClose={() => { setFaceOpen(false); setPendingGeo(null); }}
        onCapture={handleFaceCapture}
      />
      <PhotoModal data={visitPhoto} onClose={() => setVisitPhoto(null)}/>
    </div>
  );
}

const Stat = ({ label, value, testid, full }) => (
  <div className={`p-6 border-b border-border lg:border-b ${full ? "col-span-2 lg:col-span-1" : ""}`}>
    <div className="label-overline mb-2">{label}</div>
    <div className="stat-value" data-testid={testid}>{value}</div>
  </div>
);
