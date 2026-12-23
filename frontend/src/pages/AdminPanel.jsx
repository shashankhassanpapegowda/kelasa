import { useEffect, useRef, useState } from "react";
import AppHeader from "@/components/AppHeader";
import OverviewTab from "@/components/admin/OverviewTab";
import LiveTab from "@/components/admin/LiveTab";
import TeamTab from "@/components/admin/TeamTab";
import LeaveTab from "@/components/admin/LeaveTab";
import OrgTab from "@/components/admin/OrgTab";
import CalendarTab from "@/components/admin/CalendarTab";
import NoticesTab from "@/components/admin/NoticesTab";
import ActivityTab from "@/components/admin/ActivityTab";
import BranchesTab from "@/components/admin/BranchesTab";
import GeofenceAlerts from "@/components/admin/GeofenceAlerts";
import AlertsTab from "@/components/admin/AlertsTab";
import SelfiesTab from "@/components/admin/SelfiesTab";
import CorrectionsTab from "@/components/admin/CorrectionsTab";
import MarkAttendanceTab from "@/components/admin/MarkAttendanceTab";
import SettingsTab from "@/components/admin/SettingsTab";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import PayrollTab from "@/components/admin/PayrollTab";
import TimingsTab from "@/components/admin/TimingsTab";
import ChatsTab from "@/components/admin/ChatsTab";
import DocumentsTab from "@/components/admin/DocumentsTab";
import AnomaliesTab from "@/components/admin/AnomaliesTab";
import AuditLogTab from "@/components/admin/AuditLogTab";
import { visibleAdminNav } from "@/lib/adminNav.mjs";
import { useI18n } from "@/lib/i18n";
import {
  Gauge, Broadcast, Users, AirplaneTilt, CalendarBlank, Megaphone, Buildings,
  ClockCounterClockwise, MapPinArea, BellRinging, Camera, PencilSimpleLine, GearSix,
  CurrencyInr, Clock, ChatsCircle, IdentificationCard, CaretLeft, CaretRight, ShieldWarning,
  ClipboardText,
} from "@phosphor-icons/react";

const ICONS = {
  overview: Gauge,
  live: Broadcast,
  team: Users,
  timings: Clock,
  leave: AirplaneTilt,
  calendar: CalendarBlank,
  notices: Megaphone,
  documents: IdentificationCard,
  chats: ChatsCircle,
  alerts: BellRinging,
  anomalies: ShieldWarning,
  audit: ClockCounterClockwise,
  corrections: PencilSimpleLine,
  mark: ClipboardText,
  selfies: Camera,
  branches: MapPinArea,
  org: Buildings,
  activity: ClockCounterClockwise,
  settings: GearSix,
  payroll: CurrencyInr,
  attendance: Gauge,
  people: Users,
};

const SECTION_ICONS = {
  attendance: Gauge,
  people: Users,
  payroll: CurrencyInr,
  documents: IdentificationCard,
  settings: GearSix,
};

function badgeFor(id, pendingLeave, pendingFix, openAnomalies) {
  if (id === "corrections" && pendingFix > 0) return { count: pendingFix, testid: "corrections-pending-badge" };
  if (id === "leave" && pendingLeave > 0) return { count: pendingLeave, testid: "leave-pending-badge" };
  if (id === "anomalies" && openAnomalies > 0) return { count: openAnomalies, testid: "anomalies-open-badge" };
  return null;
}

