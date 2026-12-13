"use client";

import { AlertTriangle, ArrowRight, Check, Clock, Download, Loader2, Minus } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { RadialGauge } from "@/components/scores/RadialGauge";
import { ErrorNotice } from "@/components/states/ErrorNotice";
import { buttonStyles } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { api } from "@/lib/api";
import type { AnalysisOutput, AnalysisStep, StepName, TrackedRun } from "@/lib/types";
import { cn } from "@/lib/utils";

const PIPELINE: { step: StepName; label: string; detail: string; href: string }[] = [
  { step: "understanding", label: "Understanding", detail: "Category, structure and requirements", href: "understand" },
  { step: "first_sources", label: "First sources", detail: "Pages found from your own words while the idea is read", href: "research" },
  { step: "research", label: "Research", detail: "Sources found, fetched and indexed", href: "research" },
  { step: "preliminary_evaluation", label: "Preliminary scores", detail: "Quick scores and reports, replaced when research is in", href: "evaluation" },
  { step: "knowledge_insights", label: "Source insights", detail: "Wider search, reranked, quoted word for word", href: "research" },
  { step: "evaluation", label: "Evaluation", detail: "Six scored dimensions with evidence", href: "evaluation" },
  { step: "evidence_validation", label: "Evidence validation", detail: "Every citation and claim label checked", href: "evaluation" },
  { step: "improvement", label: "Improvement loop", detail: "IdeaForm applies its own plan and evaluates again", href: "compare" },
  { step: "business", label: "Business", detail: "Customers, pricing and revenue", href: "documents" },
  { step: "product_design", label: "UI/UX design", detail: "Requirements, flows and screens", href: "blueprint?section=ui_ux" },
  { step: "technical_architect", label: "Architecture", detail: "Stack, architecture, schema and API", href: "blueprint?section=architecture" },
  { step: "documentation", label: "Documentation", detail: "PRD, roadmap, launch plan and reports", href: "documents" },
];

const STAGES: { title: string; steps: StepName[] }[] = [
  { title: "Understand the idea (NLP)", steps: ["understanding", "first_sources"] },
  { title: "Research and knowledge (RAG)", steps: ["research", "preliminary_evaluation", "knowledge_insights"] },
  { title: "Evaluate with evidence", steps: ["evaluation", "evidence_validation"] },
  { title: "Improve", steps: ["improvement"] },
  { title: "Build the blueprint", steps: ["business", "product_design", "technical_architect", "documentation"] },
];

function StepCard({
  item,
  step,
  projectId,
  lowConfidence,
}: {
  item: (typeof PIPELINE)[number];
  step?: AnalysisStep;
  projectId: string;
  lowConfidence: boolean;
}) {
  const running = step?.status === "running";
  const ready = step?.status === "succeeded";
  const body = (
    <>
      <div className="flex items-center justify-between gap-2">
        <span className="flex min-w-0 items-center gap-2">
          <span className="grid size-5 shrink-0 place-items-center">
            <StepIcon status={step?.status} />
          </span>
          <span className={cn("text-[13px] font-medium", step ? "text-ink" : "text-muted")}>{item.label}</span>
        </span>
        {step?.seconds != null && <span className="font-mono text-[11px] text-muted">{step.seconds}s</span>}
      </div>
      <span className="text-[11.5px] leading-snug text-muted">
        {step?.status === "failed" ? step.error ?? "Failed" : item.detail}
      </span>
      {(step?.attempt ?? 0) > 1 || lowConfidence ? (
        <span className="flex flex-wrap gap-1.5">
          {(step?.attempt ?? 0) > 1 && (
            <span className="rounded-full bg-warning-soft px-2 py-0.5 text-[10.5px] font-medium text-warning">retried</span>
          )}
          {lowConfidence && (
            <span className="rounded-full bg-warning-soft px-2 py-0.5 text-[10.5px] font-medium text-warning">low confidence</span>
          )}
        </span>
      ) : null}
      {(step?.rounds ?? []).length > 0 && (
        <ul className="flex flex-wrap gap-1.5">
          {step!.rounds!.map((r) => (
            <li key={r.round} className="rounded-md bg-surface-soft px-2 py-0.5 font-mono text-[11px] tabular text-ink">
              v{r.version_no}: {r.from ?? "—"} → {r.to ?? "—"}
            </li>
          ))}
        </ul>
      )}
    </>
  );
  const cls = cn(
    "flex min-h-[86px] flex-col gap-1.5 rounded-lg border p-3 transition-colors duration-150",
    running ? "border-primary/40 bg-primary/5" : ready ? "border-success/30 bg-success-soft/40" : "border-line bg-surface",
    step?.status === "failed" && "border-danger/30 bg-danger-soft/40",
  );
  return ready ? (
    <Link href={`/projects/${projectId}/${item.href}`} className={cn(cls, "hover:border-primary/40 hover:bg-primary/5")}>
      {body}
    </Link>
  ) : (
    <div className={cls}>{body}</div>
  );
}

