import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/lib/api";
import { toast } from "sonner";
import { useAuth } from "@/lib/auth";
import AppHeader from "@/components/AppHeader";
import AuthPhoto from "@/components/AuthPhoto";
import WishDialog from "@/components/WishDialog";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Briefcase, Cake, CheckCircle, ChatCircle, HandHeart, Heart, MagnifyingGlass, Phone, EnvelopeSimple } from "@phosphor-icons/react";
import { useI18n } from "@/lib/i18n";
import { EmptyState, LoadingBlock } from "@/components/ui/chrome";
import CallButtons from "@/components/CallButtons";
import CallQualityPicker from "@/components/CallQualityPicker";
import { useCalls } from "@/lib/CallProvider";

const KIND = {
  birthday: { label: "Birthday", icon: Cake, color: "#FF3B30" },
  wedding_anniversary: { label: "Wedding anniversary", icon: Heart, color: "#E91E63" },
  work_anniversary: { label: "Work anniversary", icon: Briefcase, color: "#0047FF" },
};

const selectCls = "bg-background border border-border px-2 py-2 text-sm";

export default function DirectoryPage() {
  const { user } = useAuth();
  const { t } = useI18n();
  const calls = useCalls();
  const [q, setQ] = useState("");
  const [site, setSite] = useState("");
  const [department, setDepartment] = useState("");
  const [data, setData] = useState(null);
  const [openId, setOpenId] = useState(null);
  const [profile, setProfile] = useState(null);
  const [celebrations, setCelebrations] = useState([]);
  const [wishing, setWishing] = useState(null);

  useEffect(() => {
    const handle = setTimeout(() => {
      const params = {};
      if (q.trim()) params.q = q.trim();
      if (site) params.site = site;
      if (department) params.department = department;
      api.get("/directory", { params })
        .then(r => setData(r.data))
        .catch(() => { setData({ people: [], branches: [], departments: [] }); toast.error(t("dir.loadFail")); });
    }, 250);
    return () => clearTimeout(handle);
  }, [q, site, department]);

  useEffect(() => {
    api.get("/celebrations?days=0").then(r => setCelebrations(r.data.celebrations || [])).catch(() => setCelebrations([]));
  }, []);

  const openPerson = (person) => {
    setOpenId(person.user_id);
    setProfile(null);
    api.get(`/directory/${person.user_id}`)
      .then(r => setProfile(r.data))
      .catch(() => { setOpenId(null); toast.error(t("dir.missing")); });
  };

  const people = data?.people || [];
  const sections = groupPeople(people);
  const intro = user?.role === "admin" ? t("dir.adminIntro") : t("dir.intro");

  return (
    <div className="min-h-screen bg-background">
      <AppHeader/>
      <main className="max-w-[1100px] mx-auto px-4 sm:px-6 lg:px-8 py-8" data-testid="directory-page">
        <div className="label-overline">{t("dir.overline")}</div>
        <h1 className="page-title">{t("dir.title")}</h1>
        <p className="text-sm text-muted-foreground mt-2 max-w-xl">{intro}</p>
        {calls?.quality && (
          <div className="mt-3">
            <CallQualityPicker
              audio={calls.quality.audio}
              video={calls.quality.video}
              onChange={calls.setQuality}
              testid="directory-quality"
            />
          </div>
        )}

        <div className="mt-6 flex flex-col sm:flex-row gap-2">
          <div className="relative flex-1">
            <MagnifyingGlass size={14} weight="bold" className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground"/>
            <input value={q} onChange={e => setQ(e.target.value)} placeholder={t("dir.search")} data-testid="directory-search"
              className="w-full bg-card border border-border pl-8 pr-3 py-2 text-sm"/>
          </div>
          <select value={site} onChange={e => setSite(e.target.value)} data-testid="directory-branch-filter" className={selectCls}>
            <option value="">{t("dir.allBranches")}</option>
            {(data?.branches || []).map(name => <option key={name} value={name}>{name}</option>)}
          </select>
          <select value={department} onChange={e => setDepartment(e.target.value)} data-testid="directory-department-filter" className={selectCls}>
            <option value="">{t("dir.allDepts")}</option>
            {(data?.departments || []).map(name => <option key={name} value={name}>{name}</option>)}
          </select>
        </div>

        {!data ? <div className="mt-8"><LoadingBlock label={t("common.loading")}/></div> : people.length === 0 ? (
          <EmptyState testid="directory-empty" className="mt-8 border border-border bg-card">{t("dir.empty")}</EmptyState>
        ) : (
          <div className="mt-8 space-y-8">
            {sections.map(section => (
              <section key={section.title}>
                <div className="flex items-baseline justify-between gap-3 mb-3">
                  <h2 className="text-lg font-semibold">{section.key === "company" ? t("dir.company") : section.title}</h2>
                  <span className="font-mono text-xs text-muted-foreground">{section.people.length}</span>
                </div>
                <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-3">
                  {section.people.map(person => (
                    <PersonCard key={person.user_id} person={person} onOpen={() => openPerson(person)}/>
                  ))}
                </div>
              </section>
            ))}
          </div>
        )}
      </main>

      <Sheet open={!!openId} onOpenChange={(open) => { if (!open) { setOpenId(null); setProfile(null); } }}>
        <SheetContent className="w-full sm:max-w-md overflow-y-auto" data-testid="directory-sheet">
          {profile ? (
            <PersonSheet
              profile={profile}
              me={user?.user_id}
              celebrations={celebrations}
              onWish={setWishing}
            />
          ) : (
            <SheetHeader>
              <SheetTitle>{t("dir.title")}</SheetTitle>
              <SheetDescription>{t("dir.loading")}</SheetDescription>
            </SheetHeader>
          )}
        </SheetContent>
      </Sheet>
      {wishing && (
        <WishDialog c={wishing} onClose={() => setWishing(null)} onSent={(wish) => {
          setCelebrations(list => list.map(c => (
            c.user_id === wishing.user_id && c.kind === wishing.kind ? { ...c, my_wish_id: wish.wish_id } : c
          )));
          setWishing(null);
        }}/>
      )}
    </div>
  );
}

