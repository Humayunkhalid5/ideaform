"use client";

import { ArrowRight, ChevronRight } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ProjectTabs } from "@/components/layout/ProjectTabs";
import { AutoPilot } from "@/components/project/AutoPilot";
import { ProjectContext } from "@/components/project/ProjectContext";
import { StatusBadge } from "@/components/ui/badge";
import { buttonStyles } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { HELP_LEVEL_LABEL } from "@/lib/idea";
import type { AnalysisMode, ProjectDetail } from "@/lib/types";
import { formatRelative } from "@/lib/utils";

/** after a run stopped early (e.g. the AI's daily limit), wait this long before trying again */
const RETRY_AFTER_STOP_MS = 3 * 60 * 60 * 1000;
/** never start the automatic resume twice within this window from the same browser tab */
const RESUME_GUARD_MS = 10 * 60 * 1000;
/** after a change to the requirements, wait this long without further changes, then apply them */
const APPLY_CHANGES_AFTER_MS = 8 * 1000;
/** while a run works, check this often for steps that landed (one cheap request) */
const POLL_WHILE_WORKING_MS = 5 * 1000;

export default function ProjectLayout({ children }: { children: React.ReactNode }) {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const router = useRouter();
  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [failed, setFailed] = useState(false);
  const [runId, setRunId] = useState<string | null>(null);
  const [startError, setStartError] = useState<string | null>(null);
  const autoTried = useRef(false);

  const load = useCallback(() => {
    api
      .project(id)
      .then((data) => {
        setProject(data);
        setFailed(false);
        if (data.analysis?.active_run_id) setRunId(data.analysis.active_run_id);
      })
      .catch(() => setFailed(true));
  }, [id]);

  useEffect(() => {
    load();
  }, [load]);

  const guided = project?.expertise === "non_technical";
  const working = Boolean(project?.analysis?.active_run_id) || project?.status === "analysing";

  // while IdeaForm works, keep the header (and the pages reading the context) current
  useEffect(() => {
    if (!working) return;
    const timer = setInterval(load, POLL_WHILE_WORKING_MS);
    return () => clearInterval(timer);
  }, [working, load]);

  const runAnalysis = useCallback(
    async (mode: AnalysisMode): Promise<string | null> => {
      setStartError(null);
      try {
        const { run_id } = await api.analyse(id, undefined, mode);
        setRunId(run_id);
        load();
        return run_id;
      } catch (err) {
        const message = err instanceof Error ? err.message : "Could not start the analysis.";
        const running = /run ([0-9a-f-]{36})/.exec(message)?.[1];
        if (running) {
          setRunId(running);
          return running;
        }
        setStartError(message);
        return null;
      }
    },
    [id, load],
  );

  // Non-technical: nobody presses a button per phase. When something is missing for the current
  // version and nothing is running, IdeaForm finishes it by itself (resume = only what is missing).
  useEffect(() => {
    if (!project || !guided || working || autoTried.current) return;
    const a = project.analysis;
    if (!a || a.complete || a.stale) return;  // a changed spec is applied by the effect below
    if (a.last_run_stopped && a.last_run_finished_at) {
      const since = Date.now() - new Date(a.last_run_finished_at).getTime();
      if (since < RETRY_AFTER_STOP_MS) return; // e.g. the AI's daily limit: try again later
    }
    const key = `ideaform:auto-resume:${project.id}`;
    const last = Number(window.sessionStorage.getItem(key) || 0);
    if (Date.now() - last < RESUME_GUARD_MS) return;
    autoTried.current = true;
    window.sessionStorage.setItem(key, String(Date.now()));
    void runAnalysis("resume");
  }, [project, guided, working, runAnalysis]);

  // Technical and non-technical alike: when the requirements changed after the last evaluation,
  // IdeaForm applies the change by itself (research kept; evaluation and blueprint follow) once
  // the user has stopped editing for a moment, so ten quick edits cause one update, not ten.
  const stale = Boolean(project?.analysis?.stale);
  const changedAt = project?.analysis?.spec_changed_at ?? null;
  const [applyAt, setApplyAt] = useState<number | null>(null);
  useEffect(() => {
    if (!stale || working || !changedAt) {
      setApplyAt(null);
      return;
    }
    const due = new Date(changedAt).getTime() + APPLY_CHANGES_AFTER_MS;
    setApplyAt(due);
    const key = `ideaform:applied:${id}:${changedAt}`;
    const timer = setTimeout(() => {
      if (window.sessionStorage.getItem(key)) return;  // this change was already sent
      window.sessionStorage.setItem(key, "1");
      void runAnalysis("refresh");
    }, Math.max(0, due - Date.now()));
    return () => clearTimeout(timer);
  }, [stale, working, changedAt, id, runAnalysis]);

  const context = useMemo(
    () => ({ project, guided, working, refresh: load, runAnalysis }),
    [project, guided, working, load, runAnalysis],
  );

  return (
    <ProjectContext.Provider value={context}>
      <div className="flex flex-col gap-4">
        <Link
          href="/dashboard"
          className="flex w-fit items-center gap-1 font-mono text-[11px] uppercase tracking-[0.08em] text-muted transition-colors hover:text-ink"
        >
          Projects <ChevronRight className="size-3" />
          <span className="text-ink">Dossier</span>
        </Link>

        {project ? (
          <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-start">
            <div className="flex min-w-0 flex-col gap-1.5">
              <div className="flex flex-wrap items-center gap-1.5">
                <StatusBadge status={project.status} />
                <span className="rounded bg-surface-soft px-2 py-0.5 text-[12px] capitalize text-muted">
                  {project.category}
                </span>
                <span className="rounded bg-surface-soft px-2 py-0.5 font-mono text-[11px] text-muted">
                  v{project.version?.version_no ?? 1}
                </span>
                <span className="text-[12px] text-muted">updated {formatRelative(project.updated_at)}</span>
              </div>
              <h1 className="text-balance break-words text-[clamp(1.6rem,3vw,2.4rem)] font-semibold leading-[1.08] tracking-[-0.035em]">
                <span key={project.title} className="if-heading max-w-full align-bottom">{project.title}</span>
              </h1>
              <p className="text-[12.5px] text-muted">
                {guided ? "IdeaForm handles every step for you" : `Depth · ${HELP_LEVEL_LABEL[project.help_level]}`}
              </p>
            </div>

            <div className="flex shrink-0 flex-col items-stretch gap-1.5 sm:items-end">
              <div className="flex items-center gap-2">
                {!guided && (
                  <Link href={`/projects/${id}/understand`} className={buttonStyles("secondary", "md")}>
                    Requirements
                  </Link>
                )}
                <AutoPilot
                  project={project}
                  guided={guided}
                  working={working}
                  runId={runId}
                  applyAt={applyAt}
                  onRun={async (mode) => {
                    const run = await runAnalysis(mode);
                    if (run) router.push(`/projects/${id}/run?run=${run}`);
                  }}
                />
              </div>
              {startError && <p className="max-w-xs text-right text-[12px] text-danger">{startError}</p>}
            </div>
          </div>
        ) : (
          <div className="flex flex-col gap-2">
            <Skeleton className="h-4 w-40" />
            <Skeleton className="h-8 w-80 max-w-full" />
            {failed && (
              <p className="flex items-center gap-1.5 text-[12px] text-danger">
                This project could not be loaded. Check that the API is running.
                <ArrowRight className="size-3" />
              </p>
            )}
          </div>
        )}

        <ProjectTabs projectId={id} />

        <div className="pt-2">{children}</div>
      </div>
    </ProjectContext.Provider>
  );
}
