"use client";

import { Download } from "lucide-react";
import { Fragment, useState } from "react";

import { RequirePermission } from "@/components/shell/guards";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/field";
import { FilterSelect, SearchBox } from "@/components/ui/filters";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/states";
import { Pagination, Table, Td, Th, Tr } from "@/components/ui/table";
import { download, qs, type Paged } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import type { AuditRow } from "@/lib/types";
import { useApi } from "@/lib/use-api";

export default function AuditPage() {
  const [action, setAction] = useState("");
  const [targetType, setTargetType] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<string | null>(null);
  const filters = { action, target_type: targetType, date_from: from, date_to: to };
  const rows = useApi<Paged<AuditRow>>(`/audit${qs({ ...filters, page, page_size: 50 })}`);

  return (
    <RequirePermission perm="audit.read">
      <div className="flex flex-col gap-5">
        <PageHeader
          eyebrow="Access"
          title="Audit log"
          description="Every change made by admins and every sensitive action by users. Entries cannot be edited or removed."
          actions={<Button size="sm" variant="secondary" onClick={() => download(`/audit/export${qs(filters)}`, "audit.csv")}><Download className="size-4" /> Export CSV</Button>}
        />
        <div className="if-card flex flex-col">
          <div className="flex flex-wrap items-center gap-3 border-b border-line p-4">
            <SearchBox value={action} onChange={(v) => { setAction(v); setPage(1); }} placeholder="Action starts with, e.g. user.suspended" className="min-w-[220px] flex-1" />
            <FilterSelect
              label="Target"
              value={targetType}
              onChange={(v) => { setTargetType(v); setPage(1); }}
              options={[
                { value: "", label: "Any" },
                { value: "user", label: "User" },
                { value: "admin", label: "Admin" },
                { value: "ticket", label: "Ticket" },
                { value: "project", label: "Project" },
                { value: "run", label: "Run" },
                { value: "plan", label: "Plan" },
                { value: "role", label: "Role" },
                { value: "settings", label: "Settings" },
              ]}
            />
            <label className="flex items-center gap-2 text-[12.5px] text-muted">From <Input type="date" className="h-9 w-auto" value={from} onChange={(e) => { setFrom(e.target.value); setPage(1); }} /></label>
            <label className="flex items-center gap-2 text-[12.5px] text-muted">To <Input type="date" className="h-9 w-auto" value={to} onChange={(e) => { setTo(e.target.value); setPage(1); }} /></label>
          </div>
          {rows.error ? <ErrorState message={rows.error} onRetry={rows.reload} /> : !rows.data ? <TableSkeleton /> : rows.data.items.length === 0 ? (
            <EmptyState title="No entries match" />
          ) : (
            <>
              <Table>
                <thead><tr><Th>When</Th><Th>Who</Th><Th>Action</Th><Th>Target</Th><Th>Reason</Th><Th>IP</Th></tr></thead>
                <tbody>
                  {rows.data.items.map((a) => (
                    <Fragment key={a.id}>
                      <Tr className="cursor-pointer" onClick={() => setOpen(open === a.id ? null : a.id)}>
                        <Td className="whitespace-nowrap text-muted">{fmtDateTime(a.created_at)}</Td>
                        <Td>{a.actor_email ?? a.actor_type}</Td>
                        <Td className="font-mono text-[12px]">
                          <button type="button" aria-expanded={open === a.id} className="hover:underline">{a.action}</button>
                        </Td>
                        <Td className="font-mono text-[11.5px] text-muted">{a.target_type ? `${a.target_type}:${(a.target_id ?? "").slice(0, 8)}` : "—"}</Td>
                        <Td className="max-w-[260px] truncate text-muted">{a.reason ?? ""}</Td>
                        <Td className="font-mono text-[11.5px] text-muted">{a.ip ?? ""}</Td>
                      </Tr>
                      {open === a.id && (
                        <tr>
                          <td colSpan={6} className="bg-surface-soft px-4 py-3">
                            <div className="grid gap-3 md:grid-cols-2">
                              {(["before", "after"] as const).map((k) => (
                                <div key={k}>
                                  <p className="t-label mb-1 text-muted">{k}</p>
                                  <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-all font-mono text-[11.5px] text-ink">{a[k] ? JSON.stringify(a[k], null, 2) : "—"}</pre>
                                </div>
                              ))}
                            </div>
                          </td>
                        </tr>
                      )}
                    </Fragment>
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
