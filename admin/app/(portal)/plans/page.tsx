"use client";

import { Plus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { RequirePermission, useAdminSafe } from "@/components/shell/guards";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input, Select } from "@/components/ui/field";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState, InlineError, TableSkeleton } from "@/components/ui/states";
import { Pagination, Table, Td, Th, Tr } from "@/components/ui/table";
import { qs, request, type Paged } from "@/lib/api";
import { fmtDate, fmtMoney, fmtNumber } from "@/lib/format";
import type { Plan } from "@/lib/types";
import { useApi } from "@/lib/use-api";

type Subscription = {
  id: string;
  user_id: string;
  user_email: string;
  plan_name: string;
  status: string;
  provider: string | null;
  current_period_end: string | null;
  created_at: string;
};

const limit = (n: number | null) => (n == null ? "Unlimited" : fmtNumber(n));

export default function PlansPage() {
  const { can } = useAdminSafe();
  const plans = useApi<Plan[]>("/plans");
  const [editing, setEditing] = useState<Plan | "new" | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function remove(plan: Plan) {
    setError(null);
    try {
      await request(`/plans/${plan.id}`, { method: "DELETE" });
      await plans.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not remove the plan.");
    }
  }

  return (
    <RequirePermission perm="billing.read">
      <div className="flex flex-col gap-5">
        <PageHeader
          eyebrow="Platform"
          title="Plans"
          description="Limits apply to every account on a plan. No payment provider is connected; plan changes are made by hand."
          actions={can("billing.write") && <Button size="sm" onClick={() => setEditing("new")}><Plus className="size-4" /> New plan</Button>}
        />
        <InlineError message={error} />
        <div className="if-card">
          {plans.error ? <ErrorState message={plans.error} onRetry={plans.reload} /> : !plans.data ? <TableSkeleton /> : (
            <Table>
              <thead>
                <tr><Th>Plan</Th><Th className="text-right">Price</Th><Th className="text-right">Tokens a day</Th><Th className="text-right">Projects</Th><Th className="text-right">Runs a month</Th><Th className="text-right">Users</Th><Th /></tr>
              </thead>
              <tbody>
                {plans.data.map((p) => (
                  <Tr key={p.id}>
                    <Td>
                      <span className="font-medium">{p.name}</span> <span className="font-mono text-[11.5px] text-muted">{p.key}</span>
                      {!p.is_active && <Badge className="ml-2">not offered</Badge>}
                    </Td>
                    <Td className="text-right tabular">{p.price_cents ? `${fmtMoney(p.price_cents, p.currency)} / ${p.interval}` : "Free"}</Td>
                    <Td className="text-right tabular">{limit(p.daily_token_limit)}</Td>
                    <Td className="text-right tabular">{limit(p.max_projects)}</Td>
                    <Td className="text-right tabular">{limit(p.max_runs_per_month)}</Td>
                    <Td className="text-right tabular">{fmtNumber(p.users)}</Td>
                    <Td className="whitespace-nowrap text-right">
                      {can("billing.write") && (
                        <>
                          <Button size="sm" variant="ghost" onClick={() => setEditing(p)}>Edit</Button>
                          {p.is_active && <Button size="sm" variant="ghost" onClick={() => remove(p)}>{p.users ? "Stop offering" : "Delete"}</Button>}
                        </>
                      )}
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </div>
        <Subscriptions />
        <PlanDialog plan={editing} onClose={() => setEditing(null)} onSaved={plans.reload} />
      </div>
    </RequirePermission>
  );
}

function Subscriptions() {
  const [page, setPage] = useState(1);
  const rows = useApi<Paged<Subscription>>(`/subscriptions${qs({ page, page_size: 25 })}`);
  return (
    <section className="if-card flex flex-col">
      <h2 className="t-title border-b border-line p-4 text-ink">Subscriptions</h2>
      {rows.error ? <ErrorState message={rows.error} onRetry={rows.reload} /> : !rows.data ? <TableSkeleton rows={3} /> : rows.data.items.length === 0 ? (
        <EmptyState title="No subscriptions" body="Paid plans set on a user appear here." />
      ) : (
        <>
          <Table>
            <thead><tr><Th>User</Th><Th>Plan</Th><Th>Status</Th><Th>Since</Th></tr></thead>
            <tbody>
              {rows.data.items.map((s) => (
                <Tr key={s.id}>
                  <Td><Link href={`/users/${s.user_id}`} className="hover:underline">{s.user_email}</Link></Td>
                  <Td>{s.plan_name}</Td>
                  <Td><StatusBadge value={s.status} /></Td>
                  <Td className="text-muted">{fmtDate(s.created_at)}</Td>
                </Tr>
              ))}
            </tbody>
          </Table>
          <Pagination page={rows.data.page} pageSize={rows.data.page_size} total={rows.data.total} onPage={setPage} />
        </>
      )}
    </section>
  );
}

type FormState = { key: string; name: string; price: string; currency: string; interval: string; tokens: string; projects: string; runs: string; is_active: boolean };

function toForm(plan: Plan | "new" | null): FormState {
  if (!plan || plan === "new") return { key: "", name: "", price: "0", currency: "usd", interval: "month", tokens: "", projects: "", runs: "", is_active: true };
  const s = (n: number | null) => (n == null ? "" : String(n));
  return {
    key: plan.key, name: plan.name, price: (plan.price_cents / 100).toString(), currency: plan.currency, interval: plan.interval,
    tokens: s(plan.daily_token_limit), projects: s(plan.max_projects), runs: s(plan.max_runs_per_month), is_active: plan.is_active,
  };
}

function PlanDialog({ plan, onClose, onSaved }: { plan: Plan | "new" | null; onClose: () => void; onSaved: () => void }) {
  return plan === null ? null : <PlanForm key={plan === "new" ? "new" : plan.id} plan={plan} onClose={onClose} onSaved={onSaved} />;
}

function PlanForm({ plan, onClose, onSaved }: { plan: Plan | "new"; onClose: () => void; onSaved: () => void }) {
  const [form, setForm] = useState<FormState>(() => toForm(plan));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof FormState) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setForm({ ...form, [k]: e.target.value });
  const num = (v: string) => (v.trim() === "" ? null : Number(v));

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const limits = { daily_token_limit: num(form.tokens), max_projects: num(form.projects), max_runs_per_month: num(form.runs) };
    const common = {
      name: form.name, price_cents: Math.round(Number(form.price || 0) * 100), currency: form.currency, interval: form.interval, is_active: form.is_active,
    };
    try {
      if (plan === "new") {
        await request("/plans", { method: "POST", body: { key: form.key, ...common, ...limits } });
      } else {
        const clear = Object.entries(limits).filter(([, v]) => v === null).map(([k]) => k);
        const set = Object.fromEntries(Object.entries(limits).filter(([, v]) => v !== null));
        await request(`/plans/${plan.id}`, { method: "PATCH", body: { ...common, ...set, clear } });
      }
      onSaved();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open onClose={onClose} title={plan === "new" ? "New plan" : `Edit ${plan.name}`} description="Empty limits mean unlimited (tokens fall back to the platform default).">
      <form onSubmit={submit} className="flex flex-col gap-3">
        <div className="grid grid-cols-2 gap-3">
          <Field label="Name" htmlFor="p-name"><Input id="p-name" required value={form.name} onChange={set("name")} /></Field>
          <Field label="Key" htmlFor="p-key" hint="Lowercase, fixed once created">
            <Input id="p-key" required pattern="[a-z][a-z0-9_]{1,40}" disabled={plan !== "new"} value={form.key} onChange={set("key")} />
          </Field>
        </div>
        <div className="grid grid-cols-3 gap-3">
          <Field label="Price" htmlFor="p-price"><Input id="p-price" inputMode="decimal" value={form.price} onChange={set("price")} /></Field>
          <Field label="Currency" htmlFor="p-cur"><Input id="p-cur" value={form.currency} onChange={set("currency")} /></Field>
          <Field label="Billed" htmlFor="p-int">
            <Select id="p-int" value={form.interval} onChange={set("interval")}><option value="month">Monthly</option><option value="year">Yearly</option><option value="none">Never</option></Select>
          </Field>
        </div>
        <div className="grid grid-cols-3 gap-3">
          <Field label="Tokens a day" htmlFor="p-tok"><Input id="p-tok" inputMode="numeric" value={form.tokens} onChange={set("tokens")} /></Field>
          <Field label="Projects" htmlFor="p-proj"><Input id="p-proj" inputMode="numeric" value={form.projects} onChange={set("projects")} /></Field>
          <Field label="Runs a month" htmlFor="p-runs"><Input id="p-runs" inputMode="numeric" value={form.runs} onChange={set("runs")} /></Field>
        </div>
        <label className="flex items-center gap-2 text-[13px] text-ink">
          <input type="checkbox" checked={form.is_active} onChange={(e) => setForm({ ...form, is_active: e.target.checked })} /> Offer this plan
        </label>
        <InlineError message={error} />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
          <Button type="submit" disabled={busy}>{busy ? "Saving…" : "Save plan"}</Button>
        </div>
      </form>
    </Dialog>
  );
}
