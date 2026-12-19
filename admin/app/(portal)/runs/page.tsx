"use client";

import Link from "next/link";
import { useState } from "react";

import { RequirePermission, useAdminSafe } from "@/components/shell/guards";
import { StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { FilterSelect, Tabs } from "@/components/ui/filters";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState, InlineError, TableSkeleton } from "@/components/ui/states";
import { Pagination, Table, Td, Th, Tr } from "@/components/ui/table";
import { qs, request, type Paged } from "@/lib/api";
import { fmtDateTime, fmtNumber } from "@/lib/format";
import type { Run } from "@/lib/types";
import { useApi } from "@/lib/use-api";

type ScrapeJob = {
  id: string;
  project_id: string;
  adapter: string;
  status: string;
  pages_requested: number | null;
  pages_fetched: number | null;
  pages_rejected: number | null;
  error_message: string | null;
  created_at: string;
};

const STATUS_OPTIONS = [
  { value: "", label: "Any" },
  { value: "queued", label: "Queued" },
  { value: "running", label: "Running" },
  { value: "succeeded", label: "Succeeded" },
  { value: "failed", label: "Failed" },
];

export default function RunsPage() {
  const [tab, setTab] = useState<"runs" | "scrape">("runs");
  return (
    <RequirePermission perm="projects.read">
      <div className="flex flex-col gap-5">
        <PageHeader eyebrow="Operations" title="Runs" description="Analyses and research jobs across all users. Refreshes every 5 seconds." />
        <Tabs value={tab} onChange={setTab} tabs={[{ value: "runs", label: "Analyses" }, { value: "scrape", label: "Research jobs" }]} />
        {tab === "runs" ? <RunsTable /> : <ScrapeTable />}
      </div>
    </RequirePermission>
  );
}

function RunsTable() {
  const { can } = useAdminSafe();
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const [error, setError] = useState<string | null>(null);
  const rows = useApi<Paged<Run>>(`/runs${qs({ status, page, page_size: 25 })}`, 5000);

  async function act(run: Run, what: "retry" | "cancel") {
    setError(null);
    try {
      await request(`/runs/${run.id}/${what}`, { method: "POST" });
      await rows.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "That did not work.");
    }
  }

  return (
    <div className="if-card flex flex-col">
      <div className="flex flex-wrap items-center gap-3 border-b border-line p-4">
        <FilterSelect label="Status" value={status} onChange={(v) => { setStatus(v); setPage(1); }} options={STATUS_OPTIONS} />
        <InlineError message={error} />
      </div>
      {rows.error ? <ErrorState message={rows.error} onRetry={rows.reload} /> : !rows.data ? <TableSkeleton /> : rows.data.items.length === 0 ? (
        <EmptyState title="No runs" />
      ) : (
        <>
          <Table>
            <thead>
              <tr><Th>Project</Th><Th>User</Th><Th>Status</Th><Th className="text-right">Tokens</Th><Th className="text-right">Time</Th><Th>Started</Th><Th /></tr>
            </thead>
            <tbody>
              {rows.data.items.map((r) => (
                <Tr key={r.id}>
                  <Td>
                    <Link href={`/projects/${r.project_id}`} className="font-medium hover:underline">{r.project_title}</Link>
                    {r.error_message && <p className="max-w-[360px] truncate text-[12px] text-danger" title={r.error_message}>{r.error_message}</p>}
                  </Td>
                  <Td className="text-muted">{r.user_email}</Td>
                  <Td><StatusBadge value={r.status} /></Td>
                  <Td className="text-right tabular">{fmtNumber(r.tokens)}</Td>
                  <Td className="text-right tabular text-muted">{r.duration_seconds != null ? `${Math.round(r.duration_seconds)} s` : "—"}</Td>
                  <Td className="whitespace-nowrap text-muted">{fmtDateTime(r.started_at)}</Td>
                  <Td className="text-right">
                    {can("runs.manage") && r.status === "failed" && r.agent_name === "analysis" && (
                      <Button size="sm" variant="secondary" onClick={() => act(r, "retry")}>Retry</Button>
                    )}
                    {can("runs.manage") && ["queued", "running", "retrying"].includes(r.status) && (
                      <Button size="sm" variant="ghost" onClick={() => act(r, "cancel")}>Cancel</Button>
                    )}
                  </Td>
                </Tr>
              ))}
            </tbody>
          </Table>
          <Pagination page={rows.data.page} pageSize={rows.data.page_size} total={rows.data.total} onPage={setPage} />
        </>
      )}
    </div>
  );
}

function ScrapeTable() {
  const { can } = useAdminSafe();
  const [page, setPage] = useState(1);
  const [error, setError] = useState<string | null>(null);
  const rows = useApi<Paged<ScrapeJob>>(`/scrape-jobs${qs({ page, page_size: 25 })}`, 5000);

  async function act(job: ScrapeJob, what: "retry" | "cancel") {
    setError(null);
    try {
      await request(`/scrape-jobs/${job.id}/${what}`, { method: "POST" });
      await rows.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "That did not work.");
    }
  }

  return (
    <div className="if-card flex flex-col">
      {error && <div className="border-b border-line p-4"><InlineError message={error} /></div>}
      {rows.error ? <ErrorState message={rows.error} onRetry={rows.reload} /> : !rows.data ? <TableSkeleton /> : rows.data.items.length === 0 ? (
        <EmptyState title="No research jobs" />
      ) : (
        <>
          <Table>
            <thead>
              <tr><Th>Source</Th><Th>Status</Th><Th className="text-right">Pages</Th><Th>Created</Th><Th>Error</Th><Th /></tr>
            </thead>
            <tbody>
              {rows.data.items.map((j) => (
                <Tr key={j.id}>
                  <Td><Link href={`/projects/${j.project_id}`} className="font-mono text-[12px] hover:underline">{j.adapter}</Link></Td>
                  <Td><StatusBadge value={j.status} /></Td>
                  <Td className="text-right tabular">{fmtNumber(j.pages_fetched)} / {fmtNumber(j.pages_requested)}</Td>
                  <Td className="whitespace-nowrap text-muted">{fmtDateTime(j.created_at)}</Td>
                  <Td className="max-w-[300px] truncate text-danger" title={j.error_message ?? undefined}>{j.error_message ?? ""}</Td>
                  <Td className="text-right">
                    {can("runs.manage") && j.status === "failed" && <Button size="sm" variant="secondary" onClick={() => act(j, "retry")}>Resume analysis</Button>}
                    {can("runs.manage") && ["queued", "running"].includes(j.status) && <Button size="sm" variant="ghost" onClick={() => act(j, "cancel")}>Cancel</Button>}
                  </Td>
                </Tr>
              ))}
            </tbody>
          </Table>
          <Pagination page={rows.data.page} pageSize={rows.data.page_size} total={rows.data.total} onPage={setPage} />
        </>
      )}
    </div>
  );
}
