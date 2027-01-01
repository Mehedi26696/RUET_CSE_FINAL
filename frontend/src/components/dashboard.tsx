"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { Activity, BookOpenText, Building2, ChevronRight, CircleAlert, Fingerprint, LayoutDashboard, LogOut, Megaphone, Menu, PanelLeftClose, PanelLeftOpen, Search, Snowflake, Waypoints, X } from "lucide-react";
import { api, useAPI, type Case, type Overview, type User } from "@/lib/api";
import { caseName, sameText } from "@/lib/format";
import { Brand, Dialog, Empty, ErrorBox, Loading, SearchField, Status } from "./workspace/ui";
import { Button } from "./ui/button";

const adminLinks = [
  { name: "Operations", links: [
    { end: "", label: "Command Center", icon: LayoutDashboard },
    { end: "/live", label: "Live Operations", icon: Activity },
    { end: "/investigations", label: "Investigations", icon: Waypoints },
  ] },
  { name: "Management", links: [
    { end: "/banks", label: "Bank Management", icon: Building2 },
    { end: "/failures", label: "Failures", icon: CircleAlert },
    { end: "/usage", label: "Model Usage", icon: Fingerprint },
  ] },
];
const officerLinks = [
  { name: "Operations", links: [
    { end: "", label: "Overview", icon: LayoutDashboard },
    { end: "/investigations", label: "Investigations", icon: Waypoints },
    { end: "/frozen-funds", label: "Frozen Funds", icon: Snowflake },
  ] },
  { name: "Knowledge", links: [
    { end: "/policies", label: "Policy Library", icon: BookOpenText },
    { end: "/notices", label: "Bank Notices", icon: Megaphone },
  ] },
];

type Workspace = { admin: boolean; base: string; user: User; selectedRun: string; setSelectedRun: (id: string) => void };
const WorkspaceContext = createContext<Workspace | null>(null);
export function useWorkspace() {
  const workspace = useContext(WorkspaceContext);
  if (!workspace) throw new Error("Workspace context is required");
  return workspace;
}

