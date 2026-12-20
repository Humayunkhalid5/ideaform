// Client for the QA & Status agent (/qa-agent on the product API). Only loaded when
// NEXT_PUBLIC_ENABLE_QA_AGENT=true; the API answers 404 unless ENABLE_QA_AGENT=true.

import { API_URL, ApiError, getToken } from "./api";

export type RunStep = {
  id: string;
  agent_name: string;
  status: string;
  duration_seconds: number | null;
  error_message: string | null;
  started_at: string | null;
  finished_at: string | null;
  tokens: number;
};

export type ActiveRun = RunStep & { project_title: string | null; steps: RunStep[] };

export type QAStatus = {
  api: { ok: boolean; environment: string; version: string; latency_ms: number };
  database: {
    ok: boolean;
    latency_ms?: number;
    detail?: string;
    vector_store?: string;
    pgvector_version?: string | null;
    embeddings?: number;
  };
  worker: { mode: "inline" | "celery"; ok: boolean; detail?: string; workers?: number };
  llm: {
    provider: string;
    fast_model: string;
    smart_model: string;
    keys_configured: number;
    ok: boolean;
    probe?: string;
    rate_limited_last_hour: number;
    rate_limited_last_24h: number;
    daily_cap_hits_last_24h: number;
    calls_ok: number;
    calls_failed: number;
    blocked_key_models: number;
    tokens: { used_today: number; daily_limit: number; percent: number | null; platform_today: number };
  };
  runs: {
    last_24h: Record<"queued" | "running" | "retrying" | "succeeded" | "failed", number>;
    active: ActiveRun[];
    recent_failures: RunStep[];
    slowest_steps: RunStep[];
  };
  checked_at: string;
};

export type Screenshot = { name: string; viewport: string; url: string; data_base64: string; mime: string };

export type StepResult = {
  name: string;
  viewport: string;
  status: "passed" | "warning" | "failed" | "skipped";
  url: string | null;
  duration_ms: number;
  detail: string | null;
  console_errors: { type: string; text: string; url?: string | null }[];
  network_failures: { url: string; method: string; status: number | null; error?: string | null }[];
  layout_issues: { kind: string; detail: string; selector?: string | null }[];
  screenshots: Screenshot[];
  dom_snippet: string | null;
  pipeline_error: string | null;
};

export type VisualReport = {
  id: string;
  status: "running" | "passed" | "warning" | "failed" | "error";
  base_url: string;
  include_pipeline: boolean;
  started_at: string;
  finished_at: string | null;
  steps: StepResult[];
  summary: { passed: number; warning: number; failed: number; skipped: number };
  cleanup: Record<string, number>;
  error: string | null;
  setup_hint: string | null;
};

export type FailureReport = {
  step_name: string;
  url?: string | null;
  console_errors?: string[];
  network_failures?: string[];
  layout_issues?: string[];
  dom_snippet?: string | null;
  pipeline_error?: string | null;
  duration_seconds?: number | null;
  notes?: string | null;
};

export type FixSuggestion = {
  root_cause: string;
  severity: "low" | "medium" | "high" | "critical";
  ux_or_code_improvements: { priority: number; title: string; detail: string; file?: string | null }[];
  suggested_patch: string;
  related_file: string | null;
  model: string;
  tokens: number;
  applied: false;
};

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getToken();
  if (!token) throw new ApiError("Not signed in", 401);
  let response: Response;
  try {
    response = await fetch(`${API_URL}/qa-agent${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      cache: "no-store",
    });
  } catch {
    throw new ApiError("Cannot reach the IdeaForm API.", 0);
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = body && typeof body.detail === "string" ? body.detail : `HTTP ${response.status}`;
    throw new ApiError(detail, response.status);
  }
  return body as T;
}

export const qaApi = {
  status: (probe = false) => call<QAStatus>(`/status${probe ? "?probe_llm=true" : ""}`),
  startVisualTest: (include_pipeline: boolean) =>
    call<{ id: string; status: string }>("/visual-test", {
      method: "POST",
      body: JSON.stringify({ include_pipeline, mobile: true }),
    }),
  visualTest: (id: string) => call<VisualReport>(`/visual-test/${id}`),
  analyzeFix: (report: FailureReport) =>
    call<FixSuggestion>("/analyze-fix", { method: "POST", body: JSON.stringify(report) }),
};

export function failureFromStep(step: StepResult): FailureReport {
  return {
    step_name: `${step.name} (${step.viewport})`,
    url: step.url,
    console_errors: step.console_errors.map((c) => `${c.type}: ${c.text}`).slice(0, 30),
    network_failures: step.network_failures
      .map((n) => `${n.method} ${n.url} -> ${n.status ?? n.error ?? "failed"}`)
      .slice(0, 30),
    layout_issues: step.layout_issues.map((l) => `${l.kind}: ${l.selector ?? ""} ${l.detail}`).slice(0, 30),
    dom_snippet: step.dom_snippet?.slice(0, 6000) ?? null,
    pipeline_error: step.pipeline_error,
    duration_seconds: Math.round(step.duration_ms / 100) / 10,
    notes: step.detail,
  };
}

export function failureFromRun(step: RunStep, kind: "failed" | "slow"): FailureReport {
  return {
    step_name: `Pipeline step ${step.agent_name}`,
    pipeline_error: step.error_message,
    duration_seconds: step.duration_seconds,
    notes:
      kind === "slow"
        ? `This step succeeded but took ${step.duration_seconds ?? "?"} s and ${step.tokens} tokens. Suggest how to make it faster or cheaper.`
        : `Run status: ${step.status}.`,
  };
}
