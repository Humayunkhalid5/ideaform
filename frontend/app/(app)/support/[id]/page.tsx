"use client";

import { ArrowLeft, Star } from "lucide-react";
import Link from "next/link";
import { use, useCallback, useEffect, useState } from "react";

import { ErrorNotice } from "@/components/states/ErrorNotice";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Textarea } from "@/components/ui/field";
import { PageHeader } from "@/components/ui/page-header";
import { PageSkeleton } from "@/components/ui/skeleton";
import { saas, TICKET_STATUS, type TicketDetail } from "@/lib/saas";
import { cn, formatRelative } from "@/lib/utils";

export default function TicketPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [ticket, setTicket] = useState<TicketDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const load = useCallback(() => {
    setError(null);
    saas.ticket(id).then(setTicket).catch((err: Error) => setError(err.message));
  }, [id]);
  useEffect(load, [load]);

  async function send(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setActionError(null);
    try {
      setTicket(await saas.reply(id, body));
      setBody("");
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Could not send.");
    } finally {
      setBusy(false);
    }
  }

  async function act(fn: () => Promise<unknown>) {
    setActionError(null);
    try {
      await fn();
      load();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "That did not work.");
    }
  }

  if (error) return <ErrorNotice message={error} onRetry={load} />;
  if (!ticket) return <PageSkeleton cards={2} />;
  const done = ticket.status === "resolved" || ticket.status === "closed";
  const status = TICKET_STATUS[ticket.status];

  return (
    <div className="flex flex-col gap-6">
      <Link href="/support" className="flex w-fit items-center gap-1.5 text-[12.5px] text-muted hover:text-ink">
        <ArrowLeft className="size-3.5" /> All requests
      </Link>
      <PageHeader
        eyebrow={`Request #${ticket.number}`}
        title={ticket.subject}
        meta={ticket.category}
        actions={
          <>
            <Badge tone={status.tone}>{status.label}</Badge>
            {!done && <Button size="sm" variant="secondary" onClick={() => act(() => saas.resolve(id))}>My problem is solved</Button>}
          </>
        }
      />

      <ol className="flex flex-col gap-3" aria-label="Conversation">
        {ticket.messages.map((m) => (
          <li
            key={m.id}
            className={cn(
              "flex flex-col gap-1.5 rounded-card border p-4",
              m.author_type === "user" ? "border-line bg-surface sm:ml-12" : m.author_type === "admin" ? "border-primary/25 bg-primary-soft sm:mr-12" : "border-dashed border-line bg-transparent",
            )}
          >
            <div className="flex items-center gap-2 text-[12px]">
              <span className="font-semibold text-ink">{m.author_type === "user" ? "You" : m.author_type === "admin" ? "IdeaForm support" : "IdeaForm"}</span>
              <span className="ml-auto text-muted">{formatRelative(m.created_at)}</span>
            </div>
            <p className="whitespace-pre-wrap text-[13.5px] leading-relaxed text-ink">{m.body}</p>
          </li>
        ))}
      </ol>

      {actionError && <p role="alert" className="text-[13px] text-danger">{actionError}</p>}

      {done ? (
        <Card className="flex flex-col gap-3">
          <p className="text-[13.5px] text-ink">
            {ticket.satisfaction ? "Thank you for rating this request." : "How did we do?"} You can still write below to reopen it.
          </p>
          <div className="flex gap-1" role="radiogroup" aria-label="Rate the help you got">
            {[1, 2, 3, 4, 5].map((n) => (
              <button
                key={n}
                type="button"
                role="radio"
                aria-checked={ticket.satisfaction === n}
                aria-label={`${n} of 5`}
                onClick={() => act(() => saas.rate(id, n))}
                className="grid size-9 place-items-center rounded-lg text-muted transition-colors hover:bg-surface-soft"
              >
                <Star className={cn("size-5", ticket.satisfaction && n <= ticket.satisfaction ? "fill-current text-warning" : "")} />
              </button>
            ))}
          </div>
        </Card>
      ) : null}

      <Card>
        <form onSubmit={send} className="flex flex-col gap-3">
          <Textarea rows={4} required value={body} onChange={(e) => setBody(e.target.value)} aria-label="Your reply" placeholder="Write a reply" />
          <Button type="submit" size="sm" disabled={busy || !body.trim()} className="self-end">{busy ? "Sending…" : "Send reply"}</Button>
        </form>
      </Card>
    </div>
  );
}