function groupPeople(people) {
  const company = people.filter(p => !p.site);
  const bySite = new Map();
  people.forEach(person => {
    if (!person.site) return;
    if (!bySite.has(person.site)) bySite.set(person.site, []);
    bySite.get(person.site).push(person);
  });
  const sections = [];
  if (company.length) sections.push({ title: "Company", key: "company", people: company });
  bySite.forEach((list, title) => sections.push({ title, people: list }));
  return sections;
}

function PersonCard({ person, onOpen }) {
  const { t } = useI18n();
  const celebrating = person.celebrating || [];
  return (
    <div role="button" tabIndex={0} onClick={onOpen} onKeyDown={e => e.key === "Enter" && onOpen()} data-testid={`directory-card-${person.user_id}`}
      className="text-left border border-border bg-card p-3 flex flex-col gap-2 hover:border-foreground transition-colors min-w-0 cursor-pointer">
      <span className="flex items-center gap-3 min-w-0">
        <AuthPhoto path={person.avatar_path} title={person.name} className="w-12 h-12 rounded-full object-cover border border-border shrink-0"
          fallback={<div className="w-12 h-12 rounded-full bg-secondary grid place-items-center text-sm font-medium">{person.name?.[0] || "?"}</div>}/>
        <span className="min-w-0 flex-1">
          <span className="flex items-center gap-1.5">
            <span className="text-sm font-medium truncate">{person.name || t("dir.unnamed")}</span>
            {person.role === "admin" && <span className="text-[9px] font-medium bg-foreground text-background px-1 py-0.5 shrink-0">{t("dir.admin")}</span>}
          </span>
          <span className="block text-xs text-muted-foreground truncate">{[person.designation, person.department].filter(Boolean).join(" · ") || "—"}</span>
          {celebrating.length > 0 && (
            <span className="mt-1 flex flex-wrap gap-1">
              {celebrating.map(kind => {
                const meta = KIND[kind];
                if (!meta) return null;
                const Icon = meta.icon;
                return <span key={kind} className="text-[10px] inline-flex items-center gap-1" style={{ color: meta.color }} data-testid={`directory-badge-${person.user_id}-${kind}`}><Icon size={11} weight="fill"/> {t(kind === "birthday" ? "kind.birthday" : kind === "wedding_anniversary" ? "kind.wedding" : "kind.work")}</span>;
              })}
            </span>
          )}
        </span>
      </span>
      {person.can_message && (
        <span className="flex flex-wrap items-center gap-1" onClick={e => e.stopPropagation()}>
          <Link to={`/wishes?with=${person.user_id}`} data-testid={`directory-message-${person.user_id}`}
            className="text-[11px] border border-border px-2 py-1 inline-flex items-center gap-1 hover:border-primary hover:text-primary">
            <ChatCircle size={12} weight="bold"/> {t("dir.message")}
          </Link>
          <CallButtons userId={person.user_id} name={person.name} avatarPath={person.avatar_path} compact/>
        </span>
      )}
    </div>
  );
}

