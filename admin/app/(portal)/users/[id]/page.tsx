"use client";

import { ArrowLeft, Download, ExternalLink } from "lucide-react";
import Link from "next/link";
import { use, useState } from "react";

import { DailyBars } from "@/components/charts";
import { useAdminSafe } from "@/components/shell/guards";
import { RequirePermission } from "@/components/shell/guards";
import { ActionDialog } from "@/components/ui/action-dialog";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, Select, Textarea } from "@/components/ui/field";
import { Tabs } from "@/components/ui/filters";
import { EmptyState, ErrorState, InlineError, TableSkeleton } from "@/components/ui/states";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { download, request, type Paged } from "@/lib/api";
import { fmtDate, fmtDateTime, fmtNumber, fmtRelative } from "@/lib/format";
import type { AuditRow, Plan, UsageDay, UserDetail } from "@/lib/types";
import { useApi } from "@/lib/use-api";

type Tab = "profile" | "usage" | "projects" | "tickets" | "notes" | "activity";
type Action = null | "suspend" | "delete" | "export" | "impersonate" | "plan" | "reactivate" | "logout" | "reset" | "restore";

export default function UserDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { can } = useAdminSafe();
  const user = useApi<UserDetail>(`/users/${id}`);
  const [tab, setTab] = useState<Tab>("profile");
  const [action, setAction] = useState<Action>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [impersonation, setImpersonation] = useState<string | null>(null);
  const plans = useApi<Plan[]>(can("billing.write") ? "/plans" : null);
  const [planId, setPlanId] = useState("");

  async function act(path: string, body?: unknown, method = "POST") {
    const result = await request<UserDetail>(`/users/${id}${path}`, { method, body });
    if (result && typeof result === "object" && "email" in result) user.setData(result);
    else await user.reload();
  }

  if (user.error) {
    return <div className="if-card"><ErrorState message={user.error} onRetry={user.reload} /></div>;
  }
  const u = user.data;

  return (
    <RequirePermission perm="users.read">
      <div className="flex flex-col gap-5">
        <Link href="/users" className="flex w-fit items-center gap-1.5 text-[12.5px] text-muted hover:text-ink">
          <ArrowLeft className="size-3.5" /> Users
        </Link>
        {!u ? (
          <div className="if-card"><TableSkeleton rows={3} cols={3} /></div>
        ) : (
          <>
            <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-end">
              <div className="flex min-w-0 flex-col gap-1">
                <p className="t-label text-primary">User</p>
                <div className="flex flex-wrap items-center gap-2">
                  <h1 className="t-section truncate text-ink">{u.full_name || u.email}</h1>
                  <StatusBadge value={u.status} />
                  {u.plan && <Badge tone="primary">{u.plan.name}</Badge>}
                  {u.email_verified ? <Badge tone="success">email verified</Badge> : <Badge>email not verified</Badge>}
                </div>
                <p className="font-mono text-[12px] text-muted">{u.email} · {u.id}</p>
                {u.status === "suspended" && u.suspended_reason && (
                  <p className="text-[13px] text-danger">Suspended: {u.suspended_reason}</p>
                )}
                {u.status === "pending_deletion" && (
                  <p className="text-[13px] text-warning">Deletion requested {fmtDate(u.deleted_at)}; purged 30 days later unless restored.</p>
                )}
              </div>
              <div className="flex flex-wrap gap-2">
                {can("users.suspend") && u.status === "active" && <Button size="sm" variant="danger" onClick={() => setAction("suspend")}>Suspend</Button>}
                {can("users.suspend") && u.status === "suspended" && <Button size="sm" onClick={() => setAction("reactivate")}>Reactivate</Button>}
                {can("users.force_logout") && u.status === "active" && <Button size="sm" variant="secondary" onClick={() => setAction("logout")}>Sign out everywhere</Button>}
                {can("users.write") && u.status === "active" && <Button size="sm" variant="secondary" onClick={() => setAction("reset")}>Send password reset</Button>}
                {can("users.write") && !u.email_verified && (
                  <Button size="sm" variant="secondary" onClick={() => act("/verify-email").then(() => setNotice("Email marked as verified."))}>Mark email verified</Button>
                )}
                {can("billing.write") && <Button size="sm" variant="secondary" onClick={() => setAction("plan")}>Change plan</Button>}
                {can("users.export_data") && <Button size="sm" variant="secondary" onClick={() => setAction("export")}>Export data</Button>}
                {can("users.impersonate") && u.status === "active" && <Button size="sm" variant="secondary" onClick={() => setAction("impersonate")}>View as user</Button>}
                {can("users.delete") && u.status === "pending_deletion" && <Button size="sm" onClick={() => setAction("restore")}>Restore account</Button>}
                {can("users.delete") && ["active", "suspended"].includes(u.status) && <Button size="sm" variant="danger" onClick={() => setAction("delete")}>Delete account</Button>}
              </div>
            </div>
            {notice && <p role="status" className="rounded-lg bg-success-soft px-3 py-2 text-[13px] font-medium text-success">{notice}</p>}
            {impersonation && (
              <div className="if-card flex flex-wrap items-center gap-3 p-4">
                <p className="text-[13px] text-ink">Read-only view ready for 15 minutes. It opens the product in this browser as the user; nothing can be changed.</p>
                <a href={impersonation} target="_blank" rel="noreferrer" className="ml-auto inline-flex items-center gap-1.5 text-[13px] font-medium text-primary hover:underline">
                  Open the product <ExternalLink className="size-3.5" />
                </a>
              </div>
            )}

            <Tabs<Tab>
              value={tab}
              onChange={setTab}
              tabs={[
                { value: "profile", label: "Profile" },
                { value: "usage", label: "Usage" },
                { value: "projects", label: "Projects", count: u.limits.projects },
                { value: "tickets", label: "Tickets", count: u.open_tickets },
                { value: "notes", label: "Notes" },
                { value: "activity", label: "Activity" },
              ]}
            />
            {tab === "profile" && <Profile u={u} onSaved={user.reload} canWrite={can("users.write")} />}
            {tab === "usage" && <Usage id={id} />}
            {tab === "projects" && <Projects id={id} />}
            {tab === "tickets" && <Tickets id={id} />}
            {tab === "notes" && <Notes id={id} canWrite={can("users.write")} />}
            {tab === "activity" && <Activity id={id} />}
            {can("users.export_data") && <Exports id={id} />}
          </>
        )}

        <ActionDialog open={action === "suspend"} onClose={() => setAction(null)} title="Suspend this account" danger confirmLabel="Suspend"
          description="The user is signed out everywhere at once and cannot sign in until reactivated. They get an email."
          reasonLabel="Reason" onConfirm={(reason) => act("/suspend", { reason })} />
        <ActionDialog open={action === "reactivate"} onClose={() => setAction(null)} title="Reactivate this account" confirmLabel="Reactivate"
          description="The user can sign in again." onConfirm={() => act("/reactivate")} />
        <ActionDialog open={action === "logout"} onClose={() => setAction(null)} title="Sign out everywhere" confirmLabel="Sign out"
          description="Every open session of this user ends now." onConfirm={() => act("/force-logout").then(() => setNotice("Signed out on every device."))} />
        <ActionDialog open={action === "reset"} onClose={() => setAction(null)} title="Send a password reset link" confirmLabel="Send link"
          description="The user gets an email with a link valid for one hour. Without SMTP settings, the email is written to the API log instead."
          onConfirm={() => act("/send-password-reset").then(() => setNotice("Password reset link sent."))} />
        <ActionDialog open={action === "export"} onClose={() => setAction(null)} title="Export this user's data" confirmLabel="Start export"
          description="Builds a ZIP with profile, projects, versions, evaluations, documents, tickets and usage. Kept 7 days."
          reasonLabel="Why is it needed?" onConfirm={(reason) => request(`/users/${id}/export`, { method: "POST", body: { reason } }).then(() => setNotice("Export started. It appears below when ready."))} />
        <ActionDialog open={action === "delete"} onClose={() => setAction(null)} title="Delete this account" danger confirmLabel="Delete account"
          description="The account is signed out and closed now, and permanently removed after 30 days unless restored."
          reasonLabel="Reason" onConfirm={(reason) => act("", { reason }, "DELETE")} />
        <ActionDialog open={action === "restore"} onClose={() => setAction(null)} title="Restore this account" confirmLabel="Restore"
          description="Cancels the deletion; the user can sign in again." onConfirm={() => act("/restore")} />
        <ActionDialog open={action === "impersonate"} onClose={() => setAction(null)} title="View the product as this user" confirmLabel="Create read-only view"
          description="A 15-minute, read-only session. Every use is recorded with your reason."
          reasonLabel="Reason (for example the ticket number)"
          onConfirm={(reason) => request<{ url: string }>(`/users/${id}/impersonate`, { method: "POST", body: { reason } }).then((r) => setImpersonation(r.url))} />
        <ActionDialog open={action === "plan"} onClose={() => setAction(null)} title="Change plan" confirmLabel="Change plan"
          description="Limits follow the new plan right away. No payment is taken." onConfirm={(reason) => act("/plan", { plan_id: planId || plans.data?.[0]?.id, reason: reason || null })}>
          <Field label="Plan" htmlFor="plan">
            <Select id="plan" value={planId} onChange={(e) => setPlanId(e.target.value)}>
              <option value="">Choose a plan</option>
              {(plans.data ?? []).filter((p) => p.is_active).map((p) => (
                <option key={p.id} value={p.id}>{p.name}</option>
              ))}
            </Select>
          </Field>
        </ActionDialog>
      </div>
    </RequirePermission>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[160px_1fr] gap-3 py-2 text-[13px]">
      <dt className="text-muted">{label}</dt>
      <dd className="text-ink">{children}</dd>
    </div>
  );
}

