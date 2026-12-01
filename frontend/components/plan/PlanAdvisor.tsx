"use client";

import {
  ArrowRight,
  Check,
  FilePenLine,
  ListChecks,
  Loader2,
  Minus,
  Pencil,
  Plus,
  RefreshCw,
  Sparkles,
  Wand2,
  X,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import { ErrorNotice } from "@/components/states/ErrorNotice";
import { Badge } from "@/components/ui/badge";
import { Button, buttonStyles } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Textarea } from "@/components/ui/field";
import { api } from "@/lib/api";
import { PRIORITY_LABEL } from "@/lib/idea";
import type {
  Advice,
  AdviceDecision,
  AdviceKind,
  AdviceRecommendation,
  EvidenceRef,
  ProjectVersion,
} from "@/lib/types";
import { cn, formatRelative } from "@/lib/utils";

const KIND: Record<AdviceKind, { label: string; icon: ReactNode; tone: "success" | "info" | "danger" | "primary" }> = {
  add_requirement: { label: "Add requirement", icon: <Plus className="size-3" />, tone: "success" },
  update_requirement: { label: "Rewrite requirement", icon: <Pencil className="size-3" />, tone: "info" },
  remove_requirement: { label: "Remove requirement", icon: <Minus className="size-3" />, tone: "danger" },
  update_idea: { label: "Change the idea", icon: <Wand2 className="size-3" />, tone: "primary" },
};

const KB_LABEL: Record<string, string> = { A: "KB-A business", B: "KB-B technical", C: "Project" };

