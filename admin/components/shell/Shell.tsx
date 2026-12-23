"use client";

import {
  Activity,
  BookOpen,
  CreditCard,
  FileClock,
  FolderKanban,
  Gauge,
  LifeBuoy,
  LogOut,
  Megaphone,
  Menu,
  PlayCircle,
  ServerCog,
  Settings,
  ShieldCheck,
  UserCog,
  Users,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, type ReactNode } from "react";

import { BrandMark, Logo } from "@/components/brand/Logo";
import { AdminProvider, useAdmin } from "@/components/shell/admin-context";
import { Button } from "@/components/ui/button";
import { ThemeToggle } from "@/components/ui/theme-toggle";
import { request } from "@/lib/api";
import { cn, initials } from "@/lib/utils";

type NavItem = { href: string; label: string; icon: typeof Users; perm?: string };

const SECTIONS: { title: string; items: NavItem[] }[] = [
  {
    title: "Operations",
    items: [
      { href: "/", label: "Overview", icon: Gauge, perm: "dashboard.read" },
      { href: "/users", label: "Users", icon: Users, perm: "users.read" },
      { href: "/projects", label: "Projects", icon: FolderKanban, perm: "projects.read" },
      { href: "/runs", label: "Runs", icon: PlayCircle, perm: "projects.read" },
    ],
  },
  {
    title: "Support",
    items: [{ href: "/tickets", label: "Tickets", icon: LifeBuoy, perm: "tickets.read" }],
  },
  {
    title: "Platform",
    items: [
      { href: "/knowledge", label: "Knowledge base", icon: BookOpen, perm: "kb.manage" },
      { href: "/plans", label: "Plans", icon: CreditCard, perm: "billing.read" },
      { href: "/announcements", label: "Announcements", icon: Megaphone, perm: "announcements.manage" },
      { href: "/settings", label: "Settings", icon: Settings, perm: "dashboard.read" },
      { href: "/system", label: "System", icon: ServerCog, perm: "system.read" },
    ],
  },
  {
    title: "Team",
    items: [
      { href: "/team", label: "Admins", icon: UserCog, perm: "admins.manage" },
      { href: "/team/roles", label: "Roles", icon: ShieldCheck, perm: "roles.manage" },
      { href: "/audit", label: "Audit log", icon: FileClock, perm: "audit.read" },
    ],
  },
];

function isActive(pathname: string, href: string): boolean {
  if (href === "/") return pathname === "/";
  if (href === "/team") return pathname === "/team";
  return pathname === href || pathname.startsWith(`${href}/`);
}

function Nav({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();
  const { can } = useAdmin();
  return (
    <nav className="flex flex-1 flex-col gap-4 overflow-y-auto px-3 py-4" aria-label="Admin">
      {SECTIONS.map((section) => {
        const items = section.items.filter((i) => !i.perm || can(i.perm));
        if (items.length === 0) return null;
        return (
          <div key={section.title} className="flex flex-col gap-0.5">
            <p className="t-label px-2 pb-1 text-rail-muted">{section.title}</p>
            {items.map((item) => {
              const active = isActive(pathname, item.href);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  onClick={onNavigate}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "flex h-9 items-center gap-2.5 rounded-lg px-2.5 text-[13.5px] font-medium transition-colors",
                    active ? "bg-rail-active text-rail-ink shadow-[inset_3px_0_0_var(--if-cyan)]" : "text-rail-muted hover:bg-rail-soft hover:text-rail-ink",
                  )}
                >
                  <item.icon className="size-4" />
                  {item.label}
                </Link>
              );
            })}
          </div>
        );
      })}
    </nav>
  );
}