function Profile({ u, onSaved, canWrite }: { u: UserDetail; onSaved: () => void; canWrite: boolean }) {
  const [limit, setLimit] = useState(u.daily_token_limit?.toString() ?? "");
  const [error, setError] = useState<string | null>(null);
  async function save() {
    setError(null);
    try {
      await request(`/users/${u.id}`, {
        method: "PATCH",
        body: limit.trim() === "" ? { clear_daily_token_limit: true } : { daily_token_limit: Number(limit) },
      });
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save.");
    }
  }
  const l = u.limits;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <section className="if-card p-5">
        <h2 className="t-title mb-2 text-ink">Account</h2>
        <dl className="divide-y divide-line">
          <Row label="Signed up">{fmtDateTime(u.created_at)}</Row>
          <Row label="Last sign-in">{fmtDateTime(u.last_login_at)}</Row>
          <Row label="Last seen">{fmtRelative(u.last_seen_at)}</Row>
          <Row label="Failed runs">{u.failed_runs}</Row>
          <Row label="Open tickets">{u.open_tickets}</Row>
        </dl>
      </section>
      <section className="if-card flex flex-col gap-3 p-5">
        <h2 className="t-title text-ink">Plan and limits</h2>
        <dl className="divide-y divide-line">
          <Row label="Plan">{l.plan?.name ?? "None"}</Row>
          <Row label="Tokens today">{fmtNumber(l.tokens_today)} of {fmtNumber(l.daily_token_limit)}</Row>
          <Row label="Runs this month">{fmtNumber(l.runs_this_month)}{l.max_runs_per_month ? ` of ${fmtNumber(l.max_runs_per_month)}` : ""}</Row>
          <Row label="Projects">{l.projects}{l.max_projects ? ` of ${l.max_projects}` : ""}</Row>
        </dl>
        {canWrite && (
          <div className="flex flex-wrap items-end gap-2">
            <Field label="Own daily token limit" htmlFor="limit" hint="Empty = plan limit" className="flex-1">
              <input id="limit" inputMode="numeric" className="h-9 rounded-lg border border-line bg-surface px-3 text-[13px] text-ink" value={limit} onChange={(e) => setLimit(e.target.value.replace(/\D/g, ""))} />
            </Field>
            <Button size="sm" variant="secondary" onClick={save}>Save limit</Button>
          </div>
        )}
        <InlineError message={error} />
      </section>
    </div>
  );
}

