"use client";

import { Plus } from "lucide-react";
import { useState } from "react";

import { RequirePermission } from "@/components/shell/guards";
import { StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input, Select, Textarea } from "@/components/ui/field";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState, InlineError, TableSkeleton } from "@/components/ui/states";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { request } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import { useApi } from "@/lib/use-api";

type Announcement = {
  id: string;
  title: string;
  body: string;
  level: "info" | "warning" | "critical";
  audience: "all" | "free" | "paid";
  starts_at: string | null;
  ends_at: string | null;
  created_at: string;
};

function liveState(a: Announcement): string {
  const now = Date.now();
  if (a.starts_at && new Date(a.starts_at).getTime() > now) return "scheduled";
  if (a.ends_at && new Date(a.ends_at).getTime() <= now) return "ended";
  return "showing";
}

export default function AnnouncementsPage() {
  const rows = useApi<Announcement[]>("/announcements");
  const [editing, setEditing] = useState<Announcement | "new" | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function remove(a: Announcement) {
    setError(null);
    try {
      await request(`/announcements/${a.id}`, { method: "DELETE" });
      await rows.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete.");
    }
  }

  return (
    <RequirePermission perm="announcements.manage">
      <div className="flex flex-col gap-5">
        <PageHeader
          eyebrow="Platform"
          title="Announcements"
          description="Shown as a banner at the top of the product to the chosen audience while the time window is open."
          actions={<Button size="sm" onClick={() => setEditing("new")}><Plus className="size-4" /> New announcement</Button>}
        />
        <InlineError message={error} />
        <div className="if-card">
          {rows.error ? <ErrorState message={rows.error} onRetry={rows.reload} /> : !rows.data ? <TableSkeleton /> : rows.data.length === 0 ? (
            <EmptyState title="No announcements" body="Use one for planned maintenance or a new feature." />
          ) : (
            <Table>
              <thead><tr><Th>Title</Th><Th>Level</Th><Th>Audience</Th><Th>Window</Th><Th>State</Th><Th /></tr></thead>
              <tbody>
                {rows.data.map((a) => (
                  <Tr key={a.id}>
                    <Td><p className="font-medium">{a.title}</p>{a.body && <p className="max-w-[360px] truncate text-[12px] text-muted">{a.body}</p>}</Td>
                    <Td><StatusBadge value={a.level} /></Td>
                    <Td className="text-muted">{a.audience}</Td>
                    <Td className="whitespace-nowrap text-[12.5px] text-muted">{a.starts_at ? fmtDateTime(a.starts_at) : "Now"} → {a.ends_at ? fmtDateTime(a.ends_at) : "no end"}</Td>
                    <Td><StatusBadge value={liveState(a) === "showing" ? "active" : liveState(a) === "scheduled" ? "pending" : "closed"} /></Td>
                    <Td className="whitespace-nowrap text-right">
                      <Button size="sm" variant="ghost" onClick={() => setEditing(a)}>Edit</Button>
                      <Button size="sm" variant="ghost" onClick={() => remove(a)}>Delete</Button>
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </div>
        {editing !== null && (
          <AnnouncementForm key={editing === "new" ? "new" : editing.id} item={editing} onClose={() => setEditing(null)} onSaved={rows.reload} />
        )}
      </div>
    </RequirePermission>
  );
}

const toLocal = (iso: string | null) => {
  if (!iso) return "";
  const d = new Date(iso);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
};

function AnnouncementForm({ item, onClose, onSaved }: { item: Announcement | "new"; onClose: () => void; onSaved: () => void }) {
  const base = item === "new" ? null : item;
  const [form, setForm] = useState({
    title: base?.title ?? "", body: base?.body ?? "", level: base?.level ?? "info", audience: base?.audience ?? "all",
    starts_at: toLocal(base?.starts_at ?? null), ends_at: toLocal(base?.ends_at ?? null),
  });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) => setForm({ ...form, [k]: e.target.value });

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const body = {
      ...form,
      starts_at: form.starts_at ? new Date(form.starts_at).toISOString() : null,
      ends_at: form.ends_at ? new Date(form.ends_at).toISOString() : null,
    };
    try {
      await request(base ? `/announcements/${base.id}` : "/announcements", { method: base ? "PATCH" : "POST", body });
      onSaved();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open onClose={onClose} title={base ? "Edit announcement" : "New announcement"}>
      <form onSubmit={submit} className="flex flex-col gap-3">
        <Field label="Title" htmlFor="a-title"><Input id="a-title" required minLength={2} value={form.title} onChange={set("title")} /></Field>
        <Field label="Message" htmlFor="a-body"><Textarea id="a-body" rows={3} value={form.body} onChange={set("body")} /></Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Level" htmlFor="a-level">
            <Select id="a-level" value={form.level} onChange={set("level")}><option value="info">Information</option><option value="warning">Warning</option><option value="critical">Critical</option></Select>
          </Field>
          <Field label="Audience" htmlFor="a-aud">
            <Select id="a-aud" value={form.audience} onChange={set("audience")}><option value="all">Everyone</option><option value="free">Free plan</option><option value="paid">Paid plans</option></Select>
          </Field>
          <Field label="Starts" htmlFor="a-start" hint="Empty = now"><Input id="a-start" type="datetime-local" value={form.starts_at} onChange={set("starts_at")} /></Field>
          <Field label="Ends" htmlFor="a-end" hint="Empty = until removed"><Input id="a-end" type="datetime-local" value={form.ends_at} onChange={set("ends_at")} /></Field>
        </div>
        <InlineError message={error} />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
          <Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save announcement"}</Button>
        </div>
      </form>
    </Dialog>
  );
}
