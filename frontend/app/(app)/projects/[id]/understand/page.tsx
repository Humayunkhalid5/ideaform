"use client";

import {
  AlertTriangle,
  ArrowRight,
  RotateCw,
  BookOpenCheck,
  ExternalLink,
  Pencil,
  X,
  Check,
  CheckCheck,
  Loader2,
  MapPin,
  Sparkles,
  UserPen,
  UserRound,
  Wand2,
  Wrench,
} from "lucide-react";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";

import { useProject, useWhenAnalysisFinishes } from "@/components/project/ProjectContext";
import { ErrorNotice } from "@/components/states/ErrorNotice";
import { ClarifyCard } from "@/components/understand/ClarifyCard";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Textarea } from "@/components/ui/field";
import { PageSkeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { PRIORITY_LABEL, readStructured, REQUIREMENT_GROUPS } from "@/lib/idea";
import type { Expertise, ProjectDetail, Requirement } from "@/lib/types";
import { cn } from "@/lib/utils";

/** A research suggestion waits for a technical user: not part of the spec until accepted. */
function isPending(item: Requirement): boolean {
  return item.source === "research" && !item.confirmed;
}

function EvidenceLine({ evidence }: { evidence: NonNullable<Requirement["evidence"]>[number] }) {
  return (
    <p className="rounded-lg bg-surface-soft px-3 py-2 text-[12px] leading-relaxed text-muted">
      <span className="text-ink/90">“{evidence.excerpt}”</span>
      {evidence.url ? (
        <a
          href={evidence.url}
          target="_blank"
          rel="noopener noreferrer"
          className="ml-1.5 inline-flex items-center gap-0.5 text-primary hover:underline"
        >
          {evidence.title || "source"} <ExternalLink className="size-3" />
        </a>
      ) : evidence.title ? (
        <span className="ml-1.5">— {evidence.title}</span>
      ) : null}
    </p>
  );
}

function ResearchSuggestions({
  items,
  busyId,
  onAccept,
  onEdit,
  onDismiss,
}: {
  items: Requirement[];
  busyId: string | null;
  onAccept: (r: Requirement) => void;
  onEdit: (r: Requirement, text: string) => void;
  onDismiss: (r: Requirement) => void;
}) {
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  return (
    <Card className="flex flex-col gap-4 border-accent/30">
      <div className="flex flex-col gap-1">
        <p className="t-label flex items-center gap-1.5 text-accent">
          <BookOpenCheck className="size-3.5" /> Suggested from research
        </p>
        <h3 className="t-title text-ink">
          {items.length} requirement{items.length === 1 ? "" : "s"} the evidence says you are missing
        </h3>
        <p className="max-w-3xl text-[12.5px] leading-relaxed text-muted">
          Each one comes from a passage in your research sources. Add it as it is, edit it first, or
          dismiss it. Nothing here is part of the specification until you add it.
        </p>
      </div>
      <ul className="grid gap-3 lg:grid-cols-2">
        {items.map((item) => (
          <li key={item.id} className="flex flex-col gap-2.5 rounded-xl border border-line bg-surface p-3.5">
            {editing === item.id ? (
              <Textarea
                rows={3}
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                aria-label="Edit the suggested requirement"
              />
            ) : (
              <p className="text-[13.5px] leading-snug text-ink">{item.description}</p>
            )}
            <div className="flex flex-wrap items-center gap-1.5">
              {item.priority && (
                <Badge tone={item.priority === "must" ? "primary" : "neutral"}>{PRIORITY_LABEL[item.priority]}</Badge>
              )}
              <Badge tone="neutral">{item.req_type.replace("_", "-")}</Badge>
            </div>
            {item.rationale && <p className="text-[12px] leading-snug text-muted">{item.rationale}</p>}
            {item.evidence?.[0] && <EvidenceLine evidence={item.evidence[0]} />}
            <div className="mt-auto flex flex-wrap gap-1.5 pt-1">
              {editing === item.id ? (
                <>
                  <Button size="sm" disabled={busyId === item.id || draft.trim().length < 3}
                    onClick={() => { onEdit(item, draft); setEditing(null); }}>
                    <Check className="size-3.5" /> Add edited
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => setEditing(null)}>Cancel</Button>
                </>
              ) : (
                <>
                  <Button size="sm" disabled={busyId === item.id} onClick={() => onAccept(item)}>
                    {busyId === item.id ? <Loader2 className="size-3.5 animate-spin" /> : <Check className="size-3.5" />}
                    Add to requirements
                  </Button>
                  <Button size="sm" variant="secondary" onClick={() => { setEditing(item.id); setDraft(item.description); }}>
                    <Pencil className="size-3.5" /> Edit
                  </Button>
                  <Button size="sm" variant="ghost" disabled={busyId === item.id} onClick={() => onDismiss(item)}>
                    <X className="size-3.5" /> Dismiss
                  </Button>
                </>
              )}
            </div>
          </li>
        ))}
      </ul>
    </Card>
  );
}