function Usage({ id }: { id: string }) {
  const [days, setDays] = useState(30);
  const usage = useApi<{ days: UsageDay[] }>(`/users/${id}/usage?days=${days}`);
  return (
    <section className="if-card flex flex-col gap-3 p-5">
      <div className="flex items-center justify-between">
        <h2 className="t-title text-ink">AI tokens per day</h2>
        <div className="flex gap-1">
          {[7, 30, 90].map((d) => (
            <button key={d} type="button" onClick={() => setDays(d)}
              className={`h-8 rounded-lg px-3 text-[12.5px] font-medium ${days === d ? "bg-primary-soft text-primary" : "text-muted hover:bg-surface-soft"}`}>
              {d} days
            </button>
          ))}
        </div>
      </div>
      {usage.error ? <ErrorState message={usage.error} /> : !usage.data ? <TableSkeleton rows={4} cols={1} /> : (
        <>
          <DailyBars data={usage.data.days.map((d) => ({ day: d.day, value: d.tokens }))} label="Tokens" />
          <p className="text-[12.5px] text-muted">
            {fmtNumber(usage.data.days.reduce((s, d) => s + d.runs, 0))} runs and{" "}
            {fmtNumber(usage.data.days.reduce((s, d) => s + d.research_pages, 0))} research pages in this period.
          </p>
        </>
      )}
    </section>
  );
}

