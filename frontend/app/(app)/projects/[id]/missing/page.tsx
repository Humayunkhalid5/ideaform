"use client";

import {
  AlertTriangle,
  ArrowUpRight,
  BookOpenCheck,
  Check,
  CircleHelp,
  Lightbulb,
  Loader2,
  SearchX,
  ShieldAlert,
} from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState, type ReactNode } from "react";

import { useProject, useWhenAnalysisFinishes } from "@/components/project/ProjectContext";
import { ErrorNotice } from "@/components/states/ErrorNotice";
import { Badge } from "@/components/ui/badge";
import { BalancedColumns } from "@/components/ui/balanced-columns";
import { Card } from "@/components/ui/card";
import { PageHeader, SectionTitle } from "@/components/ui/page-header";
import { PageSkeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { PRIORITY_LABEL, readStructured } from "@/lib/idea";
import type { Coverage, Evaluation, Level, ProjectDetail, ResearchSummary } from "@/lib/types";

const SEVERITY_RANK: Record<Level, number> = { high: 0, medium: 1, low: 2 };
const SEVERITY_TONE: Record<Level, "danger" | "warning" | "neutral"> = {
  high: "danger",
  medium: "warning",
  low: "neutral",
};

function Stat({ label, value, hint }: { label: string; value: ReactNode; hint: string }) {
  return (
    <Card className="flex h-full flex-col gap-1">
      <p className="t-label text-muted">{label}</p>
      <p className="font-mono text-[22px] font-semibold tabular text-ink">{value}</p>
      <p className="text-[12px] leading-snug text-muted">{hint}</p>
    </Card>
  );
}

function Nothing({ children }: { children: ReactNode }) {
  return (
    <Card className="flex items-center gap-2 text-[13px] text-muted">
      <Check className="size-4 shrink-0 text-success" /> {children}
    </Card>
  );
}

function Section({
  icon,
  title,
  description,
  children,
}: {
  icon: ReactNode;
  title: string;
  description: string;
  children: ReactNode;
}) {
  return (
    <section aria-label={title} className="flex flex-col gap-3">
      <SectionTitle icon={icon} title={title} description={description} />
      {children}
    </section>
  );
}

/**
 * Technical users only: everything the project still lacks in one worklist. Gaps come from the
 * text analysis (NLP extraction), unsupported requirements and open questions from the
 * knowledge (RAG), problems and improvements from the evaluation.
 */
export default function MissingInformationPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const router = useRouter();
  const ctx = useProject();

  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [evaluation, setEvaluation] = useState<Evaluation | null>(null);
  const [research, setResearch] = useState<ResearchSummary | null>(null);
  const [coverage, setCoverage] = useState<Coverage | null>(null);
  const [coverageFailed, setCoverageFailed] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const data = await api.project(id);
      setProject(data);
      const [evals, runs] = await Promise.allSettled([api.evaluations(id), api.projectRuns(id, "research")]);
      if (evals.status === "fulfilled") {
        const current = data.version?.version_no;
        setEvaluation(evals.value.find((e) => e.version_no === current) ?? null);
      }
      if (runs.status === "fulfilled") {
        const done = runs.value.find((r) => r.status === "succeeded");
        setResearch((done?.output ?? null) as ResearchSummary | null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load this project.");
    }
    // searching the knowledge per requirement is the slow part: it fills in on its own
    api
      .coverage(id)
      .then((c) => {
        setCoverage(c);
        setCoverageFailed(false);
      })
      .catch(() => setCoverageFailed(true));
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);
  useWhenAnalysisFinishes(load);

  // a non-technical founder never gets this worklist: IdeaForm closes the gaps itself
  useEffect(() => {
    if (ctx.project && ctx.guided) router.replace(`/projects/${id}`);
  }, [ctx.project, ctx.guided, id, router]);

  // never show this worklist to a non-technical founder, not even for a moment while redirecting
  if (ctx.guided) return <PageSkeleton cards={4} />;

  if (!project) {
    return error ? <ErrorNotice message={error} onRetry={load} /> : <PageSkeleton cards={4} />;
  }

  const structured = readStructured(project.version?.structured_idea);
  const gaps = structured?.missing_information ?? [];
  const suggestions = (structured?.requirement_suggestions ?? []).filter((s) => s.status === "open");
  const suggestionFor = (gap: string) =>
    suggestions.find((s) => (s.addresses ?? "").trim().toLowerCase() === gap.trim().toLowerCase());
  const clarifying = structured?.clarity?.vague ? structured.clarity.questions ?? [] : [];
  const fromResearch = project.requirements.filter((r) => r.source === "research" && !r.confirmed);

  const unsupported = coverage?.rows.filter((r) => !r.covered) ?? [];
  const unanswered = research?.unanswered_questions ?? [];

  const risks = [...(evaluation?.risks ?? [])].sort(
    (a, b) => SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity],
  );
  const weak = (evaluation?.dimensions ?? []).filter((d) => d.confidence === "low" || d.score < 50);
  const assumptions = evaluation?.critique?.hidden_assumptions ?? [];
  const improvements = evaluation?.improvements ?? [];
  const problems = risks.length + weak.length + assumptions.length;

  return (
    <div className="flex flex-col gap-8">
      {error && <ErrorNotice message={error} onRetry={load} />}

      <PageHeader
        eyebrow="Missing information"
        title="What this project still needs"
        meta={`v${project.version?.version_no ?? 1}`}
        description="Gaps the text analysis found in your idea, requirements the knowledge does not back yet, and the problems and improvements from the evaluation. Close them to strengthen the next version."
        actions={
          <Link
            href={`/projects/${id}/understand`}
            className="inline-flex items-center gap-1 text-[13px] font-medium text-primary hover:underline"
          >
            Edit requirements <ArrowUpRight className="size-3.5" />
          </Link>
        }
      />

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Gaps in the idea" value={gaps.length + clarifying.length} hint="From the text analysis" />
        <Stat
          label="Without evidence"
          value={coverage ? `${unsupported.length}/${coverage.checked}` : "…"}
          hint="Key requirements the knowledge does not support"
        />
        <Stat label="Problems" value={evaluation ? problems : "—"} hint={evaluation ? "Risks, weak scores, assumptions" : "From the evaluation"} />
        <Stat
          label="Improvements"
          value={suggestions.length + improvements.length + fromResearch.length}
          hint="Suggested requirements and changes"
        />
      </div>

      <Section
        icon={<AlertTriangle className="size-5 text-warning" />}
        title="Gaps in your idea"
        description="What the text analysis could not find in your description. Each one is an assumption the analysis has to make until you answer it."
      >
        {gaps.length === 0 && clarifying.length === 0 ? (
          <Nothing>Your description answers everything the analysis looks for.</Nothing>
        ) : (
          <BalancedColumns from="md" gap="gap-4">
            {gaps.map((gap) => {
              const suggestion = suggestionFor(gap);
              return (
                <div key={gap} className="if-card flex flex-col gap-3 p-5">
                  <p className="flex items-start gap-2 text-[13.5px] leading-snug text-ink">
                    <span className="mt-1.5 size-1.5 shrink-0 rounded-full bg-warning" aria-hidden="true" />
                    {gap}
                  </p>
                  {suggestion && (
                    <p className="border-l-2 border-info pl-3 text-[12.5px] leading-relaxed text-muted">
                      <span className="font-medium text-ink">Suggested requirement: </span>
                      {suggestion.description}
                    </p>
                  )}
                  <Link
                    href={`/projects/${id}/understand`}
                    className="mt-auto inline-flex w-fit items-center gap-1 text-[12.5px] font-medium text-primary hover:underline"
                  >
                    Answer it <ArrowUpRight className="size-3.5" />
                  </Link>
                </div>
              );
            })}
            {clarifying.length > 0 && (
              <div className="if-card flex flex-col gap-3 p-5">
                <p className="flex items-center gap-2 t-sub text-ink">
                  <CircleHelp className="size-4 text-info" /> Questions that would make the idea specific
                </p>
                <ul className="grid gap-2 md:grid-cols-2">
                  {clarifying.map((q) => (
                    <li key={q} className="text-[12.5px] leading-snug text-muted">
                      {q}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </BalancedColumns>
        )}
      </Section>

      <Section
        icon={<SearchX className="size-5 text-accent" />}
        title="Requirements without evidence"
        description="Your most important requirements, each searched in the shared knowledge and this project's sources. These have no excerpt that supports them yet, so their scores rest on assumptions."
      >
        {!coverage ? (
          coverageFailed ? (
            <Card className="text-[13px] text-muted">The knowledge could not be searched right now.</Card>
          ) : (
            <Card className="flex items-center gap-2 text-[13px] text-muted">
              <Loader2 className="size-4 animate-spin" /> Searching the knowledge for each requirement…
            </Card>
          )
        ) : coverage.checked === 0 ? (
          <Card className="text-[13px] text-muted">There are no requirements to check yet.</Card>
        ) : unsupported.length === 0 ? (
          <Nothing>All {coverage.checked} key requirements are backed by at least one excerpt.</Nothing>
        ) : (
          <BalancedColumns from="md" gap="gap-4">
            {unsupported.map((row) => (
              <div key={row.description} className="if-card flex flex-col gap-2.5 p-5">
                <p className="text-[13.5px] leading-snug text-ink">{row.description}</p>
                <div className="flex flex-wrap items-center gap-1.5">
                  {row.priority && (
                    <Badge tone={row.priority === "must" ? "primary" : "neutral"}>{PRIORITY_LABEL[row.priority]}</Badge>
                  )}
                  <Badge tone="warning">No supporting excerpt</Badge>
                </div>
              </div>
            ))}
          </BalancedColumns>
        )}
        {coverage && coverage.total > coverage.checked && (
          <p className="text-[12px] text-muted">
            Checked the {coverage.checked} most important of {coverage.total} requirements.
          </p>
        )}

        {unanswered.length > 0 && (
          <Card className="flex flex-col gap-3">
            <p className="flex items-center gap-2 t-sub text-ink">
              <BookOpenCheck className="size-4 text-accent" /> Questions the research could not answer
            </p>
            <ul className="flex flex-col gap-2">
              {unanswered.map((q) => (
                <li key={q} className="flex items-start gap-2 text-[12.5px] leading-snug text-muted">
                  <span className="mt-1.5 size-1.5 shrink-0 rounded-full bg-accent" aria-hidden="true" />
                  {q}
                </li>
              ))}
            </ul>
            <Link
              href={`/projects/${id}/research`}
              className="inline-flex w-fit items-center gap-1 text-[12.5px] font-medium text-primary hover:underline"
            >
              Add a source or document <ArrowUpRight className="size-3.5" />
            </Link>
          </Card>
        )}
      </Section>

      <Section
        icon={<ShieldAlert className="size-5 text-danger" />}
        title="Problems"
        description="Risks, weak or uncertain scores and hidden assumptions the evaluation found, most severe first."
      >
        {!evaluation ? (
          <Card className="text-[13px] text-muted">
            {ctx.working
              ? "Problems appear here as soon as the evaluation is written."
              : "Problems come from the evaluation. The analysis action in the header evaluates this version."}
          </Card>
        ) : problems === 0 ? (
          <Nothing>The evaluation found no open problems.</Nothing>
        ) : (
          <div className="flex flex-col gap-4">
            {risks.length > 0 && (
              <BalancedColumns from="md" gap="gap-4">
                {risks.map((risk) => (
                  <div key={risk.id} className="if-card flex flex-col gap-2.5 p-5">
                    <div className="flex items-start justify-between gap-3">
                      <p className="t-sub leading-snug text-ink">{risk.title}</p>
                      <Badge tone={SEVERITY_TONE[risk.severity]}>{risk.severity} severity</Badge>
                    </div>
                    <p className="text-[12.5px] leading-relaxed text-muted">{risk.description}</p>
                    {risk.mitigation && (
                      <p className="border-l-2 border-success pl-3 text-[12.5px] leading-relaxed text-ink/90">
                        <span className="font-medium">Mitigation: </span>
                        {risk.mitigation}
                      </p>
                    )}
                  </div>
                ))}
              </BalancedColumns>
            )}
            {(weak.length > 0 || assumptions.length > 0) && (
              <BalancedColumns from="md" gap="gap-4">
                {weak.length > 0 && (
                  <Card className="flex flex-col gap-3">
                    <p className="t-sub text-ink">Weak or uncertain scores</p>
                    <ul className="flex flex-col divide-y divide-line">
                      {weak.map((d) => (
                        <li key={d.dimension} className="flex flex-col gap-1 py-2.5 first:pt-0 last:pb-0">
                          <p className="flex items-center justify-between gap-2 text-[13px] text-ink">
                            {d.label}
                            <span className="font-mono text-[12px] tabular text-muted">
                              {d.score}/100{d.confidence === "low" ? " · low confidence" : ""}
                            </span>
                          </p>
                          {d.recommendations[0] && (
                            <p className="text-[12px] leading-snug text-muted">{d.recommendations[0]}</p>
                          )}
                        </li>
                      ))}
                    </ul>
                  </Card>
                )}
                {assumptions.length > 0 && (
                  <Card className="flex flex-col gap-3">
                    <p className="t-sub text-ink">Hidden assumptions</p>
                    <ul className="flex flex-col gap-2">
                      {assumptions.map((a) => (
                        <li key={a} className="flex items-start gap-2 text-[12.5px] leading-snug text-muted">
                          <span className="mt-1.5 size-1.5 shrink-0 rounded-full bg-warning" aria-hidden="true" />
                          {a}
                        </li>
                      ))}
                    </ul>
                  </Card>
                )}
              </BalancedColumns>
            )}
          </div>
        )}
      </Section>

      <Section
        icon={<Lightbulb className="size-5 text-primary" />}
        title="Suggested improvements"
        description="Requirements suggested from the gaps and the research, and the changes the evaluation recommends for the next version."
      >
        {suggestions.length + improvements.length + fromResearch.length === 0 ? (
          <Nothing>No open suggestions for this version.</Nothing>
        ) : (
          <BalancedColumns from="md" gap="gap-4">
            {improvements.map((item) => (
              <div key={item.id} className="if-card flex flex-col gap-2.5 p-5">
                <div className="flex flex-wrap items-center gap-1.5">
                  <Badge tone="info">Evaluation</Badge>
                  {item.dimension_label && <Badge tone="neutral">{item.dimension_label}</Badge>}
                </div>
                <p className="t-sub leading-snug text-ink">{item.title}</p>
                <p className="text-[12.5px] leading-relaxed text-muted">{item.rationale}</p>
                <Link
                  href={`/projects/${id}/evaluation`}
                  className="mt-auto inline-flex w-fit items-center gap-1 text-[12.5px] font-medium text-primary hover:underline"
                >
                  Review the plan <ArrowUpRight className="size-3.5" />
                </Link>
              </div>
            ))}
            {suggestions.map((item) => (
              <div key={item.id} className="if-card flex flex-col gap-2.5 p-5">
                <div className="flex flex-wrap items-center gap-1.5">
                  <Badge tone="warning">From a gap</Badge>
                  <Badge tone={item.priority === "must" ? "primary" : "neutral"}>{PRIORITY_LABEL[item.priority]}</Badge>
                </div>
                <p className="text-[13.5px] leading-snug text-ink">{item.description}</p>
                {item.rationale && <p className="text-[12.5px] leading-relaxed text-muted">{item.rationale}</p>}
                <Link
                  href={`/projects/${id}/understand`}
                  className="mt-auto inline-flex w-fit items-center gap-1 text-[12.5px] font-medium text-primary hover:underline"
                >
                  Add it <ArrowUpRight className="size-3.5" />
                </Link>
              </div>
            ))}
            {fromResearch.map((item) => (
              <div key={item.id} className="if-card flex flex-col gap-2.5 p-5">
                <div className="flex flex-wrap items-center gap-1.5">
                  <Badge tone="accent">From research</Badge>
                </div>
                <p className="text-[13.5px] leading-snug text-ink">{item.description}</p>
                {item.rationale && <p className="text-[12.5px] leading-relaxed text-muted">{item.rationale}</p>}
                <Link
                  href={`/projects/${id}/understand`}
                  className="mt-auto inline-flex w-fit items-center gap-1 text-[12.5px] font-medium text-primary hover:underline"
                >
                  Review it <ArrowUpRight className="size-3.5" />
                </Link>
              </div>
            ))}
          </BalancedColumns>
        )}
      </Section>
    </div>
  );
}
