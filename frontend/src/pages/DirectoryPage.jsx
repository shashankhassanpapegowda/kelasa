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

const KIND = {
  birthday: { label: "Birthday", icon: Cake, color: "#FF3B30" },
  wedding_anniversary: { label: "Wedding anniversary", icon: Heart, color: "#E91E63" },
  work_anniversary: { label: "Work anniversary", icon: Briefcase, color: "#0047FF" },
};

const selectCls = "bg-background border border-border px-2 py-2 text-sm";

export default function DirectoryPage() {
  const { user } = useAuth();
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
        .catch(() => { setData({ people: [], branches: [], departments: [] }); toast.error("Could not load people"); });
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
      .catch(() => { setOpenId(null); toast.error("That person isn’t in your directory"); });
  };

  const people = data?.people || [];
  const sections = groupPeople(people);
  const intro = user?.role === "admin"
    ? "Everyone in the company, including people who don’t have a home branch yet."
    : "People at your branch, and at branches an admin has linked with yours.";

  return (
    <div className="min-h-screen bg-background">
      <AppHeader/>
      <main className="max-w-[1100px] mx-auto px-4 sm:px-6 lg:px-8 py-8" data-testid="directory-page">
        <div className="label-overline">Staff</div>
        <h1 className="text-3xl sm:text-4xl font-semibold tracking-tight mt-1">People</h1>
        <p className="text-sm text-muted-foreground mt-2 max-w-xl">{intro}</p>

        <div className="mt-6 flex flex-col sm:flex-row gap-2">
          <div className="relative flex-1">
            <MagnifyingGlass size={14} weight="bold" className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground"/>
            <input value={q} onChange={e => setQ(e.target.value)} placeholder="Search name, branch, code" data-testid="directory-search"
              className="w-full bg-card border border-border pl-8 pr-3 py-2 text-sm"/>
          </div>
          <select value={site} onChange={e => setSite(e.target.value)} data-testid="directory-branch-filter" className={selectCls}>
            <option value="">All branches</option>
            {(data?.branches || []).map(name => <option key={name} value={name}>{name}</option>)}
          </select>
          <select value={department} onChange={e => setDepartment(e.target.value)} data-testid="directory-department-filter" className={selectCls}>
            <option value="">All departments</option>
            {(data?.departments || []).map(name => <option key={name} value={name}>{name}</option>)}
          </select>
        </div>

        {!data ? <div className="mt-8 text-sm text-muted-foreground">Loading…</div> : people.length === 0 ? (
          <div className="mt-8 border border-border bg-card p-8 text-center text-sm text-muted-foreground" data-testid="directory-empty">
            No one matches.
          </div>
        ) : (
          <div className="mt-8 space-y-8">
            {sections.map(section => (
              <section key={section.title}>
                <div className="flex items-baseline justify-between gap-3 mb-3">
                  <h2 className="text-lg font-semibold">{section.title}</h2>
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
              <SheetTitle>People</SheetTitle>
              <SheetDescription>Loading…</SheetDescription>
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
  if (company.length) sections.push({ title: "Company", people: company });
  bySite.forEach((list, title) => sections.push({ title, people: list }));
  return sections;
}

function PersonCard({ person, onOpen }) {
  const celebrating = person.celebrating || [];
  return (
    <div role="button" tabIndex={0} onClick={onOpen} onKeyDown={e => e.key === "Enter" && onOpen()} data-testid={`directory-card-${person.user_id}`}
      className="text-left border border-border bg-card p-3 flex items-center gap-3 hover:border-foreground transition-colors min-w-0 cursor-pointer">
      <AuthPhoto path={person.avatar_path} className="w-12 h-12 rounded-full object-cover border border-border shrink-0"
        fallback={<div className="w-12 h-12 rounded-full bg-secondary grid place-items-center text-sm font-medium">{person.name?.[0] || "?"}</div>}/>
      <span className="min-w-0 flex-1">
        <span className="flex items-center gap-1.5">
          <span className="text-sm font-medium truncate">{person.name || "Unnamed"}</span>
          {person.role === "admin" && <span className="text-[9px] font-mono uppercase tracking-wider bg-foreground text-background px-1 py-0.5 shrink-0">Admin</span>}
        </span>
        <span className="block text-xs text-muted-foreground truncate">{[person.designation, person.department].filter(Boolean).join(" · ") || "—"}</span>
        {celebrating.length > 0 && (
          <span className="mt-1 flex flex-wrap gap-1">
            {celebrating.map(kind => {
              const meta = KIND[kind];
              if (!meta) return null;
              const Icon = meta.icon;
              return <span key={kind} className="text-[10px] inline-flex items-center gap-1" style={{ color: meta.color }} data-testid={`directory-badge-${person.user_id}-${kind}`}><Icon size={11} weight="fill"/> {meta.label}</span>;
            })}
          </span>
        )}
      </span>
      {person.can_message && (
        <Link to={`/wishes?with=${person.user_id}`} onClick={e => e.stopPropagation()} data-testid={`directory-message-${person.user_id}`}
          className="shrink-0 text-[11px] border border-border px-2 py-1 inline-flex items-center gap-1 hover:border-primary hover:text-primary">
          <ChatCircle size={12} weight="bold"/> Message
        </Link>
      )}
    </div>
  );
}

function PersonSheet({ profile, me, celebrations, onWish }) {
  const celebrating = profile.celebrating || [];
  return (
    <>
      <SheetHeader className="pr-8">
        <div className="flex items-center gap-3">
          <AuthPhoto path={profile.avatar_path} className="w-16 h-16 rounded-full object-cover border border-border"
            fallback={<div className="w-16 h-16 rounded-full bg-secondary grid place-items-center text-xl font-semibold">{profile.name?.[0] || "?"}</div>}/>
          <div className="min-w-0 text-left">
            <SheetTitle className="truncate" data-testid="directory-sheet-name">{profile.name || "Unnamed"}</SheetTitle>
            <SheetDescription className="truncate">{[profile.designation, profile.department].filter(Boolean).join(" · ") || "Staff"}</SheetDescription>
          </div>
        </div>
      </SheetHeader>
      <dl className="mt-6 space-y-3 text-sm" data-testid="directory-sheet-fields">
        <Row label="Branch" value={profile.site || "Company"}/>
        <Row label="Department" value={profile.department || "—"}/>
        <Row label="Employee code" value={profile.employee_code || "—"}/>
        {profile.phone && <Row label="Phone" value={<a href={`tel:${profile.phone}`} className="inline-flex items-center gap-1 text-primary"><Phone size={12} weight="bold"/>{profile.phone}</a>}/>}
        {profile.email && <Row label="Email" value={<a href={`mailto:${profile.email}`} className="inline-flex items-center gap-1 text-primary break-all"><EnvelopeSimple size={12} weight="bold"/>{profile.email}</a>}/>}
      </dl>
      {profile.user_id !== me && profile.can_message && (
        <Link to={`/wishes?with=${profile.user_id}`} data-testid={`directory-sheet-message-${profile.user_id}`}
          className="mt-6 w-full border border-foreground px-3 py-2 text-sm inline-flex items-center justify-center gap-1.5 hover:bg-foreground hover:text-background">
          <ChatCircle size={14} weight="bold"/> Message
        </Link>
      )}
      {profile.user_id !== me && celebrating.length > 0 && (
        <div className="mt-6 space-y-2">
          {celebrating.map(kind => {
            const meta = KIND[kind];
            if (!meta) return null;
            const sent = celebrations.find(c => c.user_id === profile.user_id && c.kind === kind && c.my_wish_id);
            if (sent) {
              return (
                <Link key={kind} to={`/wishes?open=${sent.my_wish_id}`} className="text-sm text-[#00A86B] inline-flex items-center gap-1.5" data-testid={`directory-wished-${kind}`}>
                  <CheckCircle size={14} weight="fill"/> Wished · {meta.label}
                </Link>
              );
            }
            return (
              <button key={kind} type="button" data-testid={`directory-wish-${kind}`}
                onClick={() => onWish({ user_id: profile.user_id, name: profile.name, kind })}
                className="w-full border border-border px-3 py-2 text-sm inline-flex items-center justify-center gap-1.5 hover:border-primary hover:text-primary">
                <HandHeart size={14} weight="bold"/> Wish · {meta.label}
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