function Projects({ id }: { id: string }) {
  const rows = useApi<{ id: string; title: string; status: string; category: string; updated_at: string }[]>(`/users/${id}/projects`);
  if (rows.error) return <div className="if-card"><ErrorState message={rows.error} /></div>;
  if (!rows.data) return <div className="if-card"><TableSkeleton /></div>;
  if (rows.data.length === 0) return <div className="if-card"><EmptyState title="No projects" /></div>;
  return (
    <div className="if-card">
      <Table>
        <thead><tr><Th>Project</Th><Th>Category</Th><Th>Status</Th><Th>Updated</Th></tr></thead>
        <tbody>
          {rows.data.map((p) => (
            <Tr key={p.id}>
              <Td><Link href={`/projects/${p.id}`} className="font-medium hover:underline">{p.title}</Link></Td>
              <Td className="text-muted">{p.category}</Td>
              <Td><StatusBadge value={p.status} /></Td>
              <Td className="text-muted">{fmtRelative(p.updated_at)}</Td>
            </Tr>
          ))}
        </tbody>
      </Table>
    </div>
  );
}

function Tickets({ id }: { id: string }) {
  const rows = useApi<{ id: string; number: number; subject: string; status: string; priority: string; created_at: string }[]>(`/users/${id}/tickets`);
  if (rows.error) return <div className="if-card"><ErrorState message={rows.error} /></div>;
  if (!rows.data) return <div className="if-card"><TableSkeleton /></div>;
  if (rows.data.length === 0) return <div className="if-card"><EmptyState title="No tickets" /></div>;
  return (
    <div className="if-card">
      <Table>
        <thead><tr><Th>#</Th><Th>Subject</Th><Th>Priority</Th><Th>Status</Th><Th>Opened</Th></tr></thead>
        <tbody>
          {rows.data.map((t) => (
            <Tr key={t.id}>
              <Td className="font-mono text-muted">{t.number}</Td>
              <Td><Link href={`/tickets/${t.id}`} className="font-medium hover:underline">{t.subject}</Link></Td>
              <Td><StatusBadge value={t.priority} /></Td>
              <Td><StatusBadge value={t.status} /></Td>
              <Td className="text-muted">{fmtDate(t.created_at)}</Td>
            </Tr>
          ))}
        </tbody>
      </Table>
    </div>
  );
}