export function Dashboard({ admin = false, children }: { admin?: boolean; children: ReactNode }) {
  const base = admin ? "/admin" : "/portal";
  const groups = admin ? adminLinks : officerLinks;
  const location = usePathname();
  const router = useRouter();
  const client = useQueryClient();
  const me = useAPI<User>("auth/me");
  const [collapsed, setCollapsed] = useState(false);
  const [mobileNav, setMobileNav] = useState(false);
  const [search, setSearch] = useState(false);
  const [selectedRun, setSelectedRun] = useState("");
  const [signingOut, setSigningOut] = useState(false);
  const [logoutError, setLogoutError] = useState<Error | null>(null);
  const user = me.data;

  useEffect(() => {
    if (me.error?.status === 401) router.replace("/login");
    else if (user && user.role !== (admin ? "ADMIN" : "OFFICER")) router.replace(user.role === "ADMIN" ? "/admin" : "/portal");
  }, [admin, me.error, router, user]);

  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setSearch((value) => !value);
      }
    }
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, []);

  async function logout() {
    setSigningOut(true);
    setLogoutError(null);
    try {
      await api("auth/logout", "POST");
      client.clear();
      router.replace("/login");
    } catch (error) {
      setLogoutError(error instanceof Error ? error : new Error("Could not sign out."));
      setSigningOut(false);
    }
  }

  if (!user || user.role !== (admin ? "ADMIN" : "OFFICER") || me.error?.status === 401 || signingOut) {
    return <main className="access-screen"><Brand />
      {signingOut || me.isPending || me.error?.status === 401 || user ? <Loading>{signingOut ? "Signing out…" : "Checking access…"}</Loading>
        : <ErrorBox error={me.error} retry={() => void me.refetch()} />}
    </main>;
  }
  if (user.status !== "APPROVED") {
    return <main className="access-screen"><div className="access-box">
      <Brand /><div className="access-title"><Status value={user.status} /><h1>{user.status === "PENDING" ? "Approval pending" : "Portal access suspended"}</h1>
      <p>{user.status === "PENDING" ? "An administrator will review your request for " + (user.bank || "bank") + " portal access." : "Contact your administrator to review your portal access."}</p></div>
      <p className="muted">{user.email}</p><Button variant="outline" onClick={logout}><LogOut size={16} />Sign out</Button>
      <ErrorBox error={logoutError || me.error} />
    </div></main>;
  }

  const current = groups.flatMap((group) => group.links).find((link) => link.end
    ? location === base + link.end || location.startsWith(base + link.end + "/") : location === base);
  return <WorkspaceContext.Provider value={{ admin, base, user, selectedRun, setSelectedRun }}>
    <div className={"workspace" + (collapsed ? " collapsed" : "") + (mobileNav ? " mobile-open" : "")}>
      <a className="skip-link" href="#workspace-content">Skip to content</a>
      {mobileNav && <button type="button" className="nav-backdrop" aria-label="Close navigation" onClick={() => setMobileNav(false)} />}
      <aside className="sidebar">
        <div className="sidebar-brand"><Link href={base} aria-label="GoldenHour home" onClick={() => setMobileNav(false)}><Brand /></Link>
          <button className="icon-button desktop-collapse" type="button" onClick={() => setCollapsed(!collapsed)}
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"} aria-expanded={!collapsed}>
            {collapsed ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
          </button>
          <button className="icon-button mobile-close" type="button" aria-label="Close navigation" onClick={() => setMobileNav(false)}><X size={18} /></button></div>
        <nav aria-label="Workspace navigation">
          {groups.map((group) => <div className="nav-group" key={group.name}>
            <p>{group.name}</p>
            {group.links.map(({ end, label, icon: Icon }) => <Link key={end} href={base + end}
              onClick={() => setMobileNav(false)} className={current?.end === end ? "active" : ""}
              aria-current={current?.end === end ? (location === base + end ? "page" : "location") : undefined}
              aria-label={label} title={collapsed ? label : undefined}><Icon size={17} strokeWidth={1.7} /><span>{label}</span></Link>)}
          </div>)}
        </nav>
        <div className="sidebar-bottom">
          <div className="profile">
            <span className="avatar" aria-hidden>{user.email.slice(0, 2).toUpperCase()}</span>
            <div className="profile-name"><strong title={user.email}>{user.email}</strong><small>{admin ? "Administrator" : (user.bank || "") + " officer"}</small></div>
            <button className="icon-button" onClick={logout} title="Sign out" aria-label="Sign out"><LogOut size={16} /></button>
          </div>
        </div>
      </aside>
      <div className="workspace-body">
        <header className="topbar">
          <div className="breadcrumbs"><button type="button" className="icon-button mobile-toggle" aria-label="Open navigation" aria-expanded={mobileNav} onClick={() => setMobileNav(true)}><Menu size={20} /></button>
            <Link href={base}>{admin ? "Administration" : (user.bank || "Bank") + " portal"}</Link>
            <ChevronRight size={13} /><span>{current?.label || "Workspace"}</span>
          </div>
          <div className="topbar-actions">
            {me.isError && <span className="connection" title="Last authorized session could not be refreshed"><i />Connection interrupted</span>}
            <button className="global-search" type="button" onClick={() => setSearch(true)}><Search size={16} /><span>Find a case</span><kbd>Ctrl K</kbd></button>
          </div>
        </header>
        <main id="workspace-content" tabIndex={-1}><ErrorBox error={logoutError} />{children}</main>
      </div>
      {search && <CaseSearch onClose={() => setSearch(false)} />}
    </div>
  </WorkspaceContext.Provider>;
}

function CaseSearch({ onClose }: { onClose: () => void }) {
  const { admin, base } = useWorkspace();
  const [value, setValue] = useState("");
  const overview = useAPI<Overview>("admin/overview", admin, false);
  const cases = useAPI<Case[]>("portal/cases", !admin, false);
  const query = admin ? overview : cases;
  const results = (admin ? overview.data?.cases : cases.data)?.filter((row) =>
    sameText(value, row.id, row.city_case_id, row.bank, row.status)).slice(0, 12) || [];
  return <Dialog title="Find a case" onClose={onClose}>
    <SearchField autoFocus value={value} onChange={setValue} placeholder="Search by case ID, bank or status" />
    <ErrorBox error={query.error} retry={() => void query.refetch()} />
    {query.isPending ? <Loading /> : results.length ? <div className="search-results">
      {results.map((row) => <Link key={row.id} href={base + "/investigations/" + row.id} onClick={onClose}><span>{caseName(row)}<small>{row.bank}</small></span><Status value={row.status} /></Link>)}
    </div> : !query.isError && <Empty title="No matching investigations" kind="search" />}
  </Dialog>;
}
