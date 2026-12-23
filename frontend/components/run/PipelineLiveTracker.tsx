"use client";

import {
  AlertTriangle,
  BookOpen,
  Check,
  ExternalLink,
  FileText,
  Gauge,
  Lightbulb,
  Pin,
  PinOff,
  Search,
  ShieldCheck,
} from "lucide-react";
import Link from "next/link";
import { type ReactNode, useEffect, useMemo, useState } from "react";

import { Skeleton } from "@/components/ui/skeleton";
import type { RunEvent, RunSnapshot, RunSource, StreamMode } from "@/lib/use-run-stream";
import { cn } from "@/lib/utils";

type PhaseKey = "understand" | "research" | "evaluate" | "blueprint";
type PhaseState = "waiting" | "running" | "partial" | "done" | "failed";

const PHASES: { key: PhaseKey; label: string; steps: string[]; icon: typeof Search }[] = [
  { key: "understand", label: "Understand", steps: ["understanding"], icon: Lightbulb },
  { key: "research", label: "Research", steps: ["first_sources", "research", "knowledge_insights"], icon: Search },
  {
    key: "evaluate",
    label: "Evaluate",
    steps: ["preliminary_evaluation", "evaluation", "evidence_validation", "improvement"],
    icon: Gauge,
  },
  {
    key: "blueprint",
    label: "Blueprint",
    steps: ["business", "product_design", "technical_architect", "documentation"],
    icon: FileText,
  },
];

const SECTION_NAMES: Record<string, string> = {
  ui_ux: "UI/UX",
  architecture: "Architecture",
  database_schema: "Database schema",
  api_spec: "API",
  prd: "PRD",
  roadmap: "Roadmap",
  launch_plan: "Launch plan",
  feasibility_report: "Feasibility report",
  business_model: "Business model",
};

// the step that finishes each phase (the other steps of a phase can finish earlier)
const FINAL: Record<PhaseKey, string[]> = {
  understand: ["understanding"],
  research: ["research"],
  evaluate: ["evidence_validation", "evaluation"],
  blueprint: ["documentation"],
};

function phaseState(snapshot: RunSnapshot | null, key: PhaseKey, steps: string[]): PhaseState {
  const mine = (snapshot?.steps ?? []).filter((s) => steps.includes(s.step) && s.status !== "skipped");
  const terminal = snapshot != null && TERMINAL(snapshot);
  if (!mine.length) return terminal ? "done" : "waiting";
  if (mine.some((s) => s.status === "running")) return "running";
  if (mine.every((s) => s.status === "failed")) return "failed";
  const finalDone = mine.some((s) => FINAL[key].includes(s.step) && (s.status === "succeeded" || s.status === "failed"));
  if (finalDone || terminal) return "done";
  return "partial"; // some sections are in, the rest waits for its inputs
}

function TERMINAL(s: RunSnapshot): boolean {
  return s.status === "succeeded" || s.status === "failed" || s.status === "cancelled";
}

function clock(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

/** Elapsed time that ticks every second while the run is going. */
function useElapsed(snapshot: RunSnapshot | null): number {
  const [now, setNow] = useState(() => Date.now());
  const running = snapshot != null && !TERMINAL(snapshot);
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [running]);
  if (!snapshot?.started_at) return 0;
  const start = new Date(snapshot.started_at).getTime();
  const end = snapshot.finished_at ? new Date(snapshot.finished_at).getTime() : now;
  return end - start;
}

/** Pinned sources, kept in this browser per project. */
function usePins(projectId: string) {
  const key = `ideaform:pinned-sources:${projectId}`;
  const [pins, setPins] = useState<RunSource[]>([]);
  useEffect(() => {
    try {
      setPins(JSON.parse(window.localStorage.getItem(key) ?? "[]") as RunSource[]);
    } catch {
      setPins([]);
    }
  }, [key]);
  const toggle = (source: RunSource) => {
    setPins((prev) => {
      const next = prev.some((p) => p.id === source.id) ? prev.filter((p) => p.id !== source.id) : [source, ...prev];
      try {
        window.localStorage.setItem(key, JSON.stringify(next.slice(0, 30)));
      } catch {
        // storage full or blocked: pins stay for this visit only
      }
      return next;
    });
  };
  return { pins, toggle };
}

