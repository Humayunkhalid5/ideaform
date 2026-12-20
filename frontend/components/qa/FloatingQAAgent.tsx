"use client";

// QA & Status agent: a floating panel for admins with live system status, a headless
// visual end-to-end check and AI fix proposals. Mounted only when
// NEXT_PUBLIC_ENABLE_QA_AGENT=true (see QAAgentMount). It stays hidden for anyone the API
// does not allow (404 while ENABLE_QA_AGENT is off, 403 for non-admins), and it polls only
// while the panel is open on the status tab or a visual test is running.

import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  CircleDashed,
  Copy,
  Loader2,
  Play,
  RefreshCw,
  Sparkles,
  Stethoscope,
  X,
  XCircle,
} from "lucide-react";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ApiError, getToken } from "@/lib/api";
import {
  failureFromRun,
  failureFromStep,
  qaApi,
  type FailureReport,
  type FixSuggestion,
  type QAStatus,
  type RunStep,
  type Screenshot,
  type StepResult,
  type VisualReport,
} from "@/lib/qa-agent";
import { cn } from "@/lib/utils";

type Tab = "status" | "visual" | "fix";
type Access = "unknown" | "allowed" | "denied";
type Tone = "success" | "warning" | "danger" | "neutral" | "accent";

const STATUS_POLL_MS = 10_000;
const TEST_POLL_MS = 3_000;