export default function UnderstandPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const router = useRouter();
  const ctx = useProject();

  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [requirements, setRequirements] = useState<Requirement[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [savingId, setSavingId] = useState<string | null>(null);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [rerunning, setRerunning] = useState(false);
  const [regenerating, setRegenerating] = useState(false);
  const [switching, setSwitching] = useState(false);
  const [place, setPlace] = useState("");
  const [editingPlace, setEditingPlace] = useState(false);
  const [savingPlace, setSavingPlace] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      const data = await api.project(id);
      setProject(data);
      setRequirements(data.requirements);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load this project.");
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);
  useWhenAnalysisFinishes(load);  // the page fills in by itself when the analysis ends

  const structured = readStructured(project?.version?.structured_idea);
  const suggestions = requirements.filter(isPending);
  // non-technical: IdeaForm decided every row, so there is nothing to confirm
  const guided = project?.expertise === "non_technical";
  const autoDone = Boolean(structured?.clarity?.auto_completed);
  const confirmed = requirements.filter((item) => item.confirmed).length;

  const grouped = useMemo(
    () =>
      REQUIREMENT_GROUPS.map((group) => ({
        ...group,
        items: requirements.filter((item) => item.req_type === group.type && !isPending(item)),
      })),
    [requirements],
  );

  async function toggle(requirement: Requirement) {
    const next = !requirement.confirmed;
    setSavingId(requirement.id);
    setRequirements((list) =>
      list.map((item) => (item.id === requirement.id ? { ...item, confirmed: next } : item)),
    );
    try {
      const updated = await api.updateRequirements(id, [
        { id: requirement.id, confirmed: next },
      ]);
      setRequirements(updated);
    } catch (err) {
      setRequirements((list) =>
        list.map((item) =>
          item.id === requirement.id ? { ...item, confirmed: requirement.confirmed } : item,
        ),
      );
      setError(err instanceof Error ? err.message : "Could not save that change.");
    } finally {
      setSavingId(null);
    }
    ctx.refresh();  // the layout learns the spec changed and applies it
  }

  async function confirmAll() {
    const pending = requirements.filter((item) => !item.confirmed);
    if (pending.length === 0) return;
    setBulkBusy(true);
    try {
      const updated = await api.updateRequirements(
        id,
        pending.map((item) => ({ id: item.id, confirmed: true })),
      );
      setRequirements(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not confirm requirements.");
    } finally {
      setBulkBusy(false);
    }
    ctx.refresh();  // the layout learns the spec changed and applies it
  }

  async function rerun() {
    setRerunning(true);
    setError(null);
    try {
      const run = await api.understand(id);
      if (run.status === "queued") {
        router.push(`/projects/${id}/run?run=${run.run_id}`);
        return;
      }
      await load();
      ctx.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start extraction.");
    } finally {
      setRerunning(false);
    }
  }

  async function regenerate() {
    setRegenerating(true);
    setError(null);
    try {
      const run = await api.regenerateRequirements(id);
      if (run.status === "queued") {
        router.push(`/projects/${id}/run?run=${run.run_id}`);
        return;
      }
      await load();
      ctx.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not regenerate requirements.");
    } finally {
      setRegenerating(false);
    }
  }

  async function switchMode(next: Expertise) {
    setSwitching(true);
    setError(null);
    try {
      const updated = await api.updateProject(id, { expertise: next });
      setProject((current) => (current ? { ...current, expertise: updated.expertise } : current));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not change the working mode.");
    } finally {
      setSwitching(false);
    }
    ctx.refresh();  // the layout learns the spec changed and applies it
  }

  async function accept(requirement: Requirement, text?: string) {
    setSavingId(requirement.id);
    setError(null);
    try {
      const patch = text?.trim()
        ? { id: requirement.id, confirmed: true, description: text.trim() }
        : { id: requirement.id, confirmed: true };
      setRequirements(await api.updateRequirements(id, [patch]));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add that requirement.");
    } finally {
      setSavingId(null);
    }
    ctx.refresh();  // the layout learns the spec changed and applies it
  }

  async function dismiss(requirement: Requirement) {
    setSavingId(requirement.id);
    setError(null);
    try {
      await api.deleteRequirement(id, requirement.id);
      setRequirements((list) => list.filter((item) => item.id !== requirement.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not dismiss that suggestion.");
    } finally {
      setSavingId(null);
    }
    ctx.refresh();  // the layout learns the spec changed and applies it
  }

  async function saveLocation() {
    const value = place.trim();
    setSavingPlace(true);
    setError(null);
    try {
      const updated = await api.updateProject(id, { location: value });
      setProject((current) => (current ? { ...current, location: updated.location } : current));
      setEditingPlace(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the location.");
    } finally {
      setSavingPlace(false);
    }
    ctx.refresh();  // the layout learns the spec changed and applies it
  }

  const busy = rerunning || regenerating || switching;

  if (!project) {
    return error ? <ErrorNotice message={error} onRetry={load} /> : <PageSkeleton cards={2} />;
  }

  return (
    <div className="flex flex-col gap-4">
      {error && <ErrorNotice message={error} onRetry={load} />}

      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-end">
        <div>
          <p className="t-label text-primary">{guided ? "Specification" : "Extracted requirements"}</p>
          <h2 className="t-section mt-0.5 text-ink">
            {guided ? "IdeaForm completed your specification" : "Here is how IdeaForm understood your idea"}
          </h2>
          <p className="t-body mt-0.5 text-muted">
            {guided
              ? autoDone
                ? "You described the idea; IdeaForm decided everything else, from the core journeys to security and privacy. Nothing needs your confirmation."
                : "Rebuild the specification and IdeaForm will decide every requirement for you."
              : "Everything below comes from your own words. Confirm what is true before the analysis builds on it."}
          </p>
        </div>
        <div className={cn("flex items-center gap-2", guided && "hidden")}>
          <span className="rounded-full bg-surface px-3 py-1.5 font-mono text-[12px] tabular text-muted shadow-sm">
            {confirmed}/{requirements.length} confirmed
          </span>
          <Button
            variant="secondary"
            size="md"
            onClick={confirmAll}
            disabled={bulkBusy || confirmed === requirements.length}
          >
            {bulkBusy ? <Loader2 className="size-3.5 animate-spin" /> : <CheckCheck className="size-3.5" />}
            Confirm all
          </Button>
        </div>
      </div>

      <div className="flex flex-col gap-5">
        <aside aria-label="Specification summary" className="grid items-start gap-4 md:grid-cols-2 xl:grid-cols-3">
          <Card className="order-last flex flex-col gap-2.5">
            <h3 className="flex items-center gap-1.5 t-sub text-ink">
              {guided ? <UserRound className="size-4 text-accent" /> : <Wrench className="size-4 text-accent" />}
              {guided ? "IdeaForm decides the details" : "You review the details"}
            </h3>
            <p className="text-[12px] leading-snug text-muted">
              {guided
                ? "Requirements, security and launch scope are set for you, and improvements are applied as one plan."
                : "You confirm or edit each requirement and choose which improvements to apply."}
            </p>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => switchMode(guided ? "technical" : "non_technical")}
              disabled={busy}
              className="self-start"
            >
              {switching && <Loader2 className="size-3.5 animate-spin" />}
              {guided ? "Switch to technical mode" : "Let IdeaForm decide instead"}
            </Button>
            {guided && !autoDone && (
              <p className="text-[11.5px] leading-snug text-warning">
                Rebuild the specification to let IdeaForm fill in every requirement.
              </p>
            )}
          </Card>

          <Card className="order-last flex flex-col gap-2">
            <h3 className="flex items-center gap-1.5 t-sub text-ink">
              <MapPin className="size-4 text-accent" /> Location
            </h3>
            {editingPlace ? (
              <form
                className="flex flex-col gap-2"
                onSubmit={(event) => {
                  event.preventDefault();
                  void saveLocation();
                }}
              >
                <label htmlFor="project-place" className="sr-only">
                  City and country
                </label>
                <input
                  id="project-place"
                  value={place}
                  maxLength={200}
                  autoFocus
                  onChange={(event) => setPlace(event.target.value)}
                  placeholder="City and country, e.g. Lahore, Pakistan"
                  className="h-9 w-full rounded-lg border border-line bg-surface px-3 text-[13px] text-ink outline-none transition-colors placeholder:text-muted/70 focus:border-primary/60 focus:ring-4 focus:ring-primary/10"
                />
                <div className="flex gap-2">
                  <Button type="submit" size="sm" disabled={savingPlace}>
                    {savingPlace && <Loader2 className="size-3.5 animate-spin" />} Save
                  </Button>
                  <Button type="button" size="sm" variant="ghost" onClick={() => setEditingPlace(false)}>
                    Cancel
                  </Button>
                </div>
              </form>
            ) : (
              <>
                <p className={cn("text-[12.5px]", project.location ? "text-ink" : "text-muted")}>
                  {project.location || "Not given"}
                </p>
                <p className="text-[11.5px] leading-snug text-muted">
                  {project.category === "business"
                    ? "The startup launch plan searches this place for incubators, grants and registration rules."
                    : "Used for local market and compliance research."}
                </p>
                <Button
                  variant="secondary"
                  size="sm"
                  className="self-start"
                  onClick={() => {
                    setPlace(project.location ?? "");
                    setEditingPlace(true);
                  }}
                >
                  {project.location ? "Change location" : "Add location"}
                </Button>
              </>
            )}
          </Card>

          {guided && structured?.user_text && (
            <Card className="flex flex-col gap-2">
              <h3 className="t-sub text-ink">Your words</h3>
              <p className="whitespace-pre-line text-[12.5px] leading-relaxed text-muted">{structured.user_text}</p>
            </Card>
          )}

          {guided && (structured?.auto_completed?.decisions ?? []).length > 0 && (
            <Card className="flex flex-col gap-2">
              <h3 className="t-sub text-ink">Decisions IdeaForm made</h3>
              <ul className="flex flex-col gap-1.5">
                {structured?.auto_completed?.decisions.map((item) => (
                  <li key={item} className="flex items-start gap-1.5 text-[12px] leading-snug text-ink/90">
                    <Wand2 className="mt-0.5 size-3 shrink-0 text-info" />
                    {item}
                  </li>
                ))}
              </ul>
            </Card>
          )}

          {guided && (structured?.auto_completed?.answers ?? []).length > 0 && (
            <Card className="flex flex-col gap-2.5">
              <h3 className="t-sub text-ink">Questions answered for you</h3>
              <dl className="flex flex-col gap-2.5">
                {structured?.auto_completed?.answers.map((row) => (
                  <div key={row.question} className="flex flex-col gap-0.5">
                    <dt className="text-[12px] font-medium text-ink">{row.question}</dt>
                    <dd className="text-[12px] leading-snug text-muted">{row.answer}</dd>
                  </div>
                ))}
              </dl>
            </Card>
          )}

          {!guided && structured?.clarity?.vague && project?.version && (
            <ClarifyCard
              projectId={id}
              ideaText={project.version.idea_text}
              versionNo={project.version.version_no}
              clarity={structured.clarity}
            />
          )}
          {structured && (
            <Card className="flex flex-col gap-3">
              <h3 className="t-sub text-ink">What we understood</h3>
              {structured.problem && (
                <p className="text-[12.5px] leading-relaxed text-muted">{structured.problem}</p>
              )}

              {(structured.target_users ?? []).length > 0 && (
                <div className="flex flex-col gap-1.5">
                  <p className="t-label text-muted">For</p>
                  <div className="flex flex-wrap gap-1">
                    {structured.target_users?.map((user) => (
                      <span key={user} className="rounded-md bg-surface-soft px-2 py-0.5 text-[11.5px] text-ink">
                        {user}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              {(structured.key_features ?? []).length > 0 && (
                <div className="flex flex-col gap-1.5">
                  <p className="t-label text-muted">Features</p>
                  <ul className="flex flex-col gap-1">
                    {structured.key_features?.map((feature) => (
                      <li key={feature} className="flex items-start gap-1.5 text-[12px] leading-snug text-muted">
                        <Check className="mt-1 size-3 shrink-0 text-success" />
                        {feature}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </Card>
          )}

          <Card className={cn("flex flex-col gap-2.5", guided && "hidden")}>
            <h3 className="flex items-center gap-1.5 t-sub text-ink">
              <AlertTriangle className="size-4 text-warning" /> Still missing
            </h3>
            {(structured?.missing_information ?? []).length > 0 ? (
              <ul className="flex flex-col gap-1.5">
                {structured?.missing_information?.map((item) => (
                  <li
                    key={item}
                    className="rounded-lg border border-warning/20 bg-warning-soft/60 px-2.5 py-2 text-[11.5px] leading-snug text-ink/85"
                  >
                    {item}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-[12px] text-muted">
                Nothing was flagged as missing for this version.
              </p>
            )}
            <p className="text-[11px] leading-snug text-muted/80">
              IdeaForm lists what your text does not answer instead of guessing.
            </p>
          </Card>
        </aside>

        {suggestions.length > 0 && (
          <ResearchSuggestions
            items={suggestions}
            busyId={savingId}
            onAccept={(r) => accept(r)}
            onEdit={(r, text) => accept(r, text)}
            onDismiss={(r) => dismiss(r)}
          />
        )}

        <section aria-label="Requirements" className="grid min-w-0 items-start gap-5 xl:grid-cols-2">
          {requirements.length === 0 ? (
            <Card className="flex flex-col items-start gap-3">
              <span className="grid size-10 place-items-center rounded-lg bg-warning-soft text-warning">
                <AlertTriangle className="size-5" />
              </span>
              <div>
                <h4 className="t-sub text-ink">No requirements yet</h4>
                <p className="mt-1 max-w-md text-[12.5px] leading-relaxed text-muted">
                  Extraction has not run for this version, or it returned no requirements. Run it
                  again to fill this list.
                </p>
              </div>
              <Button size="md" onClick={rerun} disabled={rerunning}>
                {rerunning ? <Loader2 className="size-4 animate-spin" /> : <Sparkles className="size-4" />}
                {rerunning ? "Reading your idea…" : "Run extraction"}
              </Button>
            </Card>
          ) : (
            grouped.map((group) =>
              group.items.length === 0 ? null : (
                <div key={group.type} className="flex flex-col gap-2">
                  <div className="flex items-baseline gap-2 px-1">
                    <h4 className="t-label text-muted">{group.label}</h4>
                    <span className="font-mono text-[11px] text-muted/70">{group.items.length}</span>
                    <span className="text-[11px] text-muted/70">· {group.blurb}</span>
                  </div>
                  <ul className="flex flex-col gap-2">
                    {group.items.map((requirement) => (
                      <li
                        key={requirement.id}
                        className={cn(
                          "flex items-start gap-3 rounded-xl border p-3.5 transition-colors",
                          requirement.confirmed
                            ? "border-success/25 bg-success-soft/40"
                            : "border-line bg-surface hover:border-primary/25",
                        )}
                      >
                        <button
                          type="button"
                          onClick={() => toggle(requirement)}
                          disabled={guided}
                          role="checkbox"
                          aria-checked={requirement.confirmed}
                          aria-label={requirement.description}
                          className={cn(
                            "mt-0.5 grid size-5 shrink-0 place-items-center rounded-md border transition-colors",
                            requirement.confirmed
                              ? "border-transparent bg-success text-white"
                              : "border-line bg-surface text-transparent hover:border-primary/40",
                          )}
                        >
                          {savingId === requirement.id ? (
                            <Loader2 className="size-3 animate-spin text-muted" />
                          ) : (
                            <Check className="size-3.5" />
                          )}
                        </button>
                        <div className="flex min-w-0 flex-1 flex-col gap-1.5">
                          <p className="text-[13.5px] leading-snug text-ink">
                            {requirement.description}
                          </p>
                          <div className="flex flex-wrap items-center gap-1.5">
                            {requirement.priority && (
                              <Badge tone={requirement.priority === "must" ? "primary" : "neutral"}>
                                {PRIORITY_LABEL[requirement.priority]}
                              </Badge>
                            )}
                            {requirement.source === "research" ? (
                              <Badge tone="accent">
                                <BookOpenCheck className="size-3" /> From research
                              </Badge>
                            ) : requirement.source === "ai_suggestion" ? (
                              <Badge tone="info">
                                <Wand2 className="size-3" /> {guided ? "Decided by IdeaForm" : "AI suggestion"}
                              </Badge>
                            ) : requirement.source === "user" ? (
                              <Badge tone="success">
                                <UserPen className="size-3" /> Yours
                              </Badge>
                            ) : (
                              <Badge tone="neutral">{guided ? "From your words" : "Extracted"}</Badge>
                            )}
                          </div>
                          {requirement.source === "research" && requirement.evidence?.[0] && (
                            <EvidenceLine evidence={requirement.evidence[0]} />
                          )}
                        </div>
                      </li>
                    ))}
                  </ul>
                </div>
              ),
            )
          )}
        </section>


      </div>

      <div className="sticky bottom-20 z-20 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-surface px-4 py-3 shadow-e1 lg:bottom-4">
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="grid size-8 place-items-center rounded-lg bg-primary-soft text-primary">
            <CheckCheck className="size-4" />
          </span>
          <div className="min-w-0">
            <p className="text-[12.5px] font-medium text-ink">
              {guided
                ? `${requirements.length} requirements set by IdeaForm`
                : `${confirmed} of ${requirements.length} requirements confirmed`}
            </p>
            <p className="text-[11px] text-muted">
              {guided
                ? "IdeaForm keeps the specification up to date by itself as the analysis runs."
                : "Edit or confirm what you need, then continue: the analysis runs every remaining step."}
            </p>
          </div>
        </div>
        {/* non-technical: nothing to press. Technical: requirement tools plus ONE action for the rest */}
        {!guided && (
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="ghost" onClick={rerun} disabled={busy} size="md">
              {rerunning ? <Loader2 className="size-4 animate-spin" /> : <RotateCw className="size-4" />}
              {rerunning ? "Reading your idea…" : "Re-read my idea"}
            </Button>
            <Button variant="secondary" onClick={regenerate} disabled={busy || requirements.length === 0} size="md">
              {regenerating ? <Loader2 className="size-4 animate-spin" /> : <Wand2 className="size-4" />}
              {regenerating ? "Regenerating…" : "Regenerate requirements"}
            </Button>
            <Button
              size="md"
              disabled={busy || ctx.working || requirements.length === 0}
              onClick={async () => {
                const a = project.analysis;
                const run = await ctx.runAnalysis(a?.stale ? "refresh" : a?.complete ? "full" : "resume");
                if (run) router.push(`/projects/${id}/run?run=${run}`);
              }}
            >
              {ctx.working ? <Loader2 className="size-4 animate-spin" /> : <ArrowRight className="size-4" />}
              {ctx.working ? "Analysis running" : project.analysis?.complete ? "Update the analysis" : "Continue the analysis"}
            </Button>
          </div>
        )}
      </div>
    </div>
  );
}
