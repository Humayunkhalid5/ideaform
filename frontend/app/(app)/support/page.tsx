"use client";

import { LifeBuoy, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { EmptyState } from "@/components/states/EmptyState";
import { ErrorNotice } from "@/components/states/ErrorNotice";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Field, Input, Select, Textarea } from "@/components/ui/field";
import { PageHeader } from "@/components/ui/page-header";
import { PageSkeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { saas, TICKET_CATEGORIES, TICKET_STATUS, type Ticket, type TicketCategory } from "@/lib/saas";
import type { Project } from "@/lib/types";
import { formatRelative } from "@/lib/utils";

export default function SupportPage() {
  const router = useRouter();
  const [tickets, setTickets] = useState<Ticket[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [composing, setComposing] = useState(false);

  const load = useCallback(() => {
    setError(null);
    saas.tickets().then(setTickets).catch((err: Error) => setError(err.message));
  }, []);
  useEffect(load, [load]);

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        eyebrow="Account"
        title="Help and support"
        description="Ask a question or report a problem. Replies arrive here and by email."
        actions={!composing && <Button size="sm" onClick={() => setComposing(true)}><Plus className="size-4" /> New request</Button>}
      />
      {composing && <NewTicket onCancel={() => setComposing(false)} onCreated={(id) => router.push(`/support/${id}`)} />}
      {error ? (
        <ErrorNotice message={error} onRetry={load} />
      ) : tickets === null ? (
        <PageSkeleton cards={2} />
      ) : tickets.length === 0 ? (
        !composing && (
          <EmptyState
            title="No requests yet"
            body="If something in IdeaForm does not work as you expect, tell us here."
            action={<Button size="sm" onClick={() => setComposing(true)}><LifeBuoy className="size-4" /> Ask for help</Button>}
          />
        )
      ) : (
        <ul className="if-card divide-y divide-line">
          {tickets.map((t) => (
            <li key={t.id}>
              <Link href={`/support/${t.id}`} className="flex flex-col gap-1 px-5 py-4 transition-colors hover:bg-surface-soft sm:flex-row sm:items-center sm:gap-4">
                <span className="font-mono text-[12px] text-muted">#{t.number}</span>
                <span className="min-w-0 flex-1 truncate text-[14px] font-medium text-ink">{t.subject}</span>
                <span className="text-[12px] text-muted">{t.category}</span>
                <Badge tone={TICKET_STATUS[t.status].tone}>{TICKET_STATUS[t.status].label}</Badge>
                <span className="text-[12px] text-muted sm:w-24 sm:text-right">{formatRelative(t.updated_at)}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function NewTicket({ onCancel, onCreated }: { onCancel: () => void; onCreated: (id: string) => void }) {
  const [subject, setSubject] = useState("");
  const [category, setCategory] = useState<TicketCategory>("Other");
  const [body, setBody] = useState("");
  const [projectId, setProjectId] = useState("");
  const [projects, setProjects] = useState<Project[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.projects().then(setProjects).catch(() => setProjects([]));
  }, []);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const ticket = await saas.createTicket({ subject, category, body, project_id: projectId || null });
      onCreated(ticket.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send your request.");
      setBusy(false);
    }
  }

  return (
    <Card>
      <form onSubmit={submit} className="flex flex-col gap-4">
        <h2 className="t-title text-ink">New request</h2>
        <Field label="Subject" htmlFor="t-subject">
          <Input id="t-subject" required minLength={3} maxLength={300} value={subject} onChange={(e) => setSubject(e.target.value)} placeholder="The analysis stopped at the research step" />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Topic" htmlFor="t-cat">
            <Select id="t-cat" value={category} onChange={(e) => setCategory(e.target.value as TicketCategory)}>
              {TICKET_CATEGORIES.map((c) => <option key={c} value={c}>{c}</option>)}
            </Select>
          </Field>
          <Field label="Project" htmlFor="t-proj" hint="Optional">
            <Select id="t-proj" value={projectId} onChange={(e) => setProjectId(e.target.value)}>
              <option value="">Not about one project</option>
              {projects.map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}
            </Select>
          </Field>
        </div>
        <Field label="What happened?" htmlFor="t-body" hint="Steps, what you expected and what you saw">
          <Textarea id="t-body" required minLength={5} rows={6} value={body} onChange={(e) => setBody(e.target.value)} />
        </Field>
        {error && <p role="alert" className="text-[13px] text-danger">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" size="sm" onClick={onCancel}>Cancel</Button>
          <Button type="submit" size="sm" disabled={busy}>{busy ? "Sending…" : "Send request"}</Button>
        </div>
      </form>
    </Card>
  );
}