function PersonSheet({ profile, me, celebrations, onWish }) {
  const { t } = useI18n();
  const kindLabel = (kind) => t(kind === "birthday" ? "kind.birthday" : kind === "wedding_anniversary" ? "kind.wedding" : "kind.work");
  const celebrating = profile.celebrating || [];
  return (
    <>
      <SheetHeader className="pr-8">
        <div className="flex items-center gap-3">
          <AuthPhoto path={profile.avatar_path} title={profile.name} className="w-16 h-16 rounded-full object-cover border border-border"
            fallback={<div className="w-16 h-16 rounded-full bg-secondary grid place-items-center text-xl font-semibold">{profile.name?.[0] || "?"}</div>}/>
          <div className="min-w-0 text-left">
            <SheetTitle className="truncate" data-testid="directory-sheet-name">{profile.name || t("dir.unnamed")}</SheetTitle>
            <SheetDescription className="truncate">{[profile.designation, profile.department].filter(Boolean).join(" · ") || t("dir.staff")}</SheetDescription>
          </div>
        </div>
      </SheetHeader>
      <dl className="mt-6 space-y-3 text-sm" data-testid="directory-sheet-fields">
        <Row label={t("dir.branch")} value={profile.site || t("dir.company")}/>
        <Row label={t("dir.department")} value={profile.department || "—"}/>
        <Row label={t("dir.code")} value={profile.employee_code || "—"}/>
        {profile.phone && <Row label={t("dir.phone")} value={<a href={`tel:${profile.phone}`} className="inline-flex items-center gap-1 text-primary"><Phone size={12} weight="bold"/>{profile.phone}</a>}/>}
        {profile.email && <Row label={t("dir.email")} value={<a href={`mailto:${profile.email}`} className="inline-flex items-center gap-1 text-primary break-all"><EnvelopeSimple size={12} weight="bold"/>{profile.email}</a>}/>}
      </dl>
      {profile.user_id !== me && profile.can_message && (
        <div className="mt-6 space-y-2">
          <Link to={`/wishes?with=${profile.user_id}`} data-testid={`directory-sheet-message-${profile.user_id}`}
            className="w-full border border-foreground px-3 py-2 text-sm inline-flex items-center justify-center gap-1.5 hover:bg-foreground hover:text-background">
            <ChatCircle size={14} weight="bold"/> {t("dir.message")}
          </Link>
          <div className="flex justify-center">
            <CallButtons userId={profile.user_id} name={profile.name} avatarPath={profile.avatar_path}/>
          </div>
        </div>
      )}
      {profile.user_id !== me && celebrating.length > 0 && (
        <div className="mt-6 space-y-2">
          {celebrating.map(kind => {
            const meta = KIND[kind];
            if (!meta) return null;
            const sent = celebrations.find(c => c.user_id === profile.user_id && c.kind === kind && c.my_wish_id);
            if (sent) {
              return (
                <Link key={kind} to={`/wishes?open=${sent.my_wish_id}`} className="text-sm text-ok-ink inline-flex items-center gap-1.5" data-testid={`directory-wished-${kind}`}>
                  <CheckCircle size={14} weight="fill"/> {t("dir.wished", { label: kindLabel(kind) })}
                </Link>
              );
            }
            return (
              <button key={kind} type="button" data-testid={`directory-wish-${kind}`}
                onClick={() => onWish({ user_id: profile.user_id, name: profile.name, kind })}
                className="w-full border border-border px-3 py-2 text-sm inline-flex items-center justify-center gap-1.5 hover:border-primary hover:text-primary">
                <HandHeart size={14} weight="bold"/> {t("dir.wish", { label: kindLabel(kind) })}
              </button>
            );
          })}
        </div>
      )}
    </>
  );
}

function Row({ label, value }) {
  return (
    <div className="flex items-baseline justify-between gap-4">
      <dt className="label-overline shrink-0">{label}</dt>
      <dd className="text-right">{value}</dd>
    </div>
  );
}
