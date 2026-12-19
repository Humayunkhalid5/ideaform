"use client";

import { Download, LifeBuoy } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { ErrorNotice } from "@/components/states/ErrorNotice";
import { Badge } from "@/components/ui/badge";
import { Button, buttonStyles } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Field, Input } from "@/components/ui/field";
import { PageHeader } from "@/components/ui/page-header";
import { PageSkeleton } from "@/components/ui/skeleton";
import { clearToken } from "@/lib/api";
import { saas, type DataRequest, type Limits, type Me, type PublicConfig, type UsageDay } from "@/lib/saas";
import { cn, formatDate, formatRelative } from "@/lib/utils";

const nf = new Intl.NumberFormat("en");

export default function AccountPage() {
  const [me, setMe] = useState<Me | null>(null);
  const [usage, setUsage] = useState<{ limits: Limits; days: UsageDay[] } | null>(null);
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    setError(null);
    Promise.all([saas.me(), saas.usage(30), saas.config().catch(() => ({}) as PublicConfig)])
      .then(([m, u, c]) => {
        setMe(m);
        setUsage(u);
        setConfig(c);
      })
      .catch((err: Error) => setError(err.message));
  }, []);
  useEffect(load, [load]);

  if (error) return <ErrorNotice message={error} onRetry={load} />;
  if (!me || !usage) return <PageSkeleton cards={3} />;
  const flags = config?.feature_flags ?? {};
  const l = usage.limits;

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        eyebrow="Account"
        title="Account and usage"
        meta={l.plan ? `${l.plan.name} plan` : undefined}
        description={`${me.full_name ? `${me.full_name} · ` : ""}${me.email} · member since ${formatDate(me.created_at)}`}
        actions={<Link href="/support" className={buttonStyles("secondary", "sm")}><LifeBuoy className="size-4" /> Help and support</Link>}
      />

      <section className="grid gap-4 md:grid-cols-3" aria-label="Plan limits">
        <Meter label="AI tokens today" used={l.tokens_today} limit={l.daily_token_limit} hint="Resets at midnight UTC" />
        <Meter label="Analyses this month" used={l.runs_this_month} limit={l.max_runs_per_month} hint="Full analyses started this calendar month" />
        <Meter label="Projects" used={l.projects} limit={l.max_projects} hint="Delete or archive old projects to free a slot" />
      </section>

      <Card className="flex flex-col gap-3">
        <h2 className="t-title text-ink">Last 30 days</h2>
        <UsageStrip days={usage.days} />
        <p className="text-[12.5px] text-muted">
          {nf.format(usage.days.reduce((s, d) => s + d.tokens, 0))} tokens, {nf.format(usage.days.reduce((s, d) => s + d.runs, 0))} analyses and{" "}
          {nf.format(usage.days.reduce((s, d) => s + d.research_pages, 0))} research pages.
        </p>
      </Card>

      {flags.data_export !== false && <ExportCard />}
      {flags.self_service_delete !== false && !me.impersonated && <DeleteCard />}
    </div>
  );
}

function Meter({ label, used, limit, hint }: { label: string; used: number; limit: number | null; hint: string }) {
  const share = limit ? Math.min(1, used / limit) : 0;
  const tone = share >= 1 ? "bg-danger" : share >= 0.8 ? "bg-warning" : "bg-primary";
  return (
    <Card className="flex flex-col gap-2">
      <p className="t-label text-muted">{label}</p>
      <p className="text-[20px] font-semibold tracking-tight text-ink tabular">
        {nf.format(used)} <span className="text-[13px] font-normal text-muted">{limit != null ? `of ${nf.format(limit)}` : "· no limit"}</span>
      </p>
      {limit != null && (
        <div
          className="h-1.5 overflow-hidden rounded-full bg-surface-soft"
          role="meter"
          aria-label={label}
          aria-valuemin={0}
          aria-valuemax={limit}
          aria-valuenow={Math.min(used, limit)}
        >
          <div className={cn("h-full origin-left rounded-full transition-transform duration-500", tone)} style={{ transform: `scaleX(${share})` }} />
        </div>
      )}
      <p className="text-[12px] text-muted">{share >= 1 ? "Limit reached. " : ""}{hint}</p>
    </Card>
  );
}

