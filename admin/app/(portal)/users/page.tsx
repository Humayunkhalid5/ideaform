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
import { fmtDate, fmtRelative } from "@/lib/format";
import type { UserRow } from "@/lib/types";
import { useApi } from "@/lib/use-api";

export default function UsersPage() {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [plan, setPlan] = useState("");
  const [page, setPage] = useState(1);
  const users = useApi<Paged<UserRow>>(`/users${qs({ q, status, plan, page, page_size: 25 })}`);

  return (
    <RequirePermission perm="users.read">
      <div className="flex flex-col gap-5">
        <PageHeader eyebrow="Operations" title="Users" description="Search accounts by email, name or id." />
        <div className="if-card flex flex-col">
          <div className="flex flex-wrap items-center gap-3 border-b border-line p-4">
            <SearchBox value={q} onChange={(v) => { setQ(v); setPage(1); }} placeholder="Search users" className="min-w-[220px] flex-1" />
            <FilterSelect
              label="Status"
              value={status}
              onChange={(v) => { setStatus(v); setPage(1); }}
              options={[
                { value: "", label: "All but deleted" },
                { value: "active", label: "Active" },
                { value: "suspended", label: "Suspended" },
                { value: "pending_deletion", label: "Pending deletion" },
                { value: "deleted", label: "Deleted" },
              ]}
            />
            <FilterSelect
              label="Plan"
              value={plan}
              onChange={(v) => { setPlan(v); setPage(1); }}
              options={[{ value: "", label: "Any" }, { value: "free", label: "Free" }, { value: "pro", label: "Pro" }, { value: "team", label: "Team" }]}
            />
          </div>
          {users.error ? (
            <ErrorState message={users.error} onRetry={users.reload} />
          ) : !users.data ? (
            <TableSkeleton />
          ) : users.data.items.length === 0 ? (
            <EmptyState title="No users match" body="Try another search or filter." />
          ) : (
            <>
              <Table>
                <thead>
                  <tr>
                    <Th>User</Th>
                    <Th>Status</Th>
                    <Th>Plan</Th>
                    <Th className="text-right">Projects</Th>
                    <Th>Signed up</Th>
                    <Th>Last seen</Th>
                  </tr>
                </thead>
                <tbody>
                  {users.data.items.map((u) => (
                    <Tr key={u.id}>
                      <Td>
                        <Link href={`/users/${u.id}`} className="flex flex-col hover:underline">
                          <span className="font-medium">{u.full_name || u.email.split("@")[0]}</span>
                          <span className="text-[12px] text-muted">{u.email}</span>
                        </Link>
                      </Td>
                      <Td><StatusBadge value={u.status} /></Td>
                      <Td>{u.plan?.name ?? "—"}</Td>
                      <Td className="text-right tabular">{u.projects ?? 0}</Td>
                      <Td className="text-muted">{fmtDate(u.created_at)}</Td>
                      <Td className="text-muted">{fmtRelative(u.last_seen_at)}</Td>
                    </Tr>
                  ))}
                </tbody>
              </Table>
              <Pagination page={users.data.page} pageSize={users.data.page_size} total={users.data.total} onPage={setPage} />
            </>
          )}
        </div>
      </div>
    </RequirePermission>
  );
}