export default function AdminPanel() {
  const { user } = useAuth();
  const { t } = useI18n();
  const isAdmin = user?.role === "admin";
  const [tab, setTab] = useState(() => window.location.hash.replace("#", "") || "overview");
  const [pendingLeave, setPendingLeave] = useState(0);
  const [pendingFix, setPendingFix] = useState(0);
  const [openAnomalies, setOpenAnomalies] = useState(0);
  const [collapsed, setCollapsed] = useState(() => {
    try { return localStorage.getItem("kelasa-admin-nav") === "collapsed"; } catch { return false; }
  });
  const [mobileSection, setMobileSection] = useState(null);

  const refreshPending = () => {
    api.get("/admin/leave?status=pending")
      .then(r => setPendingLeave(r.data.pending_count || 0))
      .catch(() => {});
    api.get("/admin/regularizations?status=pending")
      .then(r => setPendingFix((r.data.items || []).length))
      .catch(() => {});
    api.get("/admin/anomalies/summary")
      .then(r => setOpenAnomalies(r.data.open_count || 0))
      .catch(() => {});
  };

  const firstSync = useRef(true);
  useEffect(() => {
    if (window.location.hash !== `#${tab}`) window.history[firstSync.current ? "replaceState" : "pushState"](null, "", `#${tab}`);
    firstSync.current = false;
  }, [tab]);
  useEffect(() => {
    const onHash = () => setTab(window.location.hash.replace("#", "") || "overview");
    window.addEventListener("hashchange", onHash);
    window.addEventListener("popstate", onHash);
    return () => { window.removeEventListener("hashchange", onHash); window.removeEventListener("popstate", onHash); };
  }, []);

  useEffect(() => { refreshPending(); }, [tab, isAdmin]);

  const sections = visibleAdminNav(isAdmin);
  const visibleIds = sections.flatMap(section => section.items.map(item => item.id));
  const active = sections.flatMap(section => section.items.map(item => ({ ...item, section }))).find(item => item.id === tab);

  useEffect(() => {
    if (user && tab && !visibleIds.includes(tab)) setTab("overview");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user, tab]);

  const openTab = (id) => {
    setTab(id);
    setMobileSection(null);
  };

  const toggleCollapsed = () => {
    setCollapsed(next => {
      const value = !next;
      try { localStorage.setItem("kelasa-admin-nav", value ? "collapsed" : "open"); } catch { /* private mode */ }
      return value;
    });
  };

  const itemButton = (item, compact) => {
    const Icon = ICONS[item.id] || Gauge;
    const current = tab === item.id;
    const badge = badgeFor(item.id, pendingLeave, pendingFix, openAnomalies);
    const label = item.id === "anomalies" ? t("nav.anomalies") : item.id === "audit" ? t("nav.audit") : item.id === "mark" ? t("nav.markAttendance") : item.label;
    return (
      <button key={item.id} type="button" onClick={() => openTab(item.id)} data-testid={`tab-${item.id}`} title={label}
        aria-current={current ? "page" : undefined}
        className={`relative flex items-center gap-2 rounded-none text-left transition-colors min-h-11 ${compact ? "justify-center px-2" : "px-3"} ${current ? "bg-foreground text-background" : "text-muted-foreground hover:bg-secondary hover:text-foreground"}`}>
        <Icon size={16} weight="bold" className="shrink-0"/>
        {!compact && <span className="text-sm truncate">{label}</span>}
        {badge && !compact && (
          <span className="ml-auto bg-danger text-white text-xs font-mono px-1.5 py-0.5" data-testid={badge.testid}>{badge.count}</span>
        )}
        {badge && compact && <span className="absolute top-1 right-1 w-2 h-2 rounded-full bg-danger" data-testid={badge.testid}/>}
      </button>
    );
  };

  return (
    <div className="min-h-screen bg-background flex flex-col">
      <AppHeader/>
      <div className="flex-1 flex">
        <aside className={`hidden lg:flex flex-col border-r border-border bg-card sticky top-16 h-[calc(100vh-4rem)] shrink-0 ${collapsed ? "w-[4.5rem]" : "w-60"}`} data-testid="admin-tabs">
          <nav className="flex-1 overflow-y-auto py-3">
            {sections.map(section => (
              <div key={section.id} className="mb-3" data-testid={`admin-section-${section.id}`}>
                {!collapsed && <div className="px-3 pb-1 text-xs font-semibold text-muted-foreground">{section.label}</div>}
                <div className={`flex flex-col ${collapsed ? "px-1.5 gap-1" : "px-2 gap-0.5"}`}>
                  {section.items.map(item => itemButton(item, collapsed))}
                </div>
              </div>
            ))}
          </nav>
          <button type="button" onClick={toggleCollapsed} data-testid="admin-nav-collapse"
            className="border-t border-border px-3 min-h-11 text-xs font-semibold text-muted-foreground hover:text-foreground inline-flex items-center gap-2">
            {collapsed ? <CaretRight size={14} weight="bold"/> : <><CaretLeft size={14} weight="bold"/> Collapse</>}
          </button>
        </aside>

        <main className="flex-1 min-w-0">
          <div className="px-4 sm:px-6 py-6 pb-[calc(6.5rem+env(safe-area-inset-bottom))] lg:pb-6">
            <div className="flex items-end justify-between gap-4 flex-wrap">
              <div className="min-w-0">
                <div className="label-overline" data-testid="admin-overline">
                  {isAdmin ? "Employee Management Console" : "Team Console"}
                </div>
                <h1 className="page-title">
                  {(active?.id === "anomalies" ? t("nav.anomalies") : active?.id === "audit" ? t("nav.audit") : active?.id === "mark" ? t("nav.markAttendance") : active?.label) || (isAdmin ? "Master Panel" : `${user?.name?.split(" ")[0]}'s Team`)}
                </h1>
                {active && (
                  <p className="text-xs text-muted-foreground mt-2" data-testid="admin-breadcrumb">{active.section.label} · {active.id === "anomalies" ? t("nav.anomalies") : active.id === "audit" ? t("nav.audit") : active.id === "mark" ? t("nav.markAttendance") : active.label}</p>
                )}
                {!isAdmin && (
                  <p className="text-xs text-muted-foreground mt-2 max-w-md">
                    You are seeing only the people you cover — your reportees plus your assigned branches and departments.
                  </p>
                )}
              </div>
            </div>

            <GeofenceAlerts onShowMap={() => openTab("live")}/>

            <div className="mt-6">
              {tab === "overview" && <OverviewTab/>}
              {tab === "live" && <LiveTab/>}
              {tab === "mark" && <MarkAttendanceTab/>}
              {tab === "team" && <TeamTab isAdmin={isAdmin} currentUserId={user?.user_id}/>}
              {tab === "timings" && <TimingsTab isAdmin={isAdmin} currentUserId={user?.user_id}/>}
              {tab === "leave" && <LeaveTab isAdmin={isAdmin} currentUserId={user?.user_id} onDecided={refreshPending}/>}
              {tab === "calendar" && <CalendarTab isAdmin/>}
              {tab === "notices" && <NoticesTab/>}
              {tab === "documents" && <DocumentsTab isAdmin={isAdmin}/>}
              {tab === "chats" && isAdmin && <ChatsTab/>}
              {tab === "branches" && isAdmin && <BranchesTab/>}
              {tab === "alerts" && <AlertsTab/>}
              {tab === "anomalies" && <AnomaliesTab onAcked={refreshPending}/>}
              {tab === "corrections" && <CorrectionsTab currentUserId={user?.user_id} onChange={refreshPending}/>}
              {tab === "selfies" && <SelfiesTab/>}
              {tab === "settings" && isAdmin && <SettingsTab/>}
              {tab === "org" && isAdmin && <OrgTab/>}
              {tab === "activity" && isAdmin && <ActivityTab/>}
              {tab === "audit" && isAdmin && <AuditLogTab/>}
              {tab === "payroll" && isAdmin && <PayrollTab/>}
            </div>
          </div>
        </main>
      </div>

      {mobileSection && (
        <button type="button" className="lg:hidden fixed inset-0 z-40 bg-black/30" aria-label="Close menu" onClick={() => setMobileSection(null)}/>
      )}
      {mobileSection && (
        <div className="lg:hidden fixed inset-x-0 z-50 border-t border-border bg-card max-h-[60vh] overflow-y-auto shadow-[0_-12px_30px_rgba(13,13,18,0.08)]" style={{ bottom: "calc(3.75rem + env(safe-area-inset-bottom))" }} data-testid="admin-mobile-drawer">
          {sections.filter(section => section.id === mobileSection).map(section => (
            <div key={section.id} className="p-3">
              <div className="label-overline mb-2">{section.label}</div>
              <div className="grid grid-cols-2 gap-2">
                {section.items.map(item => {
                  const Icon = ICONS[item.id] || Gauge;
                  const current = tab === item.id;
                  const badge = badgeFor(item.id, pendingLeave, pendingFix, openAnomalies);
                  const label = item.id === "anomalies" ? t("nav.anomalies") : item.id === "audit" ? t("nav.audit") : item.id === "mark" ? t("nav.markAttendance") : item.label;
                  return (
                    <button key={item.id} type="button" onClick={() => openTab(item.id)} data-testid={`mobile-tab-${item.id}`}
                      aria-current={current ? "page" : undefined}
                      className={`flex items-center gap-2 min-h-11 px-3 py-2 text-sm border border-border ${current ? "bg-foreground text-background border-foreground" : "bg-background"}`}>
                      <Icon size={16} weight="bold"/>
                      <span className="truncate">{label}</span>
                      {badge && <span className="ml-auto bg-danger text-white text-xs font-mono px-1.5 py-0.5">{badge.count}</span>}
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      )}

      <nav className="admin-mobile-bar lg:hidden fixed inset-x-0 bottom-0 z-50 border-t border-border bg-card grid" style={{ gridTemplateColumns: `repeat(${sections.length}, minmax(0, 1fr))` }} data-testid="admin-mobile-bar" aria-label="Console sections">
        {sections.map(section => {
          const Icon = SECTION_ICONS[section.id] || Gauge;
          const current = active?.section.id === section.id;
          const pending = section.items.some(item => badgeFor(item.id, pendingLeave, pendingFix, openAnomalies));
          return (
            <button key={section.id} type="button" data-testid={`admin-mobile-${section.id}`}
              onClick={() => {
                if (section.items.length === 1) openTab(section.items[0].id);
                else setMobileSection(open => open === section.id ? null : section.id);
              }}
              aria-current={current ? "page" : undefined}
              aria-expanded={section.items.length > 1 ? mobileSection === section.id : undefined}
              className={`relative flex flex-col items-center justify-center gap-0.5 px-1 ${current ? "text-foreground" : "text-muted-foreground"}`}>
              <Icon size={18} weight={current ? "fill" : "bold"}/>
              <span className="max-w-full px-0.5 text-center leading-tight">{section.short || section.label}</span>
              {pending && <span className="absolute top-1.5 right-[18%] w-2 h-2 rounded-full bg-danger"/>}
            </button>
          );
        })}
      </nav>
    </div>
  );
}