function sleep(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function Sources({ ids, evidence }: { ids: string[]; evidence: Map<string, EvidenceRef> }) {
  const items = ids.map((id) => evidence.get(id)).filter((e): e is EvidenceRef => !!e);
  if (items.length === 0) return null;
  return (
    <details className="group text-[11.5px]">
      <summary className="cursor-pointer list-none text-muted hover:text-ink">
        <span className="font-medium">Evidence:</span>{" "}
        {items.map((e) => (
          <span key={e.id} className="mr-1 rounded bg-primary-soft px-1 font-mono text-[10.5px] font-semibold text-primary">
            {e.id}
          </span>
        ))}
        <span className="text-muted/80 group-open:hidden">show</span>
      </summary>
      <ul className="mt-1.5 flex flex-col gap-1.5">
        {items.map((e) => (
          <li key={e.id} className="rounded-md border border-line bg-surface-soft/60 px-2.5 py-2">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="font-mono text-[10.5px] font-semibold text-primary">[{e.id}]</span>
              <Badge tone={e.kb === "A" ? "info" : e.kb === "B" ? "accent" : "primary"} className="px-1.5 py-0 text-[10px]">
                {KB_LABEL[e.kb] ?? e.kb}
              </Badge>
              {e.url ? (
                <a href={e.url} target="_blank" rel="noreferrer noopener" className="font-medium text-ink hover:text-primary">
                  {e.title || e.url}
                </a>
              ) : (
                <span className="font-medium text-ink">{e.title || "Uploaded document"}</span>
              )}
            </div>
            <p className="mt-1 line-clamp-3 leading-relaxed text-ink/75">{e.snippet}</p>
          </li>
        ))}
      </ul>
    </details>
  );
}

/**
 * Improve the plan from research and evaluation findings: an agent recommends concrete
 * changes to requirements and the idea (each with evidence) that the user accepts, edits or
 * dismisses; the user can also edit the idea and requirements by hand. Then downstream steps
 * (research, evaluation, blueprint) are re-run.
 */
export function PlanAdvisor({ projectId, compact = false }: { projectId: string; compact?: boolean }) {
  const router = useRouter();
  const [advice, setAdvice] = useState<Advice | null>(null);
  const [version, setVersion] = useState<ProjectVersion | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [applying, setApplying] = useState(false);
  const [decisions, setDecisions] = useState<Record<string, AdviceDecision | undefined>>({});
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [outcome, setOutcome] = useState<string | null>(null);
  const [nextSteps, setNextSteps] = useState(false);
  const [editingIdea, setEditingIdea] = useState(false);
  const [ideaText, setIdeaText] = useState("");
  const [ideaSummary, setIdeaSummary] = useState("");
  const [savingIdea, setSavingIdea] = useState(false);
  const [rerunning, setRerunning] = useState(false);

  const load = useCallback(async () => {
    try {
      const [data, project] = await Promise.all([api.advice(projectId), api.project(projectId)]);
      setAdvice(data);
      setVersion(project.version);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load recommendations.");
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  const evidence = useMemo(
    () => new Map((advice?.evidence ?? []).map((e) => [e.id, e])),
    [advice?.evidence],
  );
  const recs = advice?.recommendations ?? [];
  const open = recs.filter((r) => r.status === "open");
  const decided = recs.filter((r) => r.status !== "open");
  const chosen = Object.values(decisions).filter(Boolean).length;
  const ideaChosen = open.some((r) => r.kind === "update_idea" && decisions[r.id] && decisions[r.id] !== "dismissed");

  async function runAdvisor() {
    setRunning(true);
    setError(null);
    setOutcome(null);
    try {
      const run = await api.advise(projectId);
      if (run.status !== "succeeded") {
        // queued on the worker: wait for it here instead of leaving the page
        for (let i = 0; i < 100; i++) {
          await sleep(3000);
          const state = await api.run(run.run_id);
          if (state.status === "succeeded") break;
          if (state.status === "failed") throw new Error(state.error_message || "The plan advisor failed.");
        }
      }
      setDecisions({});
      setEdits({});
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "The plan advisor failed.");
    } finally {
      setRunning(false);
    }
  }

  function decide(rec: AdviceRecommendation, decision: AdviceDecision) {
    setDecisions((prev) => ({ ...prev, [rec.id]: prev[rec.id] === decision ? undefined : decision }));
    if (decision === "edited" && !edits[rec.id]) setEdits((prev) => ({ ...prev, [rec.id]: rec.text }));
  }

  async function apply() {
    if (!advice?.run_id) return;
    setApplying(true);
    setError(null);
    try {
      const payload = Object.entries(decisions)
        .filter((entry): entry is [string, AdviceDecision] => !!entry[1])
        .map(([id, decision]) => ({
          id,
          decision,
          ...(decision === "edited" ? { edited_text: edits[id] ?? "" } : {}),
        }));
      const result = await api.applyAdvice(projectId, advice.run_id, payload);
      const parts = [
        result.added && `added ${result.added} requirement${result.added === 1 ? "" : "s"}`,
        result.updated && `rewrote ${result.updated}`,
        result.removed && `removed ${result.removed}`,
      ].filter(Boolean);
      let message = parts.length ? `Done: ${parts.join(", ")}.` : "Your decisions were saved.";
      if (result.new_version_no) message += ` The idea changes are saved as version ${result.new_version_no}.`;
      if (result.skipped.length) message += ` ${result.skipped.join(" ")}`;
      setOutcome(message);
      setNextSteps(result.added + result.updated + result.removed + result.idea_changes > 0);
      setAdvice(result.advice);
      setDecisions({});
      setEdits({});
      const project = await api.project(projectId);
      setVersion(project.version);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not apply the recommendations.");
    } finally {
      setApplying(false);
    }
  }

  function openIdeaEditor() {
    setIdeaText(version?.idea_text ?? "");
    setIdeaSummary("");
    setEditingIdea((v) => !v);
  }

  async function saveIdea() {
    setSavingIdea(true);
    setError(null);
    try {
      const created = await api.createVersion(projectId, {
        idea_text: ideaText.trim(),
        change_summary: ideaSummary.trim() || "Edited the idea after research and evaluation",
        copy_requirements: true,
      });
      const run = await api.understand(projectId);
      if (run.status === "queued") {
        router.push(`/projects/${projectId}/run?run=${run.run_id}`);
        return;
      }
      setVersion(created.version);
      setEditingIdea(false);
      setOutcome(
        `Saved as version ${created.version?.version_no ?? ""} and read again. Requirements you wrote or edited were kept.`,
      );
      setNextSteps(true);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the idea.");
    } finally {
      setSavingIdea(false);
    }
  }

  async function reEvaluate() {
    setRerunning(true);
    setError(null);
    try {
      const run = await api.evaluate(projectId);
      if (run.status === "queued") {
        router.push(`/projects/${projectId}/run?run=${run.run_id}`);
        return;
      }
      // a full load, so the evaluation page shows the new result
      window.location.assign(`/projects/${projectId}/evaluation`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start the evaluation.");
      setRerunning(false);
    }
  }

  const ideaChanged = ideaText.trim() !== (version?.idea_text ?? "").trim() && ideaText.trim().length >= 20;

  return (
    <div className="flex flex-col gap-3">
      <Card className="flex flex-col gap-3">
        <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-start">
          <div className="min-w-0">
            <h3 className={cn("flex items-center gap-1.5 text-ink", compact ? "t-sub" : "t-title")}>
              <Sparkles className="size-4 text-primary" /> Improve your plan
            </h3>
            <p className="mt-0.5 max-w-3xl text-[12.5px] leading-relaxed text-muted">
              The plan advisor reads your research (including the business benchmarks in the knowledge
              base), the latest evaluation and your requirements, then recommends concrete changes with
              the evidence behind them. Accept, edit or dismiss each one, or change things yourself.
            </p>
          </div>
          <div className="flex shrink-0 flex-wrap gap-2">
            <Button onClick={runAdvisor} disabled={running || applying} size="md">
              {running ? <Loader2 className="size-4 animate-spin" /> : advice?.run_id ? <RefreshCw className="size-4" /> : <Sparkles className="size-4" />}
              {running ? "Reading the evidence…" : advice?.run_id ? "New recommendations" : "Get recommendations"}
            </Button>
          </div>
        </div>
        <div className="flex flex-wrap gap-2 border-t border-line pt-3">
          <span className="self-center text-[12px] text-muted">Change it yourself:</span>
          <Link href={`/projects/${projectId}/understand`} className={buttonStyles("secondary", "sm")}>
            <ListChecks className="size-3.5" /> Edit requirements
          </Link>
          <Button variant="secondary" size="sm" onClick={openIdeaEditor}>
            <FilePenLine className="size-3.5" /> {editingIdea ? "Close idea editor" : "Edit the idea"}
          </Button>
        </div>
      </Card>

      {error && <ErrorNotice message={error} />}

      {editingIdea && (
        <Card className="flex flex-col gap-3 border-primary/30">
          <div>
            <h4 className="t-sub text-ink">Edit the idea</h4>
            <p className="mt-0.5 text-[12px] text-muted">
              Saving creates version {(version?.version_no ?? 0) + 1}. It is read again, and the
              requirements you wrote or edited are kept.
            </p>
          </div>
          <Textarea rows={8} value={ideaText} onChange={(e) => setIdeaText(e.target.value)} aria-label="Idea text" />
          <Input
            value={ideaSummary}
            onChange={(e) => setIdeaSummary(e.target.value)}
            placeholder="What changed (optional), e.g. Narrowed to exam prep for first-year students"
            aria-label="What changed"
            className="h-10 text-[13px]"
            maxLength={1000}
          />
          <div className="flex gap-2">
            <Button size="sm" onClick={saveIdea} disabled={savingIdea || !ideaChanged}>
              {savingIdea ? <Loader2 className="size-3.5 animate-spin" /> : <Check className="size-3.5" />}
              Save as version {(version?.version_no ?? 0) + 1}
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setEditingIdea(false)}>
              Cancel
            </Button>
          </div>
        </Card>
      )}

      {outcome && (
        <div role="status" className="flex flex-col gap-2 rounded-lg border border-success/25 bg-success-soft/50 px-4 py-3 text-[13px] text-success">
          <p>{outcome}</p>
          {nextSteps && (
            <div className="flex flex-wrap items-center gap-2 text-ink">
              <span className="text-[12px] text-muted">Next, re-run what depends on the plan:</span>
              <Button size="sm" onClick={reEvaluate} disabled={rerunning}>
                {rerunning ? <Loader2 className="size-3.5 animate-spin" /> : <RefreshCw className="size-3.5" />}
                Re-run evaluation
              </Button>
              <Link href={`/projects/${projectId}/research`} className={buttonStyles("secondary", "sm")}>
                Research again
              </Link>
              <Link href={`/projects/${projectId}/blueprint`} className={buttonStyles("ghost", "sm")}>
                Blueprint <ArrowRight className="size-3.5" />
              </Link>
            </div>
          )}
        </div>
      )}

      {advice?.run_id && (
        <>
          {advice.is_current === false && (
            <p className="rounded-lg border border-warning/25 bg-warning-soft/50 px-3 py-2 text-[12.5px] text-ink/85">
              These recommendations were made for version {advice.version_no}; you are now on version{" "}
              {advice.current_version_no}. Requirement changes that point at the old version are skipped.
              Use New recommendations to get advice for the current version.
            </p>
          )}
          {(advice.summary || advice.evidence_total !== undefined) && (
            <Card className="flex flex-col gap-1.5 bg-surface-soft/40">
              {advice.summary && <p className="text-[13px] leading-relaxed text-ink">{advice.summary}</p>}
              <p className="text-[11.5px] text-muted">
                Based on {advice.evidence_total ?? 0} evidence passages
                {advice.business_evidence ? `, ${advice.business_evidence} of them business benchmarks` : ""}
                {advice.evaluation_id ? " and the latest evaluation" : ", without an evaluation yet"}
                {advice.created_at ? ` · ${formatRelative(advice.created_at)}` : ""}
              </p>
            </Card>
          )}

          {open.length === 0 && decided.length > 0 && (
            <p className="text-[12.5px] text-muted">
              Every recommendation has been decided. Ask for new recommendations after you re-run research
              or the evaluation.
            </p>
          )}

          <ul className="flex flex-col gap-2.5">
            {open.map((rec) => {
              const decision = decisions[rec.id];
              const kind = KIND[rec.kind];
              return (
                <li
                  key={rec.id}
                  className={cn(
                    "if-card flex flex-col gap-2.5 p-4 transition-colors",
                    decision === "accepted" && "border-success/50",
                    decision === "edited" && "border-info/50",
                    decision === "dismissed" && "opacity-60",
                  )}
                >
                  <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-start">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Badge tone={kind.tone} className="px-2 py-[1px] text-[11px]">
                          {kind.icon} {kind.label}
                        </Badge>
                        {rec.dimension_label && (
                          <Badge tone="neutral" className="px-2 py-[1px] text-[11px]">
                            helps {rec.dimension_label.toLowerCase()}
                          </Badge>
                        )}
                      </div>
                      <h4 className="mt-1.5 t-sub text-ink">{rec.title}</h4>
                      {rec.rationale && (
                        <p className="mt-0.5 text-[12.5px] leading-relaxed text-muted">{rec.rationale}</p>
                      )}
                    </div>
                    <div className="flex shrink-0 gap-1.5">
                      <Button size="sm" variant={decision === "accepted" ? "primary" : "secondary"} onClick={() => decide(rec, "accepted")}>
                        <Check className="size-3.5" /> Accept
                      </Button>
                      {rec.kind !== "remove_requirement" && (
                        <Button size="sm" variant={decision === "edited" ? "primary" : "secondary"} onClick={() => decide(rec, "edited")}>
                          <Pencil className="size-3.5" /> Edit
                        </Button>
                      )}
                      <Button size="sm" variant={decision === "dismissed" ? "danger" : "ghost"} onClick={() => decide(rec, "dismissed")}>
                        <X className="size-3.5" /> Dismiss
                      </Button>
                    </div>
                  </div>

                  {rec.target_text && (
                    <p className={cn("rounded-lg border border-line px-3 py-2 text-[12.5px] leading-relaxed", rec.kind === "remove_requirement" ? "text-ink/80 line-through decoration-danger/50" : "text-muted")}>
                      <span className="font-medium not-italic text-ink/70">Now: </span>
                      {rec.target_text}
                    </p>
                  )}
                  {decision === "edited" ? (
                    <Textarea
                      rows={3}
                      value={edits[rec.id] ?? ""}
                      onChange={(e) => setEdits((prev) => ({ ...prev, [rec.id]: e.target.value }))}
                      aria-label={`Edit: ${rec.title}`}
                    />
                  ) : (
                    rec.text && (
                      <p className="rounded-lg bg-surface-soft px-3 py-2 text-[12.5px] leading-relaxed text-ink/90">
                        <span className="font-medium">{rec.kind === "update_idea" ? "Change: " : rec.kind === "add_requirement" ? "New: " : "Becomes: "}</span>
                        {rec.text}
                        {rec.kind === "add_requirement" && (
                          <span className="text-muted"> ({rec.req_type.replace("_", "-")}, {PRIORITY_LABEL[rec.priority] ?? rec.priority})</span>
                        )}
                      </p>
                    )
                  )}
                  {rec.expected_effect && (
                    <p className="text-[11.5px] text-muted">Expected effect: {rec.expected_effect}</p>
                  )}
                  <Sources ids={rec.evidence_ids} evidence={evidence} />
                </li>
              );
            })}
          </ul>

          {open.length > 0 && (
            <div className="sticky bottom-20 z-20 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-surface px-4 py-3 shadow-e1 lg:bottom-4">
              <p className="text-[12px] text-muted">
                {chosen} of {open.length} decided.
                {ideaChosen
                  ? " Idea changes are written into a new version, which is read again."
                  : " Requirement changes apply to the current version right away."}
              </p>
              <Button onClick={apply} disabled={applying || chosen === 0}>
                {applying ? <Loader2 className="size-4 animate-spin" /> : <Check className="size-4" />}
                {applying ? "Applying…" : "Apply decisions"}
              </Button>
            </div>
          )}

          {decided.length > 0 && (
            <details className="text-[12px] text-muted">
              <summary className="cursor-pointer hover:text-ink">
                {decided.length} decided recommendation{decided.length === 1 ? "" : "s"}
              </summary>
              <ul className="mt-2 flex flex-col gap-1">
                {decided.map((rec) => (
                  <li key={rec.id} className="flex items-center gap-2">
                    <Badge tone={rec.status === "dismissed" || rec.status === "skipped" ? "neutral" : "success"} className="px-1.5 py-0 text-[10.5px]">
                      {rec.status}
                    </Badge>
                    <span className="text-ink/80">{rec.title}</span>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </>
      )}
    </div>
  );
}