export function FloatingQAAgent() {
  const pathname = usePathname();
  const [access, setAccess] = useState<Access>("unknown");
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<Tab>("status");
  const [status, setStatus] = useState<QAStatus | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [report, setReport] = useState<VisualReport | null>(null);
  const [fixTarget, setFixTarget] = useState<FailureReport | null>(null);

  const loadStatus = useCallback(async (probe = false) => {
    try {
      const next = await qaApi.status(probe);
      setStatus(next);
      setStatusError(null);
      setAccess("allowed");
    } catch (err) {
      if (err instanceof ApiError && [401, 403, 404].includes(err.status)) {
        setAccess("denied");
        setOpen(false);
      } else {
        setStatusError(err instanceof Error ? err.message : "Status unavailable");
      }
    }
  }, []);

  // one access check per sign-in (the path changes after signing in or out); no polling
  useEffect(() => {
    if (!getToken()) {
      setAccess("unknown");
      return;
    }
    if (access === "unknown") void loadStatus();
  }, [pathname, access, loadStatus]);

  // live status: only while the panel is open on that tab and the page is visible
  useEffect(() => {
    if (!open || tab !== "status" || access !== "allowed") return;
    void loadStatus();
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void loadStatus();
    }, STATUS_POLL_MS);
    return () => window.clearInterval(timer);
  }, [open, tab, access, loadStatus]);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  if (access !== "allowed") return null;

  const diagnose = (target: FailureReport) => {
    setFixTarget(target);
    setTab("fix");
  };

  const overall = summarize(status);

  return (
    <div data-qa-agent className="print:hidden">
      {!open && (
        <button
          type="button"
          onClick={() => setOpen(true)}
          aria-label="Open QA and status panel"
          className="fixed right-4 bottom-20 z-50 inline-flex h-10 items-center gap-2 rounded-full border border-line bg-surface px-4 text-[13px] font-medium text-ink shadow-e2 transition-[background-color,transform] duration-150 ease-out hover:bg-surface-soft active:scale-[0.98] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/45 lg:bottom-5"
        >
          <span className={cn("size-2 rounded-full", dotClass(overall))} aria-hidden />
          <Activity className="size-4" aria-hidden />
          QA &amp; Status
        </button>
      )}

      {open && (
        <section
          role="dialog"
          aria-label="QA and status"
          className="animate-rise fixed rounded-card border border-line bg-surface inset-x-2 bottom-20 z-50 flex max-h-[min(78vh,720px)] flex-col overflow-hidden shadow-e3 sm:inset-x-auto sm:right-4 sm:w-[440px] lg:bottom-5"
        >
          <header className="flex items-center gap-2 border-b border-line px-4 py-3">
            <Activity className="size-4 text-primary" aria-hidden />
            <h2 className="text-[14px] font-semibold text-ink">QA &amp; Status</h2>
            <span className="t-meta ml-1 text-muted">Admins only</span>
            <button
              type="button"
              onClick={() => setOpen(false)}
              aria-label="Close panel"
              className="ml-auto rounded-lg p-1.5 text-muted transition-colors hover:bg-surface-soft hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/45"
            >
              <X className="size-4" />
            </button>
          </header>

          <nav role="tablist" aria-label="QA sections" className="flex gap-1 border-b border-line px-2">
            {(
              [
                ["status", "Live status"],
                ["visual", "Visual tests"],
                ["fix", "AI fix"],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                role="tab"
                type="button"
                aria-selected={tab === key}
                onClick={() => setTab(key)}
                className={cn(
                  "relative px-3 py-2.5 text-[13px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/45",
                  tab === key ? "text-ink" : "text-muted hover:text-ink",
                )}
              >
                {label}
                {key === "visual" && report?.status === "running" && (
                  <Loader2 className="ml-1.5 inline size-3 animate-spin" aria-label="running" />
                )}
                {tab === key && <span className="absolute inset-x-2 -bottom-px h-0.5 rounded-full bg-primary" />}
              </button>
            ))}
          </nav>

          <div className="min-h-0 flex-1 overflow-y-auto p-4">
            {tab === "status" && (
              <StatusTab status={status} error={statusError} onRefresh={loadStatus} onDiagnose={diagnose} />
            )}
            {tab === "visual" && <VisualTab report={report} setReport={setReport} onDiagnose={diagnose} />}
            {tab === "fix" && <FixTab target={fixTarget} />}
          </div>
        </section>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------- status

function summarize(status: QAStatus | null): Tone {
  if (!status) return "neutral";
  if (!status.database.ok || !status.worker.ok) return "danger";
  if (!status.llm.ok || status.llm.rate_limited_last_hour > 0 || status.runs.last_24h.failed > 0) return "warning";
  return "success";
}

function dotClass(tone: Tone): string {
  return {
    success: "bg-success",
    warning: "bg-warning",
    danger: "bg-danger",
    accent: "bg-accent",
    neutral: "bg-muted",
  }[tone];
}

function StatusRow({ label, value, tone, hint }: { label: string; value: string; tone: Tone; hint?: string }) {
  return (
    <div className="flex items-start justify-between gap-3 py-2">
      <div className="min-w-0">
        <p className="text-[13px] font-medium text-ink">{label}</p>
        {hint && <p className="t-meta break-words text-muted">{hint}</p>}
      </div>
      <Badge tone={tone} className="shrink-0">
        <span className={cn("size-1.5 rounded-full", dotClass(tone))} aria-hidden />
        {value}
      </Badge>
    </div>
  );
}

function StatusTab({
  status,
  error,
  onRefresh,
  onDiagnose,
}: {
  status: QAStatus | null;
  error: string | null;
  onRefresh: (probe?: boolean) => Promise<void>;
  onDiagnose: (target: FailureReport) => void;
}) {
  const [probing, setProbing] = useState(false);
  if (!status) {
    return error ? (
      <p className="t-body text-danger">{error}</p>
    ) : (
      <div className="flex flex-col gap-2" aria-busy>
        {[0, 1, 2, 3, 4].map((i) => (
          <div key={i} className="h-9 animate-shimmer rounded-lg bg-surface-soft" />
        ))}
      </div>
    );
  }
  const { database: db, worker, llm, runs } = status;
  const tokens = llm.tokens;
  const percent = Math.min(100, tokens.percent ?? 0);
  return (
    <div className="flex flex-col gap-4">
      {error && <p className="t-meta text-danger">Last refresh failed: {error}</p>}
      <div className="divide-y divide-line">
        <StatusRow label="API" value={`${status.api.latency_ms} ms`} tone="success" hint={status.api.environment} />
        <StatusRow
          label="Database"
          value={db.ok ? `${db.latency_ms ?? "?"} ms` : "Down"}
          tone={db.ok ? "success" : "danger"}
          hint={db.ok ? undefined : db.detail}
        />
        <StatusRow
          label="Vector store"
          value={db.vector_store ?? "unknown"}
          tone={db.vector_store === "pgvector" ? "success" : db.vector_store === "REAL[] fallback" ? "warning" : "danger"}
          hint={`${(db.embeddings ?? 0).toLocaleString()} embeddings${db.pgvector_version ? `, pgvector ${db.pgvector_version}` : ""}`}
        />
        <StatusRow
          label="Jobs"
          value={worker.mode === "inline" ? "Inline" : worker.ok ? `${worker.workers} worker(s)` : "No worker"}
          tone={worker.ok ? "success" : "danger"}
          hint={worker.detail}
        />
        <StatusRow
          label="Groq"
          value={llm.ok ? `${llm.keys_configured} key${llm.keys_configured === 1 ? "" : "s"}` : "Not ready"}
          tone={!llm.ok ? "danger" : llm.rate_limited_last_hour ? "warning" : "success"}
          hint={`fast ${llm.fast_model} · smart ${llm.smart_model} · ${llm.rate_limited_last_hour} rate limits in the last hour${llm.blocked_key_models ? ` · ${llm.blocked_key_models} key/model paused` : ""}${llm.probe ? ` · probe: ${llm.probe}` : ""}`}
        />
      </div>

      <div>
        <div className="flex items-baseline justify-between">
          <p className="text-[13px] font-medium text-ink">Your token budget today</p>
          <p className="t-mono text-muted">
            {tokens.used_today.toLocaleString()} / {tokens.daily_limit.toLocaleString()}
          </p>
        </div>
        <div
          className="mt-2 h-1.5 overflow-hidden rounded-full bg-surface-soft"
          role="meter"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent}
          aria-label="Token budget used"
        >
          <div
            className={cn("h-full origin-left rounded-full", percent > 85 ? "bg-danger" : percent > 60 ? "bg-warning" : "bg-primary")}
            style={{ transform: `scaleX(${percent / 100})` }}
          />
        </div>
        <p className="t-meta mt-1 text-muted">All users today: {tokens.platform_today.toLocaleString()} tokens</p>
      </div>

      <div>
        <p className="t-label text-muted">Runs, last 24 hours</p>
        <div className="mt-2 flex flex-wrap gap-1.5">
          <Badge tone="accent">{runs.last_24h.running + runs.last_24h.queued + runs.last_24h.retrying} active</Badge>
          <Badge tone="success">{runs.last_24h.succeeded} completed</Badge>
          <Badge tone={runs.last_24h.failed ? "danger" : "neutral"}>{runs.last_24h.failed} failed</Badge>
        </div>
      </div>

      {runs.active.map((run) => (
        <div key={run.id} className="if-panel p-3">
          <p className="truncate text-[13px] font-medium text-ink">{run.project_title ?? "Project"}</p>
          <p className="t-meta text-muted">
            {run.agent_name} · {run.status} · {run.duration_seconds ?? 0}s
          </p>
          <ol className="mt-2 flex flex-col gap-1">
            {run.steps.map((step) => (
              <li key={step.id} className="flex items-center gap-2 text-[12.5px] text-ink">
                <StepIcon status={step.status} />
                <span className="truncate">{step.agent_name}</span>
                <span className="t-mono-xs ml-auto shrink-0 text-muted">{step.duration_seconds ?? "–"}s</span>
              </li>
            ))}
            {run.steps.length === 0 && <li className="t-meta text-muted">Waiting for the first step</li>}
          </ol>
        </div>
      ))}

      <RunList
        title="Recent failures"
        empty="No failed runs or steps in the last 24 hours."
        steps={runs.recent_failures}
        kind="failed"
        onDiagnose={onDiagnose}
      />
      <RunList title="Slowest steps" empty="No finished steps yet." steps={runs.slowest_steps} kind="slow" onDiagnose={onDiagnose} />

      <div className="flex gap-2">
        <Button variant="secondary" size="sm" onClick={() => void onRefresh()}>
          <RefreshCw className="size-3.5" /> Refresh
        </Button>
        <Button
          variant="ghost"
          size="sm"
          disabled={probing}
          onClick={async () => {
            setProbing(true);
            await onRefresh(true);
            setProbing(false);
          }}
        >
          {probing ? <Loader2 className="size-3.5 animate-spin" /> : <Activity className="size-3.5" />} Ping Groq
        </Button>
        <p className="t-meta ml-auto self-center text-muted">
          {new Date(status.checked_at).toLocaleTimeString()}
        </p>
      </div>
    </div>
  );
}

function RunList({
  title,
  empty,
  steps,
  kind,
  onDiagnose,
}: {
  title: string;
  empty: string;
  steps: RunStep[];
  kind: "failed" | "slow";
  onDiagnose: (target: FailureReport) => void;
}) {
  return (
    <div>
      <p className="t-label text-muted">{title}</p>
      {steps.length === 0 ? (
        <p className="t-meta mt-1.5 text-muted">{empty}</p>
      ) : (
        <ul className="mt-1.5 flex flex-col divide-y divide-line">
          {steps.map((step) => (
            <li key={step.id} className="flex items-start gap-2 py-2">
              <StepIcon status={step.status} />
              <div className="min-w-0 flex-1">
                <p className="text-[12.5px] font-medium text-ink">
                  {step.agent_name} <span className="t-mono-xs font-normal text-muted">{step.duration_seconds ?? "–"}s</span>
                </p>
                {step.error_message && <p className="t-meta line-clamp-2 break-words text-muted">{step.error_message}</p>}
              </div>
              <Button variant="ghost" size="sm" className="h-7 shrink-0 px-2" onClick={() => onDiagnose(failureFromRun(step, kind))}>
                <Stethoscope className="size-3.5" /> Diagnose
              </Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function StepIcon({ status }: { status: string }) {
  if (status === "succeeded" || status === "passed") return <CheckCircle2 className="size-4 shrink-0 text-success" aria-label="passed" />;
  if (status === "failed") return <XCircle className="size-4 shrink-0 text-danger" aria-label="failed" />;
  if (status === "warning") return <AlertTriangle className="size-4 shrink-0 text-warning" aria-label="warning" />;
  if (status === "running" || status === "retrying") return <Loader2 className="size-4 shrink-0 animate-spin text-accent" aria-label="running" />;
  return <CircleDashed className="size-4 shrink-0 text-muted" aria-label={status} />;
}

// ---------------------------------------------------------------------------- visual tests

function VisualTab({
  report,
  setReport,
  onDiagnose,
}: {
  report: VisualReport | null;
  setReport: (report: VisualReport | null) => void;
  onDiagnose: (target: FailureReport) => void;
}) {
  const [pipeline, setPipeline] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<Screenshot | null>(null);
  const running = report?.status === "running";
  const reportId = report?.id;

  useEffect(() => {
    if (!running || !reportId) return;
    const timer = window.setInterval(async () => {
      try {
        setReport(await qaApi.visualTest(reportId));
      } catch (err) {
        setError(err instanceof Error ? err.message : "Could not read the report");
      }
    }, TEST_POLL_MS);
    return () => window.clearInterval(timer);
  }, [running, reportId, setReport]);

  const start = async () => {
    setError(null);
    try {
      const started = await qaApi.startVisualTest(pipeline);
      setReport({
        id: started.id,
        status: "running",
        base_url: "",
        include_pipeline: pipeline,
        started_at: new Date().toISOString(),
        finished_at: null,
        steps: [],
        summary: { passed: 0, warning: 0, failed: 0, skipped: 0 },
        cleanup: {},
        error: null,
        setup_hint: null,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start the visual test");
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-3">
        <label className="flex items-start gap-2 text-[13px] text-ink">
          <input
            type="checkbox"
            className="mt-0.5 size-4 accent-[var(--if-primary)]"
            checked={pipeline}
            disabled={running}
            onChange={(event) => setPipeline(event.target.checked)}
          />
          <span>
            Also run Understanding and Research
            <span className="t-meta block text-muted">Real model calls and crawling, about 3 to 8 minutes.</span>
          </span>
        </label>
        <Button onClick={start} disabled={running} className="self-start">
          {running ? <Loader2 className="size-4 animate-spin" /> : <Play className="size-4" />}
          {running ? "Running visual check" : "Run visual E2E check"}
        </Button>
        <p className="t-meta text-muted">
          Signs in as a temporary [QA_TEST] user at 1440×900 and 390×844, then deletes that user and everything it made.
        </p>
      </div>

      {error && <p className="t-meta text-danger">{error}</p>}

      {report && report.status !== "running" && (
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge tone={report.status === "passed" ? "success" : report.status === "warning" ? "warning" : "danger"}>
            {report.status}
          </Badge>
          <Badge tone="success">{report.summary.passed} passed</Badge>
          {report.summary.warning > 0 && <Badge tone="warning">{report.summary.warning} warnings</Badge>}
          {report.summary.failed > 0 && <Badge tone="danger">{report.summary.failed} failed</Badge>}
          {report.cleanup.users !== undefined && (
            <span className="t-meta text-muted">
              Cleaned up {report.cleanup.users} test user(s), {report.cleanup.projects ?? 0} project(s)
            </span>
          )}
        </div>
      )}
      {report?.error && (
        <div className="rounded-lg border border-danger/30 bg-danger-soft p-3">
          <p className="text-[13px] font-medium text-danger">The visual test could not run</p>
          <p className="t-meta mt-1 break-words text-ink">{report.error}</p>
          {report.setup_hint && <p className="t-mono-xs mt-2 break-words text-ink">{report.setup_hint}</p>}
        </div>
      )}
      {running && report.steps.length === 0 && (
        <p className="t-meta text-muted">Starting the browser. Steps appear when the run finishes.</p>
      )}

      <ul className="flex flex-col gap-2">
        {report?.steps.map((step, index) => (
          <StepCard key={`${step.name}-${index}`} step={step} onPreview={setPreview} onDiagnose={onDiagnose} />
        ))}
      </ul>

      {/* portal: the panel's entrance transform would otherwise trap this fixed overlay inside it */}
      {preview && createPortal(
        <div
          data-qa-agent
          role="dialog"
          aria-label={`Screenshot: ${preview.name}`}
          className="fixed inset-0 z-[60] flex items-center justify-center bg-ink/60 p-4"
          onClick={() => setPreview(null)}
        >
          <figure className="max-h-full max-w-5xl rounded-card border border-line bg-surface overflow-auto p-2" onClick={(event) => event.stopPropagation()}>
            {/* eslint-disable-next-line @next/next/no-img-element -- a data URL from the test run */}
            <img src={`data:${preview.mime};base64,${preview.data_base64}`} alt={`${preview.name} (${preview.viewport})`} className="rounded-lg" />
            <figcaption className="t-meta flex items-center gap-2 px-1 pt-2 text-muted">
              <span className="truncate">
                {preview.name} · {preview.viewport} · {preview.url}
              </span>
              <Button variant="ghost" size="sm" className="ml-auto h-7" onClick={() => setPreview(null)}>
                Close
              </Button>
            </figcaption>
          </figure>
        </div>,
        document.body,
      )}
    </div>
  );
}

function StepCard({
  step,
  onPreview,
  onDiagnose,
}: {
  step: StepResult;
  onPreview: (shot: Screenshot) => void;
  onDiagnose: (target: FailureReport) => void;
}) {
  const [expanded, setExpanded] = useState(step.status === "failed");
  const problems = step.console_errors.length + step.network_failures.length + step.layout_issues.length;
  return (
    <li className="rounded-lg border border-line">
      <button
        type="button"
        onClick={() => setExpanded(!expanded)}
        aria-expanded={expanded}
        className="flex w-full items-center gap-2 px-3 py-2.5 text-left transition-colors hover:bg-surface-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/45"
      >
        <StepIcon status={step.status} />
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[13px] font-medium text-ink">{step.name}</span>
          <span className="t-meta text-muted">
            {step.viewport} · {(step.duration_ms / 1000).toFixed(1)}s{problems ? ` · ${problems} issue${problems === 1 ? "" : "s"}` : ""}
          </span>
        </span>
        {expanded ? <ChevronDown className="size-4 text-muted" /> : <ChevronRight className="size-4 text-muted" />}
      </button>
      {expanded && (
        <div className="flex flex-col gap-3 border-t border-line p-3">
          {step.detail && <p className="t-meta break-words text-ink">{step.detail}</p>}
          {step.screenshots.length > 0 && (
            <div className="flex gap-2">
              {step.screenshots.map((shot, i) => (
                <button
                  key={i}
                  type="button"
                  onClick={() => onPreview(shot)}
                  aria-label={`Open screenshot of ${shot.name}`}
                  className="overflow-hidden rounded-md border border-line transition-transform duration-150 hover:scale-[1.02] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/45"
                >
                  {/* eslint-disable-next-line @next/next/no-img-element -- a data URL from the test run */}
                  <img
                    src={`data:${shot.mime};base64,${shot.data_base64}`}
                    alt=""
                    className={cn("object-cover object-top", shot.viewport === "mobile" ? "h-28 w-14" : "h-20 w-32")}
                  />
                </button>
              ))}
            </div>
          )}
          <IssueList title="Console errors" items={step.console_errors.map((c) => `${c.type}: ${c.text}`)} tone="danger" />
          <IssueList
            title="Failed requests"
            items={step.network_failures.map((n) => `${n.status ?? n.error ?? "failed"} ${n.method} ${n.url}`)}
            tone="warning"
          />
          <IssueList
            title="Layout"
            items={step.layout_issues.map((l) => `${l.selector ? `${l.selector}: ` : ""}${l.detail}`)}
            tone="warning"
          />
          {step.pipeline_error && <IssueList title="Pipeline error" items={[step.pipeline_error]} tone="danger" />}
          {step.status !== "passed" && step.status !== "skipped" && (
            <Button variant="secondary" size="sm" className="self-start" onClick={() => onDiagnose(failureFromStep(step))}>
              <Stethoscope className="size-3.5" /> Diagnose &amp; suggest fix
            </Button>
          )}
        </div>
      )}
    </li>
  );
}

function IssueList({ title, items, tone }: { title: string; items: string[]; tone: "danger" | "warning" }) {
  if (items.length === 0) return null;
  return (
    <div>
      <p className={cn("t-label", tone === "danger" ? "text-danger" : "text-warning")}>
        {title} ({items.length})
      </p>
      <ul className="mt-1 flex flex-col gap-1">
        {items.slice(0, 8).map((item, i) => (
          <li key={i} className="t-mono-xs break-all text-ink">
            {item}
          </li>
        ))}
      </ul>
    </div>
  );
}

// ---------------------------------------------------------------------------- AI fix

const SEVERITY_TONE: Record<FixSuggestion["severity"], "neutral" | "warning" | "danger" | "info"> = {
  low: "neutral",
  medium: "info",
  high: "warning",
  critical: "danger",
};

function FixTab({ target }: { target: FailureReport | null }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fix, setFix] = useState<FixSuggestion | null>(null);
  const [copied, setCopied] = useState(false);
  const last = useRef<FailureReport | null>(null);

  useEffect(() => {
    if (target !== last.current) {
      last.current = target;
      setFix(null);
      setError(null);
    }
  }, [target]);

  if (!target) {
    return (
      <div className="flex flex-col items-start gap-2 py-6">
        <Sparkles className="size-5 text-muted" aria-hidden />
        <p className="text-[13px] font-medium text-ink">Nothing selected</p>
        <p className="t-meta text-muted">
          Pick Diagnose on a failed visual test step, a failed run or a slow step to get a root cause and a patch proposal.
        </p>
      </div>
    );
  }

  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      setFix(await qaApi.analyzeFix(target));
    } catch (err) {
      setError(err instanceof Error ? err.message : "The diagnosis failed");
    } finally {
      setBusy(false);
    }
  };

  const copy = async () => {
    if (!fix) return;
    await navigator.clipboard.writeText(fix.suggested_patch);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1500);
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="if-panel p-3">
        <p className="text-[13px] font-medium text-ink">{target.step_name}</p>
        {target.url && <p className="t-mono-xs mt-0.5 break-all text-muted">{target.url}</p>}
        <p className="t-meta mt-1 text-muted">
          {[
            target.console_errors?.length ? `${target.console_errors.length} console errors` : null,
            target.network_failures?.length ? `${target.network_failures.length} failed requests` : null,
            target.layout_issues?.length ? `${target.layout_issues.length} layout issues` : null,
            target.pipeline_error ? "pipeline error" : null,
            target.duration_seconds ? `${target.duration_seconds}s` : null,
          ]
            .filter(Boolean)
            .join(" · ") || "No extra evidence"}
        </p>
      </div>

      <Button onClick={run} disabled={busy} className="self-start">
        {busy ? <Loader2 className="size-4 animate-spin" /> : <Stethoscope className="size-4" />}
        {busy ? "Diagnosing" : fix ? "Diagnose again" : "Diagnose & suggest fix"}
      </Button>
      {error && <p className="t-meta break-words text-danger">{error}</p>}

      {fix && (
        <div className="flex flex-col gap-4">
          <div>
            <div className="flex items-center gap-2">
              <p className="t-label text-muted">Root cause</p>
              <Badge tone={SEVERITY_TONE[fix.severity]}>{fix.severity}</Badge>
            </div>
            <p className="t-body mt-1 text-ink">{fix.root_cause}</p>
          </div>
          <div>
            <p className="t-label text-muted">Improvements</p>
            <ol className="mt-1.5 flex flex-col gap-2">
              {fix.ux_or_code_improvements.map((item, i) => (
                <li key={i} className="flex gap-2">
                  <span className="t-mono-xs mt-0.5 text-muted">{item.priority}</span>
                  <div className="min-w-0">
                    <p className="text-[13px] font-medium text-ink">{item.title}</p>
                    <p className="t-meta break-words text-muted">{item.detail}</p>
                    {item.file && <p className="t-mono-xs break-all text-muted">{item.file}</p>}
                  </div>
                </li>
              ))}
            </ol>
          </div>
          <div>
            <div className="flex items-center">
              <p className="t-label text-muted">Suggested patch</p>
              <Button variant="ghost" size="sm" className="ml-auto h-7 px-2" onClick={copy}>
                {copied ? <CheckCircle2 className="size-3.5" /> : <Copy className="size-3.5" />}
                {copied ? "Copied" : "Copy"}
              </Button>
            </div>
            <pre className="t-mono-xs mt-1 max-h-72 overflow-auto rounded-lg border border-line bg-surface-soft p-3 text-ink">
              {fix.suggested_patch}
            </pre>
            <p className="t-meta mt-1.5 text-muted">
              A proposal only: nothing was changed. Review it, then apply it yourself
              {fix.related_file ? ` (looked at ${fix.related_file})` : ""}. {fix.model}, {fix.tokens.toLocaleString()} tokens.
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
