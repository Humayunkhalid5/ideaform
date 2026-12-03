"use client";

import { createContext, useContext, useEffect, useRef } from "react";

import type { AnalysisMode, ProjectDetail } from "@/lib/types";

export interface ProjectContextValue {
  project: ProjectDetail | null;
  /** non-technical: IdeaForm does every step itself, so pages show results, not phase buttons */
  guided: boolean;
  /** an analysis is running right now */
  working: boolean;
  refresh: () => void;
  /** start the whole analysis (full, resume or refresh); returns the run id or null */
  runAnalysis: (mode: AnalysisMode) => Promise<string | null>;
}

/** while a run works, an open page reloads at most this often as steps land */
const STEP_RELOAD_MS = 15 * 1000;

export const ProjectContext = createContext<ProjectContextValue>({
  project: null,
  guided: false,
  working: false,
  refresh: () => {},
  runAnalysis: async () => null,
});

/** The current project, its mode and the automatic pipeline's state (from the project layout). */
export function useProject(): ProjectContextValue {
  return useContext(ProjectContext);
}

/**
 * Run ``reload`` when a running analysis finishes, and each time one of its steps lands
 * (a research source, the evaluation, a blueprint section), so an open page fills in step by
 * step, side by side with the work, instead of only at the end.
 *
 * With ``{ steps: false }`` the page reloads only when the run ends: for a page whose content
 * should appear complete, in its final layout, rather than reshuffle while work lands.
 */
export function useWhenAnalysisFinishes(reload: () => void, options: { steps?: boolean } = {}): void {
  const steps = options.steps ?? true;
  const { working, project } = useProject();
  const progress = project?.analysis?.progress_at ?? null;
  const was = useRef({ working, progress });
  const lastReload = useRef(0);
  const pending = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => {
    const before = was.current;
    was.current = { working, progress };
    if (before.working && !working) {
      // the run ended: show the final state now
      if (pending.current) clearTimeout(pending.current);
      pending.current = null;
      lastReload.current = Date.now();
      reload();
      return;
    }
    if (!steps || !working || progress === null || progress === before.progress || pending.current) return;
    // a step landed: refresh, at most once per STEP_RELOAD_MS (research adds sources in bursts)
    const wait = Math.max(0, STEP_RELOAD_MS - (Date.now() - lastReload.current));
    pending.current = setTimeout(() => {
      pending.current = null;
      lastReload.current = Date.now();
      reload();
    }, wait);
  }, [working, progress, reload, steps]);
  useEffect(() => () => {
    if (pending.current) clearTimeout(pending.current);
  }, []);
}
