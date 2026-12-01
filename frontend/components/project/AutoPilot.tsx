"use client";

import { ArrowRight, CheckCircle2, Clock, Loader2, RotateCw, Sparkles } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import type { AnalysisMode, ProjectDetail } from "@/lib/types";

/**
 * The one control for the whole pipeline in the project header.
 *
 * Non-technical: no button at all. IdeaForm finishes the analysis by itself (the layout resumes
 * it automatically); this only says what it is doing and links to the live progress.
 * Technical: a single action instead of a button per phase. It finishes whatever is missing,
 * or, when everything is done, runs the analysis again after the user's changes.
 */
export function AutoPilot({
  project,
  guided,
  working,
  runId,
  applyAt,
  onRun,
}: {
  project: ProjectDetail;
  guided: boolean;
  working: boolean;
  runId: string | null;
  /** when the pending requirement changes will be applied automatically (ms epoch) */
  applyAt: number | null;
  onRun: (mode: AnalysisMode) => Promise<void>;
}) {
  const [starting, setStarting] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const a = project.analysis;
  const progress = runId ? `/projects/${project.id}/run?run=${runId}` : null;

  useEffect(() => {
    if (applyAt === null) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [applyAt]);

  async function run(mode: AnalysisMode) {
    setStarting(true);
    try {
      await onRun(mode);
    } finally {
      setStarting(false);
    }
  }

  // the requirements changed: IdeaForm applies them in a moment (or now, on request)
  if (a?.stale && !working) {
    const seconds = applyAt ? Math.max(0, Math.ceil((applyAt - now) / 1000)) : 0;
    return (
      <div className="flex flex-col items-end gap-1.5 text-right">
        <p className="flex items-center gap-1.5 text-[13px] font-medium text-ink">
          <RotateCw className="size-4 text-primary" />
          {seconds > 0 ? `Applying your changes in ${seconds}s` : "Applying your changes…"}
        </p>
        <p className="max-w-xs text-[11.5px] leading-snug text-muted">
          {guided
            ? "IdeaForm updates your specification, evaluation and documents to match."
            : "The evaluation, schema, API and other documents are updated to your new requirements."}
        </p>
        {!guided && (
          <Button size="sm" variant="secondary" onClick={() => run("refresh")} disabled={starting}>
            {starting ? <Loader2 className="size-3.5 animate-spin" /> : <RotateCw className="size-3.5" />}
            Update now
          </Button>
        )}
      </div>
    );
  }

  if (working) {
    return (
      <div className="flex flex-col items-end gap-1 text-right">
        <p className="flex items-center gap-1.5 text-[13px] font-medium text-ink">
          <Loader2 className="size-4 animate-spin text-primary" />
          {guided ? "IdeaForm is working on your project" : "Analysis running"}
        </p>
        {progress && (
          <Link href={progress} className="inline-flex items-center gap-1 text-[12px] text-primary hover:underline">
            Watch progress <ArrowRight className="size-3" />
          </Link>
        )}
      </div>
    );
  }

  if (guided) {
    const paused = Boolean(a?.last_run_stopped) && !a?.complete;
    return (
      <div className="flex max-w-xs flex-col items-end gap-1 text-right">
        {a?.complete ? (
          <p className="flex items-center gap-1.5 text-[13px] font-medium text-success">
            <CheckCircle2 className="size-4" /> Everything is ready
          </p>
        ) : paused ? (
          <>
            <p className="flex items-center gap-1.5 text-[13px] font-medium text-warning">
              <Clock className="size-4" /> Paused for now
            </p>
            <p className="text-[11.5px] leading-snug text-muted">
              The AI service's daily limit was reached. IdeaForm continues by itself when you come back later.
            </p>
          </>
        ) : (
          <p className="flex items-center gap-1.5 text-[13px] text-muted">
            <Loader2 className="size-4 animate-spin" /> Getting ready…
          </p>
        )}
      </div>
    );
  }

  const finish = !a?.complete;
  return (
    <Button
      onClick={() => run(finish ? "resume" : "full")}
      disabled={starting}
      title={finish ? "Runs every step that is still missing" : "Runs the whole analysis again on the current requirements"}
    >
      {starting ? <Loader2 className="size-4 animate-spin" /> : finish ? <Sparkles className="size-4" /> : <RotateCw className="size-4" />}
      {a?.evaluated || a?.last_run_id ? (finish ? "Finish the analysis" : "Update the analysis") : "Run the analysis"}
    </Button>
  );
}
