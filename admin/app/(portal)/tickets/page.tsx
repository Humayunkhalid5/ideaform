"use client";

import { AlertTriangle } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { RequirePermission } from "@/components/shell/guards";
import { StatusBadge } from "@/components/ui/badge";
import { FilterSelect, SearchBox, Tabs } from "@/components/ui/filters";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/states";
import { Pagination, Table, Td, Th, Tr } from "@/components/ui/table";
import { qs, type Paged } from "@/lib/api";
import { fmtRelative } from "@/lib/format";
import type { Ticket } from "@/lib/types";
import { useApi } from "@/lib/use-api";

type View = "open" | "unassigned" | "mine" | "pending" | "breaching" | "resolved" | "all";
type Counts = Record<"open" | "unassigned" | "mine" | "pending" | "breaching", number>;

export default function TicketsPage() {
  const [view, setView] = useState<View>("open");
  const [q, setQ] = useState("");
  const [priority, setPriority] = useState("");
  const [page, setPage] = useState(1);
  const counts = useApi<Counts>("/tickets/counts", 15000);
  const rows = useApi<Paged<Ticket>>(`/tickets${qs({ view, q, priority, page, page_size: 25 })}`, 15000);
  const c = counts.data;

  return (
    <RequirePermission perm="tickets.read">
      <div className="flex flex-col gap-5">
        <PageHeader eyebrow="Support" title="Tickets" description="Ordered by response deadline. A ticket breaches when nobody has answered by its deadline." />
        <Tabs<View>
          value={view}
          onChange={(v) => { setView(v); setPage(1); }}
          tabs={[
            { value: "open", label: "Open", count: c?.open },
            { value: "unassigned", label: "Unassigned", count: c?.unassigned },
            { value: "mine", label: "Mine", count: c?.mine },
            { value: "pending", label: "Waiting on user", count: c?.pending },
            { value: "breaching", label: "Past deadline", count: c?.breaching },
            { value: "resolved", label: "Resolved" },
            { value: "all", label: "All" },
          ]}
        />
        <div className="if-card flex flex-col">
          <div className="flex flex-wrap items-center gap-3 border-b border-line p-4">
            <SearchBox value={q} onChange={(v) => { setQ(v); setPage(1); }} placeholder="Search subject, email or #number" className="min-w-[220px] flex-1" />
            <FilterSelect
              label="Priority"
              value={priority}
              onChange={(v) => { setPriority(v); setPage(1); }}
              options={[
                { value: "", label: "Any" },
                { value: "urgent", label: "Urgent" },
                { value: "high", label: "High" },
                { value: "normal", label: "Normal" },
                { value: "low", label: "Low" },
              ]}
            />
          </div>
          {rows.error ? <ErrorState message={rows.error} onRetry={rows.reload} /> : !rows.data ? <TableSkeleton /> : rows.data.items.length === 0 ? (
            <EmptyState title="No tickets here" body="Nothing is waiting in this view." />
          ) : (
            <>
              <Table>
                <thead>
                  <tr><Th>#</Th><Th>Subject</Th><Th>From</Th><Th>Priority</Th><Th>Status</Th><Th>Assignee</Th><Th>Updated</Th></tr>
                </thead>
                <tbody>
                  {rows.data.items.map((t) => (
                    <Tr key={t.id}>
                      <Td className="font-mono text-muted">{t.number}</Td>
                      <Td>
                        <Link href={`/tickets/${t.id}`} className="font-medium hover:underline">{t.subject}</Link>
                        {t.sla_breached && (
                          <p className="flex items-center gap-1 text-[12px] font-medium text-danger">
                            <AlertTriangle className="size-3.5" /> Past response deadline
                          </p>
                        )}
                      </Td>
                      <Td className="text-muted">{t.user_email ?? "—"}</Td>
                      <Td><StatusBadge value={t.priority} /></Td>
                      <Td><StatusBadge value={t.status} /></Td>
                      <Td className="text-muted">{t.assignee ?? "Unassigned"}</Td>
                      <Td className="whitespace-nowrap text-muted">{fmtRelative(t.updated_at)}</Td>
                    </Tr>
                  ))}
                </tbody>
              </Table>
              <Pagination page={rows.data.page} pageSize={rows.data.page_size} total={rows.data.total} onPage={setPage} />
            </>
          )}
        </div>
      </div>
    </RequirePermission>
  );
}
