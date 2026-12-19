"use client";

import Link from "next/link";
import { useState } from "react";

import { RequirePermission } from "@/components/shell/guards";
import { StatusBadge } from "@/components/ui/badge";
import { FilterSelect, SearchBox } from "@/components/ui/filters";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/states";
import { Pagination, Table, Td, Th, Tr } from "@/components/ui/table";
import { qs, type Paged } from "@/lib/api";
import { fmtRelative } from "@/lib/format";
import { useApi } from "@/lib/use-api";

type ProjectRow = {
  id: string;
  title: string;
  category: string;
  status: string;
  help_level: string | null;
  updated_at: string;
  user_id: string;
  user_email: string;
};

export default function ProjectsPage() {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const rows = useApi<Paged<ProjectRow>>(`/projects${qs({ q, status, page, page_size: 25 })}`);

  return (
    <RequirePermission perm="projects.read">
      <div className="flex flex-col gap-5">
        <PageHeader eyebrow="Operations" title="Projects" description="Titles and status only. Opening an idea's content needs a reason, which is recorded." />
        <div className="if-card flex flex-col">
          <div className="flex flex-wrap items-center gap-3 border-b border-line p-4">
            <SearchBox value={q} onChange={(v) => { setQ(v); setPage(1); }} placeholder="Search by title or owner email" className="min-w-[220px] flex-1" />
            <FilterSelect
              label="Status"
              value={status}
              onChange={(v) => { setStatus(v); setPage(1); }}
              options={[
                { value: "", label: "Any" },
                { value: "draft", label: "Draft" },
                { value: "analysing", label: "Analysing" },
                { value: "ready", label: "Ready" },
                { value: "archived", label: "Archived" },
              ]}
            />
          </div>
          {rows.error ? (
            <ErrorState message={rows.error} onRetry={rows.reload} />
          ) : !rows.data ? (
            <TableSkeleton />
          ) : rows.data.items.length === 0 ? (
            <EmptyState title="No projects match" />
          ) : (
            <>
              <Table>
                <thead>
                  <tr><Th>Project</Th><Th>Owner</Th><Th>Category</Th><Th>Status</Th><Th>Updated</Th></tr>
                </thead>
                <tbody>
                  {rows.data.items.map((p) => (
                    <Tr key={p.id}>
                      <Td><Link href={`/projects/${p.id}`} className="font-medium hover:underline">{p.title}</Link></Td>
                      <Td><Link href={`/users/${p.user_id}`} className="text-muted hover:text-ink hover:underline">{p.user_email}</Link></Td>
                      <Td className="text-muted">{p.category}</Td>
                      <Td><StatusBadge value={p.status} /></Td>
                      <Td className="text-muted">{fmtRelative(p.updated_at)}</Td>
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
