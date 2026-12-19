"use client";

import { CheckCircle2, CircleSlash, XCircle } from "lucide-react";

import { RequirePermission } from "@/components/shell/guards";
import { PageHeader } from "@/components/ui/page-header";
import { Stat } from "@/components/ui/stat";
import { ErrorState, TableSkeleton } from "@/components/ui/states";
import { fmtNumber, fmtRelative } from "@/lib/format";
import { useApi } from "@/lib/use-api";

type Service = { status: "ok" | "down" | "not_used"; ms?: number; error?: string; note?: string; [k: string]: unknown };
type Health = { checked_at: string; services: Record<string, Service>; jobs_inline: boolean };
type Queues = { runs: Record<string, number>; stuck_runs: number };

const NAMES: Record<string, string> = {
  admin_api: "Admin API",
  product_api: "Product API",
  postgres: "PostgreSQL",
  redis: "Redis and job queue",
  llm_provider: "Language model provider",
};

const DETAIL_KEYS = ["version", "size", "migration", "environment", "url", "keys_configured", "provider_status", "queues", "note", "error"];

export default function SystemPage() {
  const health = useApi<Health>("/system/health", 30_000);
  const queues = useApi<Queues>("/system/queues", 10_000);

  return (
    <RequirePermission perm="system.read">
      <div className="flex flex-col gap-5">
        <PageHeader eyebrow="Platform" title="System" description="Checked every 30 seconds. API keys are never shown." meta={health.data ? `Checked ${fmtRelative(health.data.checked_at)}` : undefined} />
        <div className="grid gap-4 sm:grid-cols-4">
          <Stat label="Queued runs" value={queues.data ? fmtNumber(queues.data.runs.queued ?? 0) : "—"} />
          <Stat label="Running" value={queues.data ? fmtNumber(queues.data.runs.running ?? 0) : "—"} />
          <Stat label="Retrying" value={queues.data ? fmtNumber(queues.data.runs.retrying ?? 0) : "—"} />
          <Stat label="Stuck over 2 h" value={queues.data ? fmtNumber(queues.data.stuck_runs) : "—"} tone={queues.data?.stuck_runs ? "warning" : undefined} href="/runs" />
        </div>
        {health.error ? <div className="if-card"><ErrorState message={health.error} onRetry={health.reload} /></div> : !health.data ? (
          <div className="if-card"><TableSkeleton rows={5} cols={3} /></div>
        ) : (
          <div className="if-card divide-y divide-line">
            {Object.entries(health.data.services).map(([key, s]) => (
              <div key={key} className="flex flex-col gap-1 p-4 sm:flex-row sm:items-start sm:gap-4">
                <div className="flex w-56 shrink-0 items-center gap-2">
                  {s.status === "ok" ? <CheckCircle2 className="size-4 text-success" /> : s.status === "down" ? <XCircle className="size-4 text-danger" /> : <CircleSlash className="size-4 text-muted" />}
                  <span className="text-[13.5px] font-medium text-ink">{NAMES[key] ?? key}</span>
                </div>
                <span className={s.status === "ok" ? "text-[12.5px] font-medium text-success" : s.status === "down" ? "text-[12.5px] font-medium text-danger" : "text-[12.5px] text-muted"}>
                  {s.status === "ok" ? "Working" : s.status === "down" ? "Not reachable" : "Not used"}{s.ms != null ? ` · ${s.ms} ms` : ""}
                </span>
                <dl className="flex flex-wrap gap-x-4 gap-y-1 text-[12.5px] text-muted sm:ml-auto sm:justify-end">
                  {DETAIL_KEYS.filter((k) => s[k] != null).map((k) => (
                    <div key={k} className="flex gap-1">
                      <dt>{k.replace(/_/g, " ")}:</dt>
                      <dd className={k === "error" ? "text-danger" : "text-ink"}>{typeof s[k] === "object" ? JSON.stringify(s[k]) : String(s[k])}</dd>
                    </div>
                  ))}
                </dl>
              </div>
            ))}
          </div>
        )}
      </div>
    </RequirePermission>
  );
}