function StepIcon({ status }: { status?: AnalysisStep["status"] }) {
  if (status === "succeeded") return <Check className="size-4 text-success" />;
  if (status === "running") return <Loader2 className="size-4 animate-spin text-primary" />;
  if (status === "failed") return <AlertTriangle className="size-4 text-danger" />;
  if (status === "skipped") return <Minus className="size-4 text-muted" />;
  return <span className="size-3 rounded-full border border-line" aria-hidden="true" />;
}

/** Live progress of a full analysis run (one row per agent step). */
export function AnalysisProgress({ runId, projectId }: { runId: string; projectId: string }) {
  const [run, setRun] = useState<TrackedRun | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setRun(await api.trackedRun(runId));
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not read the run.");
    }
  }, [runId]);

  const done = run?.status === "succeeded" || run?.status === "failed";
  useEffect(() => {
    void load();
    if (done) return;
    const timer = setInterval(() => void load(), 2500);
    return () => clearInterval(timer);
  }, [load, done]);

  const output = (run?.output ?? null) as AnalysisOutput | null;
  const steps = Object.fromEntries((output?.steps ?? []).map((s) => [s.step, s])) as Partial<Record<StepName, AnalysisStep>>;
  const finished = PIPELINE.filter((p) => steps[p.step] && steps[p.step]?.status !== "running").length;
  const progress = run?.status === "succeeded" ? 100 : Math.max(4, Math.round((finished / PIPELINE.length) * 100));
  const failed = run?.status === "failed";
  const seconds = output?.seconds ?? run?.duration_seconds ?? null;

  const stats: { label: string; value: string }[] = [
    { label: "Status", value: run?.status ?? "connecting" },
    { label: "Help level", value: output?.depth ?? String(run?.input?.depth ?? "—") },
    { label: "Time", value: seconds != null ? `${Math.round(seconds)} s` : "—" },
    { label: "Tokens", value: (output?.tokens ?? 0).toLocaleString() },
    { label: "Overall score", value: output?.overall_score != null ? String(output.overall_score) : "—" },
    { label: "Sources stored", value: output?.sources != null ? String(output.sources) : "—" },
  ];

  return (
    <div className="flex flex-col gap-4">
      {error && <ErrorNotice message={error} onRetry={load} />}
      <Card className="flex flex-col gap-6">
        {/* one full-width view: a side panel of six numbers left most of its column empty */}
        <div className="flex flex-wrap items-center gap-x-8 gap-y-4">
          <RadialGauge value={progress} size={116} stroke={9} label="progress" suffix="%" />
          <div className="flex min-w-[260px] flex-1 flex-col gap-1.5">
            <span className="t-label text-primary">Full analysis</span>
            <h3 className="t-section text-ink">
              {failed ? "The analysis stopped." : run?.status === "succeeded" ? "Analysis complete." : "Analysing your idea."}
            </h3>
            <p className="max-w-2xl text-[12.5px] leading-relaxed text-muted">
              {failed
                ? "Understanding failed, so nothing after it could run. Fix the idea text or try again; finished work is kept."
                : `${finished} of ${PIPELINE.length} sections ready. Each step starts as soon as its inputs exist: research begins while the idea is read, quick scores and the design sections form while research runs, and the full evaluation replaces the quick scores. Every tab fills in the moment its part lands.`}
            </p>
          </div>
        </div>

        <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line sm:grid-cols-3 xl:grid-cols-6">
          {stats.map((item) => (
            <div key={item.label} className="flex flex-col gap-0.5 bg-surface px-4 py-3">
              <dt className="t-label text-muted">{item.label}</dt>
              <dd
                className={cn(
                  "font-mono text-[14px] text-ink",
                  item.label === "Status" && (failed ? "text-danger" : run?.status === "succeeded" ? "text-success" : "text-primary"),
                )}
              >
                {item.value}
              </dd>
            </div>
          ))}
        </dl>

        {/* stages in order; the sections inside a stage run at the same time and show live, side by side */}
        <ol className="flex flex-col gap-5">
          {STAGES.map((stage) => ({
            stage,
            items: PIPELINE.filter((p) => stage.steps.includes(p.step) && steps[p.step]?.status !== "skipped"),
          }))
            .filter(({ items }) => items.length > 0)
            .map(({ stage, items }, index) => {
            return (
              <li key={stage.title} className="flex flex-col gap-2">
                <p className="t-label text-muted">
                  {index + 1}. {stage.title}
                  {items.length > 1 && <span className="normal-case tracking-normal"> · side by side</span>}
                </p>
                <div
                  className={cn(
                    "grid gap-2.5",
                    items.length === 2 && "sm:grid-cols-2",
                    items.length > 2 && "sm:grid-cols-2 xl:grid-cols-4",
                  )}
                >
                  {items.map((p) => (
                    <StepCard
                      key={p.step}
                      item={p}
                      step={steps[p.step]}
                      projectId={projectId}
                      lowConfidence={output?.low_confidence.includes(p.step) ?? false}
                    />
                  ))}
                </div>
              </li>
            );
          })}
        </ol>

        {((output?.notices ?? []).length > 0 || (output?.errors ?? []).length > 0 || output?.stopped) && (
          <ul className="flex flex-col gap-1.5">
            {output?.stopped && (
              <li className="rounded-lg bg-warning-soft px-3 py-2 text-[12px] text-ink">Stopped early: {output.stopped}</li>
            )}
            {(output?.notices ?? []).map((n) => (
              <li key={n} className="rounded-lg bg-surface-soft px-3 py-2 text-[12px] text-muted">
                {n}
              </li>
            ))}
            {(output?.errors ?? []).map((e) => (
              <li key={e} className="rounded-lg bg-danger-soft px-3 py-2 text-[12px] text-danger">
                {e}
              </li>
            ))}
          </ul>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
          {run?.status === "succeeded" ? (
            <div className="flex flex-wrap items-center gap-2">
              <Link href={`/projects/${projectId}/documents`} className={buttonStyles("primary", "md")}>
                Open the reports <ArrowRight className="size-4" />
              </Link>
              <Link href={`/projects/${projectId}/export`} className={buttonStyles("secondary", "md")}>
                <Download className="size-4" /> Export PDF or ZIP
              </Link>
            </div>
          ) : (
            <span />
          )}
          <p className="flex items-center gap-1.5 text-[11.5px] text-muted">
            <Clock className="size-3.5" />
            {done ? "Finished. Every step is listed on the Versions tab." : "Updates every few seconds. You can leave this page; the run continues."}
          </p>
        </div>
      </Card>
    </div>
  );
}
