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
import SettingsTab from "@/components/admin/SettingsTab";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import PayrollTab from "@/components/admin/PayrollTab";
import TimingsTab from "@/components/admin/TimingsTab";
import ChatsTab from "@/components/admin/ChatsTab";
import DocumentsTab from "@/components/admin/DocumentsTab";
import { Gauge, Broadcast, Users, AirplaneTilt, CalendarBlank, Megaphone, Buildings, ClockCounterClockwise, MapPinArea, BellRinging, Camera, PencilSimpleLine, GearSix, CurrencyInr, Clock, ChatsCircle, IdentificationCard } from "@phosphor-icons/react";

const TABS = [
  { id: "overview", label: "Overview", icon: Gauge },
  { id: "live", label: "Live Map", icon: Broadcast },
  { id: "team", label: "Team", icon: Users },
  { id: "timings", label: "Timings", icon: Clock },
  { id: "leave", label: "Leave", icon: AirplaneTilt },
  { id: "calendar", label: "Holidays", icon: CalendarBlank },
  { id: "notices", label: "Notices", icon: Megaphone },
  { id: "documents", label: "Documents", icon: IdentificationCard },
  { id: "chats", label: "Chats", icon: ChatsCircle, adminOnly: true },
  { id: "alerts", label: "Alerts", icon: BellRinging },
  { id: "corrections", label: "Corrections", icon: PencilSimpleLine, adminOnly: true },
  { id: "selfies", label: "Selfies", icon: Camera },
  { id: "branches", label: "Branches", icon: MapPinArea, adminOnly: true },
  { id: "org", label: "Organisation", icon: Buildings, adminOnly: true },
  { id: "activity", label: "Activity", icon: ClockCounterClockwise, adminOnly: true },
  { id: "settings", label: "Settings", icon: GearSix, adminOnly: true },
  { id: "payroll", label: "Payroll", icon: CurrencyInr, adminOnly: true },
];

export default function AdminPanel() {
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const [tab, setTab] = useState(() => window.location.hash.replace("#", "") || "overview");
  const [pendingLeave, setPendingLeave] = useState(0);
  const [pendingFix, setPendingFix] = useState(0);

  const refreshPending = () => {
    api.get("/admin/leave?status=pending")
      .then(r => setPendingLeave(r.data.pending_count || 0))
      .catch(() => {});
    if (isAdmin) {
      api.get("/admin/regularizations?status=pending")
        .then(r => setPendingFix((r.data.items || []).length))
        .catch(() => {});
    }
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

  const visible = TABS.filter(t => isAdmin || !t.adminOnly);

  useEffect(() => {
    if (user && !visible.some(t => t.id === tab)) setTab("overview");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user, tab]);

  return (
    <div className="min-h-screen bg-background flex flex-col">
      <AppHeader/>
      <main className="flex-1">
        <div className="px-4 sm:px-6 py-6">
          <div className="flex items-end justify-between gap-4 flex-wrap">
            <div>
              <div className="label-overline" data-testid="admin-overline">
                {isAdmin ? "Employee Management Console" : "Team Console"}
              </div>
              <h1 className="text-3xl sm:text-4xl font-semibold tracking-tight mt-1">
                {isAdmin ? "Master Panel" : `${user?.name?.split(" ")[0]}'s Team`}
              </h1>
              {!isAdmin && (
                <p className="text-xs text-muted-foreground mt-2 max-w-md">
                  You are seeing only the people you cover — your reportees plus your assigned branches and departments.
                </p>
              )}
            </div>
          </div>

          <GeofenceAlerts onShowMap={() => setTab("live")}/>

          <div className="mt-6 flex items-center gap-1 overflow-x-auto border-b border-border pb-px" data-testid="admin-tabs">
            {visible.map(t => {
              const Icon = t.icon;
              const active = tab === t.id;
              return (
                <button key={t.id} onClick={() => setTab(t.id)} data-testid={`tab-${t.id}`}
                  className={`relative flex items-center gap-2 px-4 py-3 text-xs uppercase tracking-[0.15em] whitespace-nowrap border-b-2 transition-colors ${active ? "border-foreground text-foreground" : "border-transparent text-muted-foreground hover:text-foreground"}`}>
                  <Icon size={15} weight="bold"/>
                  {t.label}
                  {t.id === "corrections" && pendingFix > 0 && (
                    <span className="ml-1 bg-[#FF3B30] text-white text-[9px] font-mono px-1.5 py-0.5" data-testid="corrections-pending-badge">{pendingFix}</span>
                  )}
                  {t.id === "leave" && pendingLeave > 0 && (
                    <span className="ml-1 bg-[#FF3B30] text-white text-[9px] font-mono px-1.5 py-0.5" data-testid="leave-pending-badge">{pendingLeave}</span>
                  )}
                </button>
              );
            })}
          </div>

          <div className="mt-6">
            {tab === "overview" && <OverviewTab/>}
            {tab === "live" && <LiveTab/>}
            {tab === "team" && <TeamTab isAdmin={isAdmin} currentUserId={user?.user_id}/>}
            {tab === "timings" && <TimingsTab isAdmin={isAdmin} currentUserId={user?.user_id}/>}
            {tab === "leave" && <LeaveTab isAdmin={isAdmin} currentUserId={user?.user_id} onDecided={refreshPending}/>}
            {tab === "calendar" && <CalendarTab isAdmin/>}
            {tab === "notices" && <NoticesTab/>}
            {tab === "documents" && <DocumentsTab isAdmin={isAdmin}/>}
            {tab === "chats" && isAdmin && <ChatsTab/>}
            {tab === "branches" && isAdmin && <BranchesTab/>}
            {tab === "alerts" && <AlertsTab/>}
            {tab === "corrections" && isAdmin && <CorrectionsTab onChange={refreshPending}/>}
            {tab === "selfies" && <SelfiesTab/>}
            {tab === "settings" && isAdmin && <SettingsTab/>}
            {tab === "org" && isAdmin && <OrgTab/>}
            {tab === "activity" && isAdmin && <ActivityTab/>}
            {tab === "payroll" && isAdmin && <PayrollTab/>}
          </div>
        </div>
      </main>
    </div>
  );
}