function PhaseIcon({ state, Icon }: { state: PhaseState; Icon: typeof Search }) {
  if (state === "done") return <Check className="size-4 text-mist" aria-hidden="true" />;
  if (state === "running") {
    return (
      <span className="relative grid size-2.5 place-items-center" aria-hidden="true">
        <span className="absolute inset-0 animate-ping rounded-full bg-cyan motion-reduce:hidden" />
        <span className="size-2.5 rounded-full bg-cyan" />
      </span>
    );
  }
  if (state === "partial") return <Icon className="size-4 text-primary" aria-hidden="true" />;
  if (state === "failed") return <AlertTriangle className="size-4 text-danger" aria-hidden="true" />;
  return <Icon className="size-4 text-muted" aria-hidden="true" />;
}

const STATE_TEXT: Record<PhaseState, string> = {
  waiting: "Waiting",
  running: "Working",
  partial: "Partly ready",
  done: "Done",
  failed: "Failed",
};

/**
 * The live view of a full analysis: a four-phase stepper with the current message and a timer,
 * an activity feed, results that appear as each phase lands, and what can be read meanwhile
 * (sources to pin, assumptions to check).
 */
export function PipelineLiveTracker({
  snapshot,
  events,
  mode,
  projectId,
}: {
  snapshot: RunSnapshot | null;
  events: RunEvent[];
  mode: StreamMode;
  projectId: string;
}) {
  const elapsed = useElapsed(snapshot);
  const { pins, toggle } = usePins(projectId);
  const states = useMemo(
    () => Object.fromEntries(PHASES.map((p) => [p.key, phaseState(snapshot, p.key, p.steps)])) as Record<PhaseKey, PhaseState>,
    [snapshot],
  );
  const latest = events.length ? events[events.length - 1] : null;
  const progress = snapshot?.progress_pct ?? 2;
  const finished = snapshot != null && TERMINAL(snapshot);
  const failed = snapshot?.status === "failed";
  const sources = snapshot?.research?.items ?? [];
  const understanding = snapshot?.understanding;
  const evaluation = snapshot?.evaluation;
  const artifacts = (snapshot?.artifacts ?? []).filter((a) => SECTION_NAMES[a]);
  const feed = [...events].reverse().slice(0, 12);
  const pinned = new Set(pins.map((p) => p.id));

  return (
    <div className="flex flex-col gap-4">
      {/* phase stepper, current message, timer */}
      <section
        className="if-dark-scope if-lit flex min-w-0 flex-col gap-5 rounded-card p-5 shadow-e2 backdrop-blur-md"
        data-fx
        aria-label="Analysis progress"
      >
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex min-w-0 flex-1 flex-col gap-1.5">
            <span className="t-label text-primary">Full analysis</span>
            <h3 className="t-section text-ink">
              {failed ? "The analysis stopped." : finished ? "Analysis complete." : "Analysing your idea."}
            </h3>
            <p className="min-h-[1.25rem] max-w-2xl text-[12.5px] leading-relaxed text-muted" aria-live="polite">
              {latest?.message ?? (mode === "connecting" ? "Connecting to the run." : "Starting the first steps.")}
            </p>
          </div>
          <div className="flex flex-col items-end gap-1">
            <span className="font-mono text-[22px] leading-none tabular-nums text-ink" aria-label="Elapsed time">
              {clock(elapsed)}
            </span>
            <span className="flex items-center gap-1.5 text-[11px] text-muted">
              <span
                className={cn(
                  "size-1.5 rounded-full",
                  mode === "live" ? "bg-cyan" : mode === "polling" ? "bg-warning" : "bg-line",
                  mode === "live" && !finished && "animate-pulse",
                )}
                aria-hidden="true"
              />
              {finished
                ? "Finished"
                : mode === "live"
                  ? "Updating as it happens"
                  : mode === "polling"
                    ? "Reconnecting; checking every few seconds"
                    : "Connecting"}
            </span>
          </div>
        </div>

        <div
          className="h-1.5 overflow-hidden rounded-full bg-line"
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={progress}
          aria-label="Overall progress"
        >
          <div
            className={cn("h-full w-full origin-left rounded-full transition-transform duration-500 ease-out-soft",
              failed ? "bg-danger" : "bg-gradient-to-r from-cyan to-mist")}
            style={{ transform: `scaleX(${Math.max(0.02, progress / 100)})` }}
          />
        </div>

        <ol className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {PHASES.map((phase, i) => {
            const state = states[phase.key];
            return (
              <li
                key={phase.key}
                className={cn(
                  "flex items-center gap-2.5 rounded-lg border px-3 py-2.5 transition-colors duration-200",
                  (state === "running" || state === "partial") && "border-cyan-glow border-t-mist/25 bg-primary-soft",
                  state === "done" && "border-mist/30 bg-mist/10",
                  state === "failed" && "border-danger/30 bg-danger-soft/40",
                  state === "waiting" && "border-dashed border-line",
                )}
              >
                <span className="grid size-5 shrink-0 place-items-center">
                  <PhaseIcon state={state} Icon={phase.icon} />
                </span>
                <span className="flex min-w-0 flex-col">
                  <span className={cn("text-[13px] font-medium", state === "waiting" ? "text-muted" : "text-ink")}>
                    {i + 1}. {phase.label}
                  </span>
                  <span className="text-[11px] text-muted">{STATE_TEXT[state]}</span>
                </span>
              </li>
            );
          })}
        </ol>
      </section>

      {/* results as each phase lands */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-4">
        <ResultCard title="Understanding" icon={Lightbulb} state={states.understand}
          href={`/projects/${projectId}/understand`}>
          {understanding ? (
            <>
              <p className="line-clamp-3 text-[12.5px] leading-relaxed text-ink">{understanding.problem || "Structured."}</p>
              <dl className="flex flex-wrap gap-x-4 gap-y-1 text-[11.5px] text-muted">
                {understanding.category && <Fact label="Category" value={understanding.category} />}
                {understanding.location && <Fact label="Place" value={understanding.location} />}
                <Fact label="Requirements" value={String(understanding.requirements)} />
              </dl>
            </>
          ) : null}
        </ResultCard>

        <ResultCard title="Research" icon={Search} state={states.research} href={`/projects/${projectId}/research`}>
          {snapshot?.research && snapshot.research.sources_count > 0 ? (
            <>
              <p className="font-mono text-[22px] leading-none tabular-nums text-ink">
                {snapshot.research.sources_count}
                <span className="ml-1.5 font-sans text-[12px] text-muted">sources</span>
              </p>
              <ul className="flex flex-wrap gap-1.5">
                {Object.entries(snapshot.research.by_publisher).slice(0, 4).map(([name, n]) => (
                  <li key={name} className="rounded-md bg-surface-soft px-2 py-0.5 text-[11px] text-ink">
                    {name} <span className="tabular-nums text-muted">{n}</span>
                  </li>
                ))}
              </ul>
              {snapshot.research.verified_count > 0 && (
                <p className="flex items-center gap-1 text-[11.5px] text-muted">
                  <ShieldCheck className="size-3.5 text-success" aria-hidden="true" />
                  {snapshot.research.verified_count} with quotes checked against the page
                </p>
              )}
            </>
          ) : null}
        </ResultCard>

        <ResultCard title="Evaluation" icon={Gauge} state={states.evaluate} href={`/projects/${projectId}/evaluation`}>
          {evaluation && evaluation.overall_score != null ? (
            <>
              <p className="font-mono text-[22px] leading-none tabular-nums text-ink">
                {evaluation.overall_score}
                <span className="ml-1 font-sans text-[12px] text-muted">/ 100</span>
              </p>
              <p className="text-[11.5px] text-muted">
                {evaluation.preliminary
                  ? "Quick score from what is known so far; the full evaluation replaces it."
                  : "Six dimensions scored with cited evidence."}
              </p>
            </>
          ) : null}
        </ResultCard>

        <ResultCard title="Blueprint" icon={FileText} state={states.blueprint} href={`/projects/${projectId}/blueprint`}>
          {artifacts.length > 0 ? (
            <ul className="flex flex-wrap gap-1.5">
              {artifacts.map((a) => (
                <li key={a} className="flex items-center gap-1 rounded-md bg-success-soft/60 px-2 py-0.5 text-[11px] text-ink">
                  <Check className="size-3 text-success" aria-hidden="true" /> {SECTION_NAMES[a]}
                </li>
              ))}
            </ul>
          ) : null}
        </ResultCard>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* activity feed */}
        <section className="if-card flex min-w-0 flex-col gap-3 p-5" aria-label="Activity">
          <div className="flex items-center justify-between gap-2">
            <h4 className="t-sub text-ink">Activity</h4>
            <span className="text-[11px] text-muted">{events.length} updates</span>
          </div>
          {feed.length === 0 ? (
            <p className="text-[12px] text-muted">Updates appear here as each step starts and finishes.</p>
          ) : (
            <ol className="flex flex-col">
              {feed.map((e, i) => (
                <li
                  key={`${e.at}-${e.step}-${e.status}-${i}`}
                  className={cn("flex gap-3 border-b border-line py-2 last:border-b-0", i === 0 && "animate-rise")}
                >
                  <span className="w-11 shrink-0 pt-px font-mono text-[11px] tabular-nums text-muted">
                    {e.elapsed_ms ? clock(e.elapsed_ms) : ""}
                  </span>
                  <span className="grid size-4 shrink-0 place-items-center pt-0.5">
                    {e.status === "completed" ? (
                      <Check className="size-3.5 text-success" aria-hidden="true" />
                    ) : e.status === "failed" ? (
                      <AlertTriangle className="size-3.5 text-danger" aria-hidden="true" />
                    ) : (
                      <span className="size-1.5 rounded-full bg-cyan" aria-hidden="true" />
                    )}
                  </span>
                  <span className="min-w-0 text-[12.5px] leading-snug text-ink">{e.message}</span>
                </li>
              ))}
            </ol>
          )}
        </section>

        {/* what can be read while the rest runs */}
        <section className="if-card flex min-w-0 flex-col gap-4 p-5" aria-label="While you wait">
          <div className="flex flex-col gap-1">
            <h4 className="t-sub text-ink">While you wait</h4>
            <p className="text-[12px] text-muted">
              Read the sources as they are found and pin the ones you want to keep in view. Check the assumptions
              IdeaForm made; you can change them on the Understanding tab.
            </p>
          </div>

          {pins.length > 0 && (
            <div className="flex flex-col gap-1.5">
              <p className="t-label text-muted">Pinned</p>
              <SourceList items={pins} pinned={pinned} onToggle={toggle} />
            </div>
          )}

          <div className="flex flex-col gap-1.5">
            <p className="t-label text-muted">Latest sources</p>
            {sources.length ? (
              <SourceList items={sources.filter((s) => !pinned.has(s.id)).slice(0, 6)} pinned={pinned} onToggle={toggle} />
            ) : states.research === "running" ? (
              <div className="flex flex-col gap-2" aria-hidden="true">
                <Skeleton className="h-4 w-4/5" />
                <Skeleton className="h-4 w-3/5" />
              </div>
            ) : (
              <p className="text-[12px] text-muted">Sources show up here once research starts.</p>
            )}
          </div>

          {understanding && understanding.assumptions.length > 0 && (
            <div className="flex flex-col gap-1.5">
              <p className="t-label text-muted">Assumptions to check</p>
              <ul className="flex flex-col gap-1">
                {understanding.assumptions.slice(0, 5).map((a) => (
                  <li key={a} className="flex gap-2 text-[12.5px] leading-snug text-ink">
                    <BookOpen className="mt-0.5 size-3.5 shrink-0 text-muted" aria-hidden="true" />
                    {a}
                  </li>
                ))}
              </ul>
              <Link href={`/projects/${projectId}/understand`} className="text-[12px] font-medium text-primary hover:underline">
                Review the assumptions
              </Link>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex gap-1">
      <dt>{label}</dt>
      <dd className="font-medium text-ink">{value}</dd>
    </div>
  );
}

function ResultCard({
  title,
  icon: Icon,
  state,
  href,
  children,
}: {
  title: string;
  icon: typeof Search;
  state: PhaseState;
  href: string;
  children: ReactNode;
}) {
  const ready = children != null && children !== false;
  return (
    <section className="if-card flex min-h-[132px] min-w-0 flex-col gap-2.5 p-4" aria-label={title} aria-busy={state === "running"}>
      <div className="flex items-center justify-between gap-2">
        <span className="flex items-center gap-2 text-[13px] font-medium text-ink">
          <Icon className="size-4 text-muted" aria-hidden="true" /> {title}
        </span>
        {ready && (
          <Link href={href} className="text-[11.5px] font-medium text-primary hover:underline">
            Open
          </Link>
        )}
      </div>
      {ready ? (
        <div className="flex animate-rise flex-col gap-2">{children}</div>
      ) : state === "running" || state === "partial" ? (
        <div className="flex flex-col gap-2" aria-hidden="true">
          <Skeleton className="h-5 w-16" />
          <Skeleton className="h-3.5 w-full" />
          <Skeleton className="h-3.5 w-2/3" />
        </div>
      ) : (
        <p className="text-[12px] text-muted">{state === "failed" ? "This part did not finish." : "Starts when its inputs are ready."}</p>
      )}
    </section>
  );
}

function SourceList({
  items,
  pinned,
  onToggle,
}: {
  items: RunSource[];
  pinned: Set<string>;
  onToggle: (s: RunSource) => void;
}) {
  return (
    <ul className="flex flex-col">
      {items.map((s) => {
        const isPinned = pinned.has(s.id);
        return (
          <li key={s.id} className="flex items-center gap-2 border-b border-line py-1.5 last:border-b-0">
            <span className="min-w-0 flex-1">
              {s.url ? (
                <a
                  href={s.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="flex items-center gap-1 text-[12.5px] text-ink hover:text-primary"
                >
                  <span className="truncate">{s.title}</span>
                  <ExternalLink className="size-3 shrink-0 text-muted" aria-hidden="true" />
                </a>
              ) : (
                <span className="truncate text-[12.5px] text-ink">{s.title}</span>
              )}
              <span className="flex items-center gap-1 text-[11px] text-muted">
                {s.publisher}
                {s.verified && (
                  <>
                    <span aria-hidden="true">·</span>
                    <ShieldCheck className="size-3 text-success" aria-hidden="true" /> quote checked
                  </>
                )}
              </span>
            </span>
            <button
              type="button"
              onClick={() => onToggle(s)}
              className="grid size-7 shrink-0 place-items-center rounded-md text-muted transition-colors duration-150 hover:bg-surface-soft hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
              aria-pressed={isPinned}
              aria-label={isPinned ? `Unpin ${s.title}` : `Pin ${s.title}`}
            >
              {isPinned ? <PinOff className="size-3.5" /> : <Pin className="size-3.5" />}
            </button>
          </li>
        );
      })}
    </ul>
  );
}
