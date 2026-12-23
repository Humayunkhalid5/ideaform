"use client";

import Link from "next/link";

import { DailyBars } from "@/components/charts";
import { RequirePermission, useAdminSafe } from "@/components/shell/guards";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { PageHeader } from "@/components/ui/page-header";
import { Stat } from "@/components/ui/stat";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/states";
import { fmtMoney, fmtNumber, fmtRelative } from "@/lib/format";
import { useApi } from "@/lib/use-api";

type Overview = {
  kpis: Record<string, number>;
  failed_runs: { id: string; project_id: string; project_title: string; user_email: string; agent_name: string; error_message: string | null; finished_at: string | null }[];
  sla_breaches: { id: string; number: number; subject: string; priority: string; user_email: string | null; sla_due_at: string | null }[];
};

export default function OverviewPage() {
  const { can } = useAdminSafe();
  const overview = useApi<Overview>("/metrics/overview", 30_000);
  const signups = useApi<{ day: string; value: number }[]>(can("metrics.read") ? "/metrics/signups?days=30" : null);
  const usage = useApi<{ day: string; tokens: number; runs: number }[]>(can("metrics.read") ? "/metrics/usage?days=30" : null);
  const k = overview.data?.kpis;

  return (
    <RequirePermission perm="dashboard.read">
      <div className="flex flex-col gap-6">
        <PageHeader eyebrow="Operations" title="Overview" description="Accounts, usage, analysis runs and support at a glance. Refreshes every 30 seconds." />
        {overview.error ? (
          <div className="if-card">
            <ErrorState message={overview.error} onRetry={overview.reload} />
          </div>
        ) : (
          <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
            <Stat label="Users" value={k ? fmtNumber(k.users) : "—"} hint={k ? `${fmtNumber(k.signups_7d)} new this week` : undefined} href="/users" />
            <Stat label="Active 7 days" value={k ? fmtNumber(k.active_7d) : "—"} hint={k ? `${fmtNumber(k.suspended)} suspended` : undefined} />
            <Stat label="Runs today" value={k ? fmtNumber(k.runs_today) : "—"} hint={k ? `${fmtNumber(k.runs_in_progress)} in progress` : undefined} href="/runs" />
            <Stat label="Failed runs 24 h" value={k ? fmtNumber(k.failed_runs_24h) : "—"} tone={k && k.failed_runs_24h > 0 ? "danger" : undefined} href="/runs?status=failed" />
            <Stat label="Open tickets" value={k ? fmtNumber(k.open_tickets) : "—"} hint={k ? `${fmtNumber(k.sla_breaching)} past SLA` : undefined} tone={k && k.sla_breaching > 0 ? "warning" : undefined} href="/tickets" />
            <Stat label="Paid users" value={k ? fmtNumber(k.paid_users) : "—"} hint={k ? `${fmtMoney(k.mrr_cents)} monthly` : undefined} />
          </div>
        )}

        {can("metrics.read") && (
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <section className="if-card flex flex-col gap-3 p-5">
              <h2 className="t-title text-ink">Sign-ups, last 30 days</h2>
              {signups.data ? <DailyBars data={signups.data} label="Sign-ups" /> : <TableSkeleton rows={4} cols={1} />}
            </section>
            <section className="if-card flex flex-col gap-3 p-5">
              <h2 className="t-title text-ink">AI tokens used, last 30 days</h2>
              {usage.data ? (
                <DailyBars data={usage.data.map((d) => ({ day: d.day, value: d.tokens }))} label="Tokens" />
              ) : (
                <TableSkeleton rows={4} cols={1} />
              )}
            </section>
          </div>
        )}

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <section className="if-card flex flex-col">
            <div className="flex items-center justify-between px-5 pt-5">
              <h2 className="t-title text-ink">Recent failed runs</h2>
              <Link href="/runs?status=failed" className="text-[12.5px] font-medium text-primary hover:underline">
                All runs
              </Link>
            </div>
            {!overview.data ? (
              <TableSkeleton rows={3} cols={2} />
            ) : overview.data.failed_runs.length === 0 ? (
              <EmptyState title="No failed runs" />
            ) : (
              <ul className="divide-y divide-line px-5 py-2">
                {overview.data.failed_runs.map((r) => (
                  <li key={r.id} className="flex flex-col gap-0.5 py-2.5">
                    <div className="flex items-center gap-2">
                      <StatusBadge value="failed" />
                      <Link href={`/projects/${r.project_id}`} className="truncate text-[13px] font-medium text-ink hover:underline">
                        {r.project_title}
                      </Link>
                      <span className="ml-auto shrink-0 text-[12px] text-muted">{fmtRelative(r.finished_at)}</span>
                    </div>
                    <p className="truncate text-[12px] text-muted">
                      {r.user_email} · {r.error_message || "No error message"}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </section>
          <section className="if-card flex flex-col">
            <div className="flex items-center justify-between px-5 pt-5">
              <h2 className="t-title text-ink">Tickets past their first-response target</h2>
              <Link href="/tickets?view=breaching" className="text-[12.5px] font-medium text-primary hover:underline">
                Inbox
              </Link>
            </div>
            {!overview.data ? (
              <TableSkeleton rows={3} cols={2} />
            ) : overview.data.sla_breaches.length === 0 ? (
              <EmptyState title="Every ticket is within its target" />
            ) : (
              <ul className="divide-y divide-line px-5 py-2">
                {overview.data.sla_breaches.map((t) => (
                  <li key={t.id} className="flex items-center gap-2 py-2.5">
                    <span className="font-mono text-[12px] text-muted">#{t.number}</span>
                    <Link href={`/tickets/${t.id}`} className="min-w-0 flex-1 truncate text-[13px] font-medium text-ink hover:underline">
                      {t.subject}
                    </Link>
                    <StatusBadge value={t.priority} />
                    <Badge tone="danger">due {fmtRelative(t.sla_due_at)}</Badge>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>
    </RequirePermission>
  );
}
