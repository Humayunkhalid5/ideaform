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

/** Run ``reload`` when a running analysis finishes, so an open page fills in by itself. */
export function useWhenAnalysisFinishes(reload: () => void): void {
  const { working } = useProject();
  const was = useRef(working);
  useEffect(() => {
    if (was.current && !working) reload();
    was.current = working;
  }, [working, reload]);
}
