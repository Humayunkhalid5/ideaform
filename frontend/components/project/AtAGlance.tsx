"use client";

import { ArrowRight, Hammer, Rocket, Sparkles, TrendingDown, TrendingUp } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { useProject } from "@/components/project/ProjectContext";
import { RadialGauge, scoreTone } from "@/components/scores/RadialGauge";
import { buttonStyles } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { api } from "@/lib/api";
import { DISCLAIMER } from "@/lib/constants";
import type { Blueprint, Evaluation, ProjectDetail } from "@/lib/types";

/**
 * The first thing on a project: where the idea stands and the one next step.
 * Everything a non-technical founder needs is here, without opening a tab.
 */
export function AtAGlance({ project }: { project: ProjectDetail }) {
  const { guided } = useProject();
  const [evaluation, setEvaluation] = useState<Evaluation | null | undefined>(undefined);
  const [blueprint, setBlueprint] = useState<Blueprint | null>(null);

  useEffect(() => {
    let live = true;
    // while IdeaForm improves the idea, the newest version is not scored yet: show the score
    // of the version it came from until the new one lands
    const versionNo = project.version?.version_no ?? 1;
    api
      .evaluations(project.id)
      .then(async (list) => {
        if (list[0] || versionNo <= 1) return list[0] ?? null;
        const earlier = await api.evaluations(project.id, versionNo - 1).catch(() => []);
        return earlier[0] ?? null;
      })
      .then((found) => live && setEvaluation(found))
      .catch(() => live && setEvaluation(null));
    api
      .blueprint(project.id)
      .then((bp) => live && setBlueprint(bp))
      .catch(() => live && setBlueprint(null));
    return () => {
      live = false;
    };
  }, [project.id, project.version?.version_no, project.updated_at]);

  const base = `/projects/${project.id}`;
  const made = blueprint?.artifacts.length ?? 0;
  const missing = blueprint?.missing.length ?? 0;
  const hasLaunchPlan = blueprint?.artifacts.some((a) => a.artifact_type === "launch_plan") ?? false;

  const live = project.analysis?.active_run_id;
  const unfinished = !project.analysis?.complete;
  const next = live
    ? { href: `${base}/run?run=${live}`, label: "Watch the progress", icon: ArrowRight,
        why: "IdeaForm is working on your project right now. Every page fills in by itself." }
    : guided && unfinished
      ? { href: `${base}/understand`, label: "See your specification", icon: ArrowRight,
          why: project.analysis?.last_run_stopped
            ? "Paused because the AI service's daily limit was reached. IdeaForm finishes the rest by itself later."
            : "IdeaForm is finishing the analysis by itself. Meanwhile, read what it decided for you." }
      : !evaluation
    ? { href: `${base}/evaluation`, label: "Evaluate this idea", icon: Sparkles,
        why: "Score it on six dimensions with evidence before building anything." }
    : made === 0 || missing > 0
      ? { href: `${base}/blueprint`, label: made === 0 ? "Generate the blueprint" : "Finish the blueprint", icon: Hammer,
          why: "Turn the evaluated idea into a PRD, architecture, database schema, API and roadmap." }
      : hasLaunchPlan
        ? { href: `${base}/blueprint?section=launch_plan`, label: "Open the launch plan", icon: Rocket,
            why: "Your step-by-step path to a registered, funded company, with local support." }
        : { href: `${base}/export`, label: "Export the dossier", icon: ArrowRight,
            why: "Everything is ready: download it as PDF, Word, Markdown or ZIP." };

  const dims = [...(evaluation?.dimensions ?? [])].sort((a, b) => b.score - a.score);
  const best = dims[0];
  const worst = dims[dims.length - 1];
  const score = evaluation?.overall_score ?? null;

  return (
    <Card className="grid gap-5 lg:grid-cols-[auto_1fr_auto] lg:items-center">
      <div className="flex items-center gap-4">
        {score !== null ? (
          <RadialGauge value={score} size={104} stroke={9} label="Overall" />
        ) : (
          <div className="grid size-[104px] place-items-center rounded-full border border-dashed border-line text-center text-[12px] text-muted">
            {evaluation === undefined || project.analysis?.active_run_id ? "Scoring…" : "No score"}
          </div>
        )}
        {score !== null && (
          <div className="flex flex-col gap-0.5 lg:hidden">
            <p className="t-label text-muted">Overall</p>
            <p className="t-title text-ink">{scoreTone(score).label}</p>
          </div>
        )}
      </div>

      <div className="flex min-w-0 flex-col gap-3">
        <div>
          <p className="t-label text-muted">Where this idea stands</p>
          <p className="mt-1 text-[15px] leading-relaxed text-ink">
            {evaluation
              ? evaluation.summary || `Overall ${score}/100: ${scoreTone(score ?? 0).label.toLowerCase()}.`
              : live
                ? "The scores for market, competition, feasibility, business model, resources and execution appear here as soon as the evaluation is written."
                : "The evaluation scores market, competition, feasibility, business model, resources and execution with cited sources."}
          </p>
        </div>
        {best && worst && best !== worst && (
          <div className="grid gap-2 sm:grid-cols-2">
            <p className="flex items-start gap-2 rounded-lg bg-success-soft/60 px-3 py-2 text-[12.5px] text-ink">
              <TrendingUp className="mt-0.5 size-4 shrink-0 text-success" />
              <span>
                <span className="font-medium">Strongest:</span> {best.label} · {best.score}
              </span>
            </p>
            <p className="flex items-start gap-2 rounded-lg bg-warning-soft/60 px-3 py-2 text-[12.5px] text-ink">
              <TrendingDown className="mt-0.5 size-4 shrink-0 text-warning" />
              <span>
                <span className="font-medium">Work on:</span> {worst.label} · {worst.score}
              </span>
            </p>
          </div>
        )}
        <p className="text-[11.5px] leading-snug text-muted">{DISCLAIMER}</p>
      </div>

      <div className="flex flex-col gap-2 border-t border-line pt-4 lg:w-[260px] lg:border-l lg:border-t-0 lg:pl-5 lg:pt-0">
        <p className="t-label text-primary">Next step</p>
        <p className="text-[12.5px] leading-snug text-muted">{next.why}</p>
        <Link href={next.href} className={buttonStyles("primary", "md", "w-full")}>
          <next.icon className="size-4" /> {next.label}
        </Link>
      </div>
    </Card>
  );
}
