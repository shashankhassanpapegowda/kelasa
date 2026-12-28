import { useEffect, useState } from "react";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import AuthPhoto from "@/components/AuthPhoto";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { SignOut, Gauge, MapTrifold, ChartBar, AirplaneTilt, Lock, UserCircle, HandHeart, CalendarDots, CurrencyInr, Users, ClipboardText } from "@phosphor-icons/react";
import LanguageToggle from "@/components/LanguageToggle";
import OfflineBanner from "@/components/OfflineBanner";
import { useI18n } from "@/lib/i18n";

export default function AppHeader() {
  const { user, logout } = useAuth();
  const { t } = useI18n();
  const loc = useLocation();
  const [unread, setUnread] = useState(0);
  useEffect(() => {
    const load = () => {
      if (document.hidden) return;
      api.get("/wishes/unread-count").then(r => setUnread(r.data.unread || 0)).catch(() => {});
    };
    load();
    const onPeopleOrWishes = loc.pathname === "/directory" || loc.pathname === "/wishes";
    const id = setInterval(load, onPeopleOrWishes ? 30000 : 60000);
    const onVis = () => { if (!document.hidden) load(); };
    document.addEventListener("visibilitychange", onVis);
    window.addEventListener("kelasa-wishes-read", load);
    return () => {
      clearInterval(id);
      document.removeEventListener("visibilitychange", onVis);
      window.removeEventListener("kelasa-wishes-read", load);
    };
  }, [loc.pathname]);
  const navigate = useNavigate();
  const isManager = user?.role === "admin" || user?.role === "sub_admin";

  const roleLabel = t(`role.${user?.role}`) === `role.${user?.role}`
    ? String(user?.role || "").replace("_", "-")
    : t(`role.${user?.role}`);

  return (
    <header className="bg-card border-b border-border sticky top-0 z-30">
      <div className="kelasa-header">
        <Link to={isManager ? "/admin" : "/dashboard"} className="kelasa-brand flex items-center gap-2 min-h-11" data-testid="brand-link">
          <img
            src="/icons/logo-black.png"
            alt="Gyarahalli Thammayya Groups"
            className="brand-logo w-10 h-10 object-contain shrink-0"
          />
          <div className="flex flex-col leading-tight min-w-0">
            <span className="text-base font-semibold leading-none truncate" style={{ fontFamily: "'Hubballi', sans-serif" }}>ಕೆಲಸ</span>
            <span className="text-xs text-muted-foreground">Kelasa</span>
          </div>
        </Link>

        <nav className="kelasa-nav" aria-label="Main">
          {isManager && (
            <>
              <NavLink to="/admin" current={loc.pathname.startsWith("/admin") && loc.pathname !== "/admin/reports"} icon={<Gauge size={16} weight="bold"/>} label={t("nav.console")} testid="nav-admin"/>
              <NavLink to="/admin/reports" current={loc.pathname === "/admin/reports"} icon={<ChartBar size={16} weight="bold"/>} label={t("nav.reports")} testid="nav-reports"/>
            </>
          )}
          <NavLink to="/dashboard" current={loc.pathname === "/dashboard"} icon={<MapTrifold size={16} weight="bold"/>} label={t("nav.myDay")} testid="nav-my-day"/>
          {user?.role === "employee" && user?.can_mark_proxy_attendance && (
            <NavLink to="/mark-attendance" current={loc.pathname === "/mark-attendance"} icon={<ClipboardText size={16} weight="bold"/>} label={t("nav.markAttendance")} testid="nav-mark-attendance"/>
          )}
          <NavLink to="/calendar" current={loc.pathname === "/calendar"} icon={<CalendarDots size={16} weight="bold"/>} label={t("nav.calendar")} testid="nav-calendar"/>
          <NavLink to="/leave" current={loc.pathname === "/leave"} icon={<AirplaneTilt size={16} weight="bold"/>} label={t("nav.leave")} testid="nav-leave"/>
          <NavLink to="/directory" current={loc.pathname === "/directory"} icon={<Users size={16} weight="bold"/>} label={t("nav.people")} testid="nav-people"/>
          <NavLink to="/wishes" current={loc.pathname === "/wishes"} icon={<span className="relative"><HandHeart size={16} weight="bold"/>{unread > 0 && <span className="absolute -top-1.5 -right-2 min-w-[16px] h-4 px-0.5 rounded-full bg-danger text-white text-xs font-mono grid place-items-center" data-testid="wishes-unread-badge">{unread}</span>}</span>} label={t("nav.wishes")} testid="nav-wishes"/>
          <NavLink to="/profile" current={loc.pathname === "/profile"} icon={<UserCircle size={16} weight="bold"/>} label={t("nav.profile")} testid="nav-profile"/>
          {user?.role === "employee" && (
            <NavLink to="/salary" current={loc.pathname === "/salary"} icon={<CurrencyInr size={16} weight="bold"/>} label={t("nav.salary")} testid="nav-salary"/>
          )}
        </nav>

        <div className="kelasa-actions flex items-center gap-1">
          <Link to="/profile" className="hidden lg:flex items-center gap-2 min-h-11 px-1" data-testid="header-profile-link">
            <AuthPhoto key={user?.avatar_path || "none"} path={user?.avatar_path} title={user?.name} className="w-8 h-8 rounded-full object-cover border border-border"
              fallback={<div className="w-8 h-8 rounded-full bg-secondary grid place-items-center text-xs font-medium">{user?.name?.[0]}</div>}/>
            <div className="leading-tight max-w-[10rem]">
              <div className="text-sm font-medium truncate" data-testid="user-name">{user?.name}</div>
              <div className="text-xs text-muted-foreground truncate capitalize" data-testid="user-role">{roleLabel}</div>
            </div>
          </Link>
          <Link
            to="/change-password"
            data-testid="nav-change-password"
            title={t("nav.changePassword")}
            aria-label={t("nav.changePassword")}
            className="icon-btn"
          >
            <Lock size={16} weight="bold"/>
            <span className="hidden xl:inline">{t("nav.password")}</span>
          </Link>
          <LanguageToggle/>
          <button
            onClick={async () => { await logout(); navigate("/", { replace: true }); }}
            data-testid="logout-button"
            aria-label={t("nav.signOut")}
            className="icon-btn"
          >
            <SignOut size={16} weight="bold"/>
            <span className="hidden xl:inline">{t("nav.signOut")}</span>
          </button>
        </div>
      </div>
      <OfflineBanner/>
    </header>
  );
}

const NavLink = ({ to, current, icon, label, testid }) => (
  <Link
    to={to}
    data-testid={testid}
    aria-current={current ? "page" : undefined}
    className={`kelasa-navlink ${current ? "is-current" : ""}`}
  >
    {icon}
    <span>{label}</span>
  </Link>
);