function Notes({ id, canWrite }: { id: string; canWrite: boolean }) {
  const notes = useApi<{ id: string; body: string; admin: string | null; created_at: string }[]>(`/users/${id}/notes`);
  const [body, setBody] = useState("");
  const [error, setError] = useState<string | null>(null);
  async function add(e: React.FormEvent) {
    e.preventDefault();
    try {
      await request(`/users/${id}/notes`, { method: "POST", body: { body } });
      setBody("");
      await notes.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the note.");
    }
  }
  return (
    <section className="if-card flex flex-col gap-4 p-5">
      <h2 className="t-title text-ink">Internal notes</h2>
      <p className="-mt-3 text-[12.5px] text-muted">Only admins see these.</p>
      {canWrite && (
        <form onSubmit={add} className="flex flex-col gap-2">
          <Textarea rows={3} value={body} onChange={(e) => setBody(e.target.value)} placeholder="Add a note for the team" aria-label="New note" />
          <InlineError message={error} />
          <Button size="sm" type="submit" disabled={!body.trim()} className="self-end">Add note</Button>
        </form>
      )}
      {!notes.data ? <TableSkeleton rows={2} cols={1} /> : notes.data.length === 0 ? <EmptyState title="No notes yet" /> : (
        <ul className="flex flex-col gap-3">
          {notes.data.map((n) => (
            <li key={n.id} className="rounded-lg bg-surface-soft p-3">
              <p className="whitespace-pre-wrap text-[13px] text-ink">{n.body}</p>
              <p className="mt-1 text-[11.5px] text-muted">{n.admin} · {fmtDateTime(n.created_at)}</p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Activity({ id }: { id: string }) {
  const rows = useApi<Paged<AuditRow>>(`/users/${id}/audit?page_size=50`);
  if (rows.error) return <div className="if-card"><ErrorState message={rows.error} /></div>;
  if (!rows.data) return <div className="if-card"><TableSkeleton /></div>;
  if (rows.data.items.length === 0) return <div className="if-card"><EmptyState title="No recorded activity" /></div>;
  return (
    <div className="if-card">
      <Table>
        <thead><tr><Th>When</Th><Th>Who</Th><Th>Action</Th><Th>Reason</Th></tr></thead>
        <tbody>
          {rows.data.items.map((a) => (
            <Tr key={a.id}>
              <Td className="whitespace-nowrap text-muted">{fmtDateTime(a.created_at)}</Td>
              <Td>{a.actor_type === "admin" ? "Admin" : a.actor_type === "user" ? "User" : "System"}</Td>
              <Td className="font-mono text-[12px]">{a.action}</Td>
              <Td className="text-muted">{a.reason ?? "—"}</Td>
            </Tr>
          ))}
        </tbody>
      </Table>
    </div>
  );
}

function Exports({ id }: { id: string }) {
  const rows = useApi<{ id: string; type: string; status: string; created_at: string; expires_at: string | null }[]>(`/users/${id}/exports`, 5000);
  const exports = (rows.data ?? []).filter((r) => r.type === "export");
  if (exports.length === 0) return null;
  return (
    <section className="if-card flex flex-col gap-2 p-5">
      <h2 className="t-title text-ink">Data exports</h2>
      <ul className="divide-y divide-line">
        {exports.map((r) => (
          <li key={r.id} className="flex items-center gap-3 py-2 text-[13px]">
            <StatusBadge value={r.status} />
            <span className="text-muted">{fmtDateTime(r.created_at)}</span>
            {r.status === "completed" && (
              <Button size="sm" variant="ghost" className="ml-auto" onClick={() => download(`/users/${id}/exports/${r.id}/download`, "export.zip")}>
                <Download className="size-4" /> Download
              </Button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