/** One thin bar per day; the exact figure is in each bar's label and tooltip. */
function UsageStrip({ days }: { days: UsageDay[] }) {
  const max = Math.max(1, ...days.map((d) => d.tokens));
  return (
    <div className="flex h-24 items-end gap-[2px]" role="list" aria-label="AI tokens per day">
      {days.map((d) => (
        <div
          key={d.day}
          role="listitem"
          aria-label={`${formatDate(d.day)}: ${nf.format(d.tokens)} tokens`}
          title={`${formatDate(d.day)}: ${nf.format(d.tokens)} tokens, ${d.runs} analyses`}
          className="group flex h-full flex-1 items-end"
        >
          <div
            className="w-full rounded-t-[4px] bg-primary/80 transition-colors group-hover:bg-primary"
            style={{ height: d.tokens ? `${Math.max(4, (d.tokens / max) * 100)}%` : "2px", opacity: d.tokens ? 1 : 0.35 }}
          />
        </div>
      ))}
    </div>
  );
}

function ExportCard() {
  const [requests, setRequests] = useState<DataRequest[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const exports = (requests ?? []).filter((r) => r.type === "export");
  const working = exports.some((r) => r.status === "pending" || r.status === "processing");

  const load = useCallback(() => {
    saas.dataRequests().then(setRequests).catch((err: Error) => setError(err.message));
  }, []);
  useEffect(load, [load]);
  useEffect(() => {
    if (!working) return;
    const id = setInterval(load, 3000);
    return () => clearInterval(id);
  }, [working, load]);

  async function start() {
    setError(null);
    try {
      await saas.requestExport();
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start the export.");
    }
  }

  return (
    <Card className="flex flex-col gap-3">
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-start">
        <div className="flex flex-col gap-1">
          <h2 className="t-title text-ink">Download your data</h2>
          <p className="text-[13px] text-muted">A ZIP with your profile, projects, versions, evaluations, documents, support requests and usage. Kept for 7 days.</p>
        </div>
        <Button size="sm" variant="secondary" onClick={start} disabled={working}>{working ? "Preparing…" : "Prepare download"}</Button>
      </div>
      {error && <p role="alert" className="text-[13px] text-danger">{error}</p>}
      {exports.length > 0 && (
        <ul className="divide-y divide-line">
          {exports.slice(0, 3).map((r) => (
            <li key={r.id} className="flex items-center gap-3 py-2 text-[13px]">
              <Badge tone={r.status === "completed" ? "success" : r.status === "failed" ? "danger" : "neutral"}>{r.status}</Badge>
              <span className="text-muted">{formatRelative(r.created_at)}</span>
              {r.status === "completed" && (
                <Button size="sm" variant="ghost" className="ml-auto" onClick={() => saas.downloadExport(r.id).catch((e: Error) => setError(e.message))}>
                  <Download className="size-4" /> Download
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function DeleteCard() {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [password, setPassword] = useState("");
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await saas.deleteAccount(password);
      clearToken();
      router.replace("/login");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete the account.");
      setBusy(false);
    }
  }

  return (
    <Card className="flex flex-col gap-3 border-danger/30">
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-start">
        <div className="flex flex-col gap-1">
          <h2 className="t-title text-ink">Delete your account</h2>
          <p className="text-[13px] text-muted">You are signed out at once. Everything is removed for good after 30 days; until then support can restore the account.</p>
        </div>
        {!open && <Button size="sm" variant="danger" onClick={() => setOpen(true)}>Delete account</Button>}
      </div>
      {open && (
        <form onSubmit={submit} className="flex flex-col gap-3">
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Your password" htmlFor="del-pw">
              <Input id="del-pw" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
            </Field>
            <Field label="Type DELETE to confirm" htmlFor="del-confirm">
              <Input id="del-confirm" required value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" />
            </Field>
          </div>
          {error && <p role="alert" className="text-[13px] text-danger">{error}</p>}
          <div className="flex justify-end gap-2">
            <Button type="button" size="sm" variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
            <Button type="submit" size="sm" variant="danger" disabled={busy || typed !== "DELETE" || !password}>{busy ? "Deleting…" : "Delete my account"}</Button>
          </div>
        </form>
      )}
    </Card>
  );
}
