"use client";

import { AlertTriangle, ArrowLeft, Lock } from "lucide-react";
import Link from "next/link";
import { use, useState } from "react";

import { RequirePermission, useAdminSafe } from "@/components/shell/guards";
import { StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, Select, Textarea } from "@/components/ui/field";
import { ErrorState, InlineError, TableSkeleton } from "@/components/ui/states";
import { request, type Paged } from "@/lib/api";
import { fmtDateTime, fmtRelative } from "@/lib/format";
import type { Admin, TicketDetail } from "@/lib/types";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

type Canned = { id: string; title: string; body: string; category: string | null };

export default function TicketPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { admin, can } = useAdminSafe();
  const ticket = useApi<TicketDetail>(`/tickets/${id}`, 15000);
  const canned = useApi<Canned[]>("/canned-responses");
  const admins = useApi<Paged<Admin>>(can("tickets.assign") && can("admins.manage") ? "/admins?page_size=100" : null);
  const [body, setBody] = useState("");
  const [internal, setInternal] = useState(false);
  const [nextStatus, setNextStatus] = useState("pending");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function send(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const result = await request<TicketDetail>(`/tickets/${id}/messages`, {
        method: "POST",
        body: { body, internal, status: internal ? null : nextStatus },
      });
      ticket.setData(result);
      setBody("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send.");
    } finally {
      setBusy(false);
    }
  }

  async function patch(changes: Record<string, unknown>, path = "") {
    setError(null);
    try {
      const result = await request<TicketDetail>(`/tickets/${id}${path}`, { method: path ? "POST" : "PATCH", body: changes });
      ticket.setData(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update.");
    }
  }

  if (ticket.error) return <div className="if-card"><ErrorState message={ticket.error} onRetry={ticket.reload} /></div>;
  const t = ticket.data;

  return (
    <RequirePermission perm="tickets.read">
      <div className="flex flex-col gap-5">
        <Link href="/tickets" className="flex w-fit items-center gap-1.5 text-[12.5px] text-muted hover:text-ink">
          <ArrowLeft className="size-3.5" /> Tickets
        </Link>
        {!t ? (
          <div className="if-card"><TableSkeleton rows={4} cols={2} /></div>
        ) : (
          <>
            <div className="flex flex-col gap-1">
              <p className="t-label text-primary">Ticket #{t.number}</p>
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="t-section text-ink">{t.subject}</h1>
                <StatusBadge value={t.status} />
                <StatusBadge value={t.priority} />
              </div>
              {t.sla_breached && (
                <p className="flex items-center gap-1.5 text-[13px] font-medium text-danger">
                  <AlertTriangle className="size-4" /> First reply was due {fmtRelative(t.sla_due_at)}
                </p>
              )}
            </div>

            <div className="grid gap-4 lg:grid-cols-[1fr_300px]">
              <div className="flex min-w-0 flex-col gap-4">
                <ol className="flex flex-col gap-3" aria-label="Conversation">
                  {t.messages.map((m) => (
                    <li
                      key={m.id}
                      className={cn(
                        "rounded-card border p-4",
                        m.is_internal_note
                          ? "border-warning/40 bg-warning-soft"
                          : m.author_type === "admin"
                            ? "border-line bg-surface"
                            : "border-line bg-surface-soft",
                      )}
                    >
                      <div className="mb-1.5 flex flex-wrap items-center gap-2 text-[12px]">
                        <span className="font-semibold text-ink">{m.author ?? (m.author_type === "system" ? "IdeaForm" : "User")}</span>
                        <span className="text-muted">{m.author_type === "admin" ? "Team" : m.author_type === "user" ? "Customer" : "System"}</span>
                        {m.is_internal_note && (
                          <span className="flex items-center gap-1 font-medium text-warning"><Lock className="size-3" /> Internal note</span>
                        )}
                        <span className="ml-auto text-muted">{fmtDateTime(m.created_at)}</span>
                      </div>
                      <p className="whitespace-pre-wrap text-[13.5px] leading-relaxed text-ink">{m.body}</p>
                    </li>
                  ))}
                </ol>

                {can("tickets.reply") && (
                  <form onSubmit={send} className="if-card flex flex-col gap-3 p-4">
                    <div className="flex flex-wrap items-center gap-2">
                      <div role="tablist" aria-label="Message type" className="flex rounded-lg bg-surface-soft p-0.5">
                        {[
                          { value: false, label: "Reply to customer" },
                          { value: true, label: "Internal note" },
                        ].map((o) => (
                          <button
                            key={o.label}
                            type="button"
                            role="tab"
                            aria-selected={internal === o.value}
                            onClick={() => setInternal(o.value)}
                            className={cn(
                              "h-8 rounded-md px-3 text-[12.5px] font-medium transition-colors",
                              internal === o.value ? "bg-surface text-ink shadow-sm" : "text-muted hover:text-ink",
                            )}
                          >
                            {o.label}
                          </button>
                        ))}
                      </div>
                      {(canned.data ?? []).length > 0 && (
                        <Select
                          aria-label="Insert a canned reply"
                          className="ml-auto h-8 w-auto py-0 text-[12.5px]"
                          value=""
                          onChange={(e) => {
                            const item = canned.data?.find((c) => c.id === e.target.value);
                            if (item) setBody((b) => (b ? `${b}\n\n${item.body}` : item.body));
                          }}
                        >
                          <option value="">Insert canned reply</option>
                          {canned.data!.map((c) => <option key={c.id} value={c.id}>{c.title}</option>)}
                        </Select>
                      )}
                    </div>
                    <Textarea
                      rows={5}
                      value={body}
                      onChange={(e) => setBody(e.target.value)}
                      aria-label={internal ? "Internal note" : "Reply"}
                      placeholder={internal ? "Only the team sees this" : "The customer gets this by email and in the app"}
                    />
                    <InlineError message={error} />
                    <div className="flex flex-wrap items-center justify-end gap-2">
                      {!internal && (
                        <Select aria-label="Status after sending" className="h-9 w-auto py-0 text-[13px]" value={nextStatus} onChange={(e) => setNextStatus(e.target.value)}>
                          <option value="pending">Then wait on the customer</option>
                          <option value="resolved">Then mark resolved</option>
                          {can("tickets.manage") && <option value="on_hold">Then put on hold</option>}
                          {can("tickets.manage") && <option value="open">Keep open</option>}
                        </Select>
                      )}
                      <Button type="submit" size="sm" disabled={busy || !body.trim()}>
                        {busy ? "Sending…" : internal ? "Add note" : "Send reply"}
                      </Button>
                    </div>
                  </form>
                )}
              </div>

              <aside className="flex flex-col gap-4">
                <section className="if-card flex flex-col gap-3 p-4">
                  <h2 className="t-title text-ink">Details</h2>
                  <dl className="flex flex-col gap-2 text-[13px]">
                    <div className="flex justify-between gap-2"><dt className="text-muted">Category</dt><dd className="text-ink">{t.category}</dd></div>
                    <div className="flex justify-between gap-2"><dt className="text-muted">Opened</dt><dd className="text-ink">{fmtDateTime(t.created_at)}</dd></div>
                    <div className="flex justify-between gap-2"><dt className="text-muted">Reply due</dt><dd className="text-ink">{t.first_response_at ? "Answered" : fmtDateTime(t.sla_due_at)}</dd></div>
                    <div className="flex justify-between gap-2"><dt className="text-muted">Assignee</dt><dd className="text-ink">{t.assignee ?? "Unassigned"}</dd></div>
                    {t.satisfaction != null && <div className="flex justify-between gap-2"><dt className="text-muted">Rating</dt><dd className="text-ink">{t.satisfaction} / 5</dd></div>}
                  </dl>
                  {can("tickets.manage") && (
                    <div className="grid grid-cols-2 gap-2">
                      <Field label="Status" htmlFor="t-status">
                        <Select id="t-status" value={t.status} onChange={(e) => patch({ status: e.target.value })}>
                          {["open", "pending", "on_hold", "resolved", "closed"].map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}
                        </Select>
                      </Field>
                      <Field label="Priority" htmlFor="t-priority">
                        <Select id="t-priority" value={t.priority} onChange={(e) => patch({ priority: e.target.value })}>
                          {["urgent", "high", "normal", "low"].map((p) => <option key={p} value={p}>{p}</option>)}
                        </Select>
                      </Field>
                    </div>
                  )}
                  {admins.data ? (
                    <Field label="Assign to" htmlFor="t-assignee">
                      <Select
                        id="t-assignee"
                        value={t.assignee_id ?? ""}
                        onChange={(e) => patch(e.target.value ? { assignee_id: e.target.value } : { unassign: true }, "/assign")}
                      >
                        <option value="">Unassigned</option>
                        {admins.data.items.filter((a) => a.status === "active").map((a) => (
                          <option key={a.id} value={a.id}>{a.full_name || a.email}</option>
                        ))}
                      </Select>
                    </Field>
                  ) : (
                    can("tickets.reply") && t.assignee_id !== admin.id && (
                      <Button size="sm" variant="secondary" onClick={() => patch({ assignee_id: admin.id })}>Assign to me</Button>
                    )
                  )}
                  {!can("tickets.manage") && can("tickets.reply") && !["resolved", "closed"].includes(t.status) && (
                    <Button size="sm" variant="ghost" onClick={() => patch({ status: "resolved" })}>Mark resolved</Button>
                  )}
                </section>

                {t.context.user && (
                  <section className="if-card flex flex-col gap-2 p-4">
                    <h2 className="t-title text-ink">Customer</h2>
                    <Link href={`/users/${t.context.user.id}`} className="text-[13px] font-medium text-ink hover:underline">
                      {t.context.user.full_name || t.context.user.email}
                    </Link>
                    <p className="text-[12.5px] text-muted">{t.context.user.email}</p>
                    <div className="flex flex-wrap gap-1.5">
                      <StatusBadge value={t.context.user.status} />
                      {t.context.plan && <span className="text-[12px] text-muted">{t.context.plan.name} plan</span>}
                    </div>
                    <p className="text-[12px] text-muted">Customer since {fmtDateTime(t.context.user.created_at)}</p>
                  </section>
                )}

                {(t.context.recent_runs ?? []).length > 0 && (
                  <section className="if-card flex flex-col gap-2 p-4">
                    <h2 className="t-title text-ink">Recent analyses</h2>
                    <ul className="flex flex-col gap-2">
                      {t.context.recent_runs!.map((r) => (
                        <li key={r.id} className="flex flex-col gap-0.5 text-[12.5px]">
                          <div className="flex items-center gap-2">
                            <span className="truncate text-ink">{r.project_title}</span>
                            <StatusBadge value={r.status} className="ml-auto" />
                          </div>
                          {r.error_message && <span className="truncate text-danger" title={r.error_message}>{r.error_message}</span>}
                          <span className="text-muted">{fmtRelative(r.started_at)}</span>
                        </li>
                      ))}
                    </ul>
                  </section>
                )}
              </aside>
            </div>
          </>
        )}
      </div>
    </RequirePermission>
  );
}