function Account() {
  const { admin } = useAdmin();
  async function signOut() {
    await request("/auth/logout", { method: "POST" }).catch(() => null);
    window.location.href = "/login";
  }
  return (
    <div className="flex items-center gap-2.5 border-t border-rail-line p-3">
      <Link href="/account" className="flex min-w-0 flex-1 items-center gap-2.5 rounded-lg p-1 transition-colors hover:bg-rail-soft">
        <span className="grid size-8 shrink-0 place-items-center rounded-full bg-rail-active text-[11.5px] font-semibold text-rail-ink">
          {initials(admin.full_name || admin.email)}
        </span>
        <span className="min-w-0">
          <span className="block truncate text-[12.5px] font-medium text-rail-ink">{admin.full_name || admin.email}</span>
          <span className="block truncate text-[11px] text-rail-muted">{admin.roles.map((r) => r.name).join(", ") || "No role"}</span>
        </span>
      </Link>
      <button
        type="button"
        onClick={signOut}
        title="Sign out"
        aria-label="Sign out"
        className="grid size-8 shrink-0 place-items-center rounded-lg text-rail-muted transition-colors hover:bg-rail-soft hover:text-rail-ink"
      >
        <LogOut className="size-4" />
      </button>
    </div>
  );
}

function Rail({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <div className="if-dark-scope flex h-full flex-col bg-rail text-rail-ink">
      <div className="flex h-14 items-center gap-2.5 border-b border-rail-line px-4">
        <Logo href="/" className="text-rail-ink" />
        <span className="rounded-md bg-terracotta px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide text-white">
          Admin
        </span>
      </div>
      <Nav onNavigate={onNavigate} />
      <Account />
    </div>
  );
}

export function Shell({ children }: { children: ReactNode }) {
  const [menu, setMenu] = useState(false);
  return (
    <AdminProvider
      fallback={(error, retry) => (
        <div className="grid min-h-screen place-items-center bg-canvas px-5">
          <div className="flex max-w-sm flex-col items-center gap-3 text-center">
            <BrandMark className="size-10 text-ink" animated={false} />
            {error ? (
              <>
                <p className="t-sub text-ink">Cannot reach the admin API</p>
                <p className="text-[13px] text-muted">{error}</p>
                <Button size="sm" onClick={retry}>
                  Try again
                </Button>
              </>
            ) : (
              <p className="text-[13px] text-muted">Opening the admin portal…</p>
            )}
          </div>
        </div>
      )}
    >
      <div className="min-h-screen bg-canvas">
        <a
          href="#content"
          className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-50 focus:rounded-lg focus:bg-surface focus:px-4 focus:py-2"
        >
          Skip to content
        </a>
        <aside className="fixed inset-y-0 left-0 z-40 hidden w-[240px] lg:block">
          <Rail />
        </aside>
        {menu && (
          <div className="fixed inset-0 z-50 lg:hidden">
            <button type="button" aria-label="Close menu" className="absolute inset-0 bg-abyss/60" onClick={() => setMenu(false)} />
            <div className="absolute inset-y-0 left-0 w-[260px] shadow-e3">
              <Rail onNavigate={() => setMenu(false)} />
            </div>
          </div>
        )}
        <div className="lg:pl-[240px]">
          <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b border-line bg-surface/90 px-4 backdrop-blur-md dark:bg-canvas/90 sm:px-6">
            <button
              type="button"
              onClick={() => setMenu(true)}
              aria-label="Open menu"
              className="grid size-9 place-items-center rounded-lg border border-line text-muted lg:hidden"
            >
              <Menu className="size-4" />
            </button>
            <span className="flex items-center gap-2 text-[12.5px] text-muted">
              <Activity className="size-3.5" />
              IdeaForm admin portal
            </span>
            <div className="ml-auto">
              <ThemeToggle />
            </div>
          </header>
          <main id="content" className="mx-auto w-full max-w-[1280px] px-4 pb-16 pt-6 sm:px-6 lg:px-8">
            {children}
          </main>
        </div>
      </div>
    </AdminProvider>
  );
}

/** Shown when the signed-in admin lacks the permission for a whole page. */
export function RequirePermission({ perm, children }: { perm: string; children: ReactNode }) {
  const { can } = useAdmin();
  if (!can(perm)) {
    return (
      <div className="if-card mx-auto mt-10 max-w-md p-6 text-center">
        <p className="t-sub text-ink">You do not have access to this page</p>
        <p className="mt-1 text-[13px] text-muted">It needs the {perm} permission. Ask a Super Admin if you need it.</p>
      </div>
    );
  }
  return <>{children}</>;
}
