"use client";

import {
  Eye,
  FolderClosed,
  LayoutDashboard,
  LifeBuoy,
  LogOut,
  Plus,
  UserRound,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { BrandMark, Logo } from "@/components/brand/Logo";
import { Button } from "@/components/ui/button";
import { ThemeToggle } from "@/components/ui/theme-toggle";
import { AccountNotice, AnnouncementBar } from "@/components/layout/AccountNotices";
import { api, ApiError, clearToken, getToken } from "@/lib/api";
import { AccountError, endImpersonation, saas, type Me } from "@/lib/saas";
import { STATUS_LABEL } from "@/lib/idea";
import type { Project } from "@/lib/types";
import { cn, initials } from "@/lib/utils";

const NAV = [
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { href: "/projects/new", label: "New project", icon: Plus },
];

// account and help pages, below the workspace in the sidebar
const ACCOUNT_NAV = [
  { href: "/support", label: "Help and support", icon: LifeBuoy },
  { href: "/account", label: "Account and usage", icon: UserRound },
];

const SEGMENTS: { match: RegExp; crumbs: string[] }[] = [
  { match: /^\/support$/, crumbs: ["Account", "Help and support"] },
  { match: /^\/support\/[^/]+$/, crumbs: ["Account", "Help and support", "Request"] },
  { match: /^\/account$/, crumbs: ["Account", "Account and usage"] },
  { match: /^\/dashboard$/, crumbs: ["Workspace", "Dashboard"] },
  { match: /^\/projects\/new$/, crumbs: ["Workspace", "New project"] },
  { match: /^\/projects\/[^/]+$/, crumbs: ["Workspace", "Project", "Overview"] },
];

// every project tab names itself in the breadcrumb, so no tab falls back to a bare "Workspace"
const PROJECT_TABS: Record<string, string> = {
  understand: "Understanding",
  research: "Research",
  evaluation: "Evaluation",
  missing: "Missing information",
  compare: "Compare",
  blueprint: "Blueprint",
  documents: "Documents",
  versions: "Versions",
  export: "Export",
  run: "Analysis run",
};

function breadcrumbFor(pathname: string): string[] {
  const fixed = SEGMENTS.find((segment) => segment.match.test(pathname));
  if (fixed) return fixed.crumbs;
  const tab = /^\/projects\/[^/]+\/([^/]+)/.exec(pathname)?.[1];
  if (tab && PROJECT_TABS[tab]) return ["Workspace", "Project", PROJECT_TABS[tab]];
  return ["Workspace"];
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const [user, setUser] = useState<Me | null>(null);
  // a suspended account or maintenance mode replaces the workspace with a notice
  const [blocked, setBlocked] = useState<{ kind: "suspended" | "maintenance"; message: string } | null>(null);
  const [checking, setChecking] = useState(true);
  const [unreachable, setUnreachable] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [projects, setProjects] = useState<Project[] | null>(null);

  useEffect(() => {
    if (!getToken()) {
      router.replace("/login");
      return;
    }
    let cancelled = false;
    setUnreachable(null);
    saas
      .me()
      .then((me) => {
        if (cancelled) return;
        setUser(me);
        setBlocked(null);
        setChecking(false);
        if (!me.impersonated) endImpersonation();
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof AccountError && err.maintenance) {
          setBlocked({ kind: "maintenance", message: err.message });
        } else if (err instanceof AccountError && err.accountStatus === "suspended") {
          setBlocked({ kind: "suspended", message: err.message });
        } else if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
          // only a rejected token signs you out; an unreachable or failing API keeps it
          endImpersonation();
          clearToken();
          router.replace("/login");
        } else {
          setUnreachable(err instanceof Error ? err.message : "The IdeaForm API did not answer.");
        }
      });
    return () => {
      cancelled = true;
    };
    // pathname: the account is checked again on every page change, so a suspension,
    // a forced sign-out or maintenance takes effect on the next click
  }, [router, attempt, pathname]);

  // the user's own projects for the sidebar; refetched on navigation so new,
  // renamed and deleted projects show up without a reload
  useEffect(() => {
    if (!user) return;
    let cancelled = false;
    api
      .projects()
      .then((list) => {
        if (!cancelled) setProjects(list);
      })
      .catch(() => {
        if (!cancelled) setProjects((prev) => prev ?? []);
      });
    return () => {
      cancelled = true;
    };
  }, [user, pathname]);

  function signOut() {
    endImpersonation();
    clearToken();
    router.push("/login");
  }

  if (blocked) {
    return <AccountNotice kind={blocked.kind} message={blocked.message} onRetry={() => setAttempt((n) => n + 1)} onSignOut={signOut} />;
  }

  if (checking || !user) {
    return (
      <div className="grid min-h-screen place-items-center bg-canvas px-5">
        {unreachable ? (
          <div className="flex max-w-sm flex-col items-center gap-3 text-center">
            <BrandMark className="size-10 text-ink" animated={false} />
            <p className="t-sub text-ink">Cannot reach your workspace</p>
            <p className="text-[13px] text-muted">{unreachable}</p>
            <Button size="sm" onClick={() => setAttempt((n) => n + 1)}>
              Try again
            </Button>
          </div>
        ) : (
          <div className="flex flex-col items-center gap-3">
            <BrandMark className="if-mark-draw size-12 text-ink" animated={false} />
            <p className="text-[13px] text-muted">Preparing your workspace…</p>
          </div>
        )}
      </div>
    );
  }

  const crumbs = breadcrumbFor(pathname);
  const name = user.full_name || user.email.split("@")[0];

  return (
    <div className="min-h-screen bg-canvas">
      <div className="if-ambient" aria-hidden="true">
        <div className="if-ambient-grid" />
      </div>
      <a
        href="#content"
        className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-50 focus:rounded-lg focus:bg-surface focus:px-4 focus:py-2 focus:text-[13px] focus:shadow-e2"
      >
        Skip to content
      </a>

      {/* ---------------- Sidebar ---------------- */}
      <aside className="if-dark-scope fixed inset-y-0 left-0 z-40 hidden w-[248px] flex-col border-r border-line bg-canvas lg:flex">
        <div className="flex h-14 items-center gap-2 border-b border-line px-4">
          <Logo href="/dashboard" />
        </div>

        <nav className="flex flex-col gap-1 px-3 py-4" aria-label="Main">
          <p className="t-label px-2 pb-1 text-muted">Workspace</p>
          {NAV.map((item) => {
            const active =
              pathname === item.href ||
              (item.href !== "/dashboard" && pathname.startsWith(item.href));
            return (
              <Link
                key={item.href}
                href={item.href}
                className={cn(
                  "flex h-9 items-center gap-2.5 rounded-lg px-2.5 text-[13.5px] font-medium",
                  active
                    ? "bg-primary-soft text-primary"
                    : "if-tab text-muted",
                )}
              >
                <item.icon className="size-4" />
                {item.label}
              </Link>
            );
          })}
        </nav>

        <nav className="flex min-h-0 flex-1 flex-col gap-1 px-3 pb-4" aria-label="Your projects">
          <p className="t-label px-2 pb-1 text-muted">Projects</p>
          {projects === null ? (
            <div className="flex flex-col gap-1.5 px-2.5" aria-hidden="true">
              <span className="h-3.5 w-4/5 animate-shimmer rounded bg-surface-soft" />
              <span className="h-3.5 w-3/5 animate-shimmer rounded bg-surface-soft" />
            </div>
          ) : projects.length === 0 ? (
            <p className="px-2.5 text-[12.5px] text-muted">No projects yet.</p>
          ) : (
            <ul className="-mx-1 flex flex-col gap-0.5 overflow-y-auto px-1">
              {projects.map((project) => {
                const href = `/projects/${project.id}`;
                const active = pathname === href || pathname.startsWith(`${href}/`);
                return (
                  <li key={project.id}>
                    <Link
                      href={href}
                      title={`${project.title} (${STATUS_LABEL[project.status]})`}
                      aria-current={active ? "page" : undefined}
                      className={cn(
                        "flex h-8 items-center gap-2.5 rounded-lg px-2.5 text-[13px]",
                        active
                          ? "bg-primary-soft font-medium text-primary"
                          : "if-tab text-muted",
                      )}
                    >
                      <FolderClosed className="size-4 shrink-0" />
                      <span className="truncate">{project.title}</span>
                    </Link>
                  </li>
                );
              })}
            </ul>
          )}
        </nav>

        <nav className="flex flex-col gap-1 px-3 pb-3" aria-label="Account">
          <p className="t-label px-2 pb-1 text-muted">Account</p>
          {ACCOUNT_NAV.map((item) => {
            const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={cn(
                  "flex h-9 items-center gap-2.5 rounded-lg px-2.5 text-[13.5px] font-medium",
                  active ? "bg-primary-soft text-primary" : "if-tab text-muted",
                )}
              >
                <item.icon className="size-4" />
                {item.label}
              </Link>
            );
          })}
        </nav>

        <div className="flex flex-col gap-3 px-3 pb-4">
          <div className="flex items-center gap-2.5 rounded-xl border border-line p-2">
            <span className="grid size-8 shrink-0 place-items-center rounded-full bg-primary-soft text-[11.5px] font-semibold text-primary">
              {initials(user.full_name || user.email)}
            </span>
            <div className="min-w-0 flex-1">
              <p className="truncate text-[12.5px] font-medium text-ink">{name}</p>
              <p className="truncate text-[11px] text-muted">{user.email}</p>
            </div>
            <button
              type="button"
              onClick={signOut}
              title="Sign out"
              aria-label="Sign out"
              className="grid size-7 shrink-0 place-items-center rounded-lg text-muted transition-colors hover:bg-surface-soft hover:text-ink"
            >
              <LogOut className="size-3.5" />
            </button>
          </div>
        </div>
      </aside>

      {/* ---------------- Content ---------------- */}
      <div className="relative z-10 lg:pl-[248px]">
        {user.impersonated && (
          <div role="status" className="flex items-center justify-center gap-2 bg-warning-soft px-4 py-2 text-[12.5px] font-medium text-warning">
            <Eye className="size-4" /> Read-only support view of {user.email}. Nothing can be changed here.
            <button type="button" onClick={signOut} className="underline underline-offset-2">End view</button>
          </div>
        )}
        <AnnouncementBar />
        <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b border-line bg-surface/90 dark:bg-canvas/90 px-4 backdrop-blur-md sm:px-6">
          <div className="lg:hidden">
            <Logo href="/dashboard" size="size-8" />
          </div>
          <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-1.5">
            {crumbs.map((crumb, index) => (
              <span key={crumb} className="flex items-center gap-1.5">
                {index > 0 && <span className="text-[11px] text-muted/50">/</span>}
                <span
                  className={cn(
                    "truncate text-[12.5px]",
                    index === crumbs.length - 1 ? "font-medium text-ink" : "text-muted",
                  )}
                >
                  {crumb}
                </span>
              </span>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-2">
            <ThemeToggle />
            <span
              className="hidden size-8 place-items-center rounded-full bg-primary-soft text-[11px] font-semibold text-primary sm:grid"
              title={user.email}
            >
              {initials(user.full_name || user.email)}
            </span>
          </div>
        </header>

        <main
          id="content"
          className="mx-auto w-full max-w-[1220px] animate-rise px-4 pb-28 pt-6 sm:px-6 lg:px-8 lg:pb-12 lg:pt-7"
        >
          {children}
        </main>
      </div>

      {/* ---------------- Mobile tab bar ---------------- */}
      <nav
        aria-label="Mobile"
        className="fixed inset-x-3 bottom-3 z-40 flex items-center justify-around rounded-xl border border-line bg-surface/95 p-1.5 shadow-e2 backdrop-blur-md lg:hidden"
      >
        {NAV.map((item) => {
          const active =
            pathname === item.href ||
            (item.href !== "/dashboard" && pathname.startsWith(item.href));
          return (
            <Link
              key={item.href}
              href={item.href}
              className={cn(
                "flex min-w-20 flex-col items-center gap-1 rounded-lg px-3 py-1.5 text-[10.5px] font-medium transition-colors",
                active ? "bg-primary-soft text-primary" : "text-muted",
              )}
            >
              <item.icon className="size-4.5" />
              {item.label}
            </Link>
          );
        })}
        <Link
          href="/account"
          className={cn(
            "flex min-w-20 flex-col items-center gap-1 rounded-lg px-3 py-1.5 text-[10.5px] font-medium transition-colors",
            pathname.startsWith("/account") || pathname.startsWith("/support") ? "bg-primary-soft text-primary" : "text-muted",
          )}
        >
          <UserRound className="size-4.5" />
          Account
        </Link>
        <button
          type="button"
          onClick={signOut}
          className="flex min-w-20 flex-col items-center gap-1 rounded-lg px-3 py-1.5 text-[10.5px] font-medium text-muted"
        >
          <LogOut className="size-4.5" />
          Sign out
        </button>
      </nav>
    </div>
  );
}
