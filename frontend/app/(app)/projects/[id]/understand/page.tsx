"use client";

import {
  AlertTriangle,
  Check,
  CheckCheck,
  Lightbulb,
  Loader2,
  Pencil,
  Plus,
  RefreshCw,
  Sparkles,
  Trash2,
  UserPen,
  Wand2,
  X,
} from "lucide-react";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";

import { ErrorNotice } from "@/components/states/ErrorNotice";
import { ClarifyCard } from "@/components/understand/ClarifyCard";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Select, Textarea } from "@/components/ui/field";
import { PageSkeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { PRIORITY_LABEL, readStructured, REQUIREMENT_GROUPS } from "@/lib/idea";
import type {
  Priority,
  ProjectDetail,
  Requirement,
  RequirementSuggestion,
  RequirementType,
} from "@/lib/types";
import { cn } from "@/lib/utils";

const TYPE_LABEL: Record<RequirementType, string> = {
  functional: "Functional",
  non_functional: "Non-functional",
  constraint: "Constraint",
  assumption: "Assumption",
};

interface Draft {
  req_type: RequirementType;
  priority: Priority;
  description: string;
  suggestion_id?: string;
}

const EMPTY_DRAFT: Draft = { req_type: "functional", priority: "should", description: "" };

/** Type, priority and text fields shared by the add form and inline editing. */
function RequirementFields({
  draft,
  onChange,
  autoFocus,
}: {
  draft: Draft;
  onChange: (next: Draft) => void;
  autoFocus?: boolean;
}) {
  return (
    <div className="flex flex-col gap-2">
      <Textarea
        rows={2}
        autoFocus={autoFocus}
        maxLength={2000}
        value={draft.description}
        placeholder="e.g. A student can book a 30-minute session and pay by card in the app."
        onChange={(e) => onChange({ ...draft, description: e.target.value })}
        aria-label="Requirement"
        className="text-[13px]"
      />
      <div className="flex flex-wrap gap-2">
        <Select
          value={draft.req_type}
          onChange={(e) => onChange({ ...draft, req_type: e.target.value as RequirementType })}
          aria-label="Requirement type"
          className="h-9 w-auto py-1.5 text-[13px]"
        >
          {REQUIREMENT_GROUPS.map((g) => (
            <option key={g.type} value={g.type}>
              {TYPE_LABEL[g.type]}
            </option>
          ))}
        </Select>
        <Select
          value={draft.priority}
          onChange={(e) => onChange({ ...draft, priority: e.target.value as Priority })}
          aria-label="Priority"
          className="h-9 w-auto py-1.5 text-[13px]"
        >
          {(["must", "should", "could"] as Priority[]).map((p) => (
            <option key={p} value={p}>
              {PRIORITY_LABEL[p]}
            </option>
          ))}
        </Select>
      </div>
    </div>
  );
}

function SuggestionCard({
  item,
  busy,
  onAdd,
  onEdit,
  onDismiss,
}: {
  item: RequirementSuggestion;
  busy: boolean;
  onAdd: () => void;
  onEdit: () => void;
  onDismiss: () => void;
}) {
  return (
    <li className="flex flex-col gap-2 rounded-lg border border-line bg-surface p-3">
      {item.addresses && (
        <p className="text-[11px] leading-snug text-warning">
          <AlertTriangle className="mr-1 inline size-3 -translate-y-px" />
          Closes: {item.addresses}
        </p>
      )}
      <p className="text-[12.5px] leading-snug text-ink">{item.description}</p>
      {item.rationale && <p className="text-[11.5px] leading-snug text-muted">{item.rationale}</p>}
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge tone="neutral" className="px-2 py-[1px] text-[10.5px]">
          {TYPE_LABEL[item.req_type] ?? item.req_type}
        </Badge>
        <Badge tone="neutral" className="px-2 py-[1px] text-[10.5px]">
          {PRIORITY_LABEL[item.priority] ?? item.priority}
        </Badge>
      </div>
      <div className="flex flex-wrap gap-1.5">
        <Button size="sm" onClick={onAdd} disabled={busy} className="h-8 px-2.5 text-[12px]">
          {busy ? <Loader2 className="size-3.5 animate-spin" /> : <Plus className="size-3.5" />} Add
        </Button>
        <Button size="sm" variant="secondary" onClick={onEdit} disabled={busy} className="h-8 px-2.5 text-[12px]">
          <Pencil className="size-3.5" /> Edit first
        </Button>
        <Button size="sm" variant="ghost" onClick={onDismiss} disabled={busy} className="h-8 px-2.5 text-[12px]">
          <X className="size-3.5" /> Dismiss
        </Button>
      </div>
    </li>
  );
}

export default function UnderstandPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const router = useRouter();

  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [requirements, setRequirements] = useState<Requirement[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [savingId, setSavingId] = useState<string | null>(null);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [rerunning, setRerunning] = useState(false);
  const [regenerating, setRegenerating] = useState(false);

  const [editingId, setEditingId] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState<Draft>(EMPTY_DRAFT);
  const [adding, setAdding] = useState(false);
  const [newDraft, setNewDraft] = useState<Draft>(EMPTY_DRAFT);
  const [addHint, setAddHint] = useState<string | null>(null);
  const [addBusy, setAddBusy] = useState(false);
  const [suggestionBusy, setSuggestionBusy] = useState<string | null>(null);
  const [suggesting, setSuggesting] = useState(false);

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

  const structured = readStructured(project?.version?.structured_idea);
  const confirmed = requirements.filter((item) => item.confirmed).length;
  const allSuggestions = structured?.requirement_suggestions ?? [];
  const suggestions = allSuggestions.filter((s) => s.status === "open");
  // gaps that no open or added suggestion already answers
  const answered = new Set(
    allSuggestions
      .filter((s) => s.status !== "dismissed")
      .map((s) => (s.addresses ?? "").trim().toLowerCase()),
  );
  const openGaps = (structured?.missing_information ?? []).filter(
    (item) => !answered.has(item.trim().toLowerCase()),
  );

  const grouped = useMemo(
    () =>
      REQUIREMENT_GROUPS.map((group) => ({
        ...group,
        items: requirements.filter((item) => item.req_type === group.type),
      })),
    [requirements],
  );

  function fail(err: unknown, fallback: string) {
    setError(err instanceof Error ? err.message : fallback);
  }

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
      fail(err, "Could not save that change.");
    } finally {
      setSavingId(null);
    }
  }

  function startEdit(requirement: Requirement) {
    setEditingId(requirement.id);
    setEditDraft({
      req_type: requirement.req_type,
      priority: requirement.priority ?? "should",
      description: requirement.description,
    });
  }

  async function saveEdit(requirement: Requirement) {
    const description = editDraft.description.trim();
    if (description.length < 3) return;
    setSavingId(requirement.id);
    try {
      const updated = await api.updateRequirements(id, [
        {
          id: requirement.id,
          description,
          priority: editDraft.priority,
          req_type: editDraft.req_type,
          confirmed: true,
        },
      ]);
      setRequirements(updated);
      setEditingId(null);
    } catch (err) {
      fail(err, "Could not save that requirement.");
    } finally {
      setSavingId(null);
    }
  }

  async function remove(requirement: Requirement) {
    setSavingId(requirement.id);
    try {
      setRequirements(await api.deleteRequirement(id, requirement.id));
    } catch (err) {
      fail(err, "Could not remove that requirement.");
    } finally {
      setSavingId(null);
    }
  }

  function openAdd(draft: Draft = EMPTY_DRAFT, hint: string | null = null) {
    setNewDraft(draft);
    setAddHint(hint);
    setAdding(true);
    window.requestAnimationFrame(() =>
      document.getElementById("add-requirement")?.scrollIntoView({ behavior: "smooth", block: "center" }),
    );
  }

  async function submitNew() {
    const description = newDraft.description.trim();
    if (description.length < 3) return;
    setAddBusy(true);
    try {
      setRequirements(
        await api.addRequirement(id, {
          req_type: newDraft.req_type,
          priority: newDraft.priority,
          description,
          ...(newDraft.suggestion_id ? { suggestion_id: newDraft.suggestion_id } : {}),
        }),
      );
      if (newDraft.suggestion_id) await load();
      setAdding(false);
      setNewDraft(EMPTY_DRAFT);
      setAddHint(null);
    } catch (err) {
      fail(err, "Could not add that requirement.");
    } finally {
      setAddBusy(false);
    }
  }

  async function addSuggestion(item: RequirementSuggestion) {
    setSuggestionBusy(item.id);
    try {
      await api.addRequirement(id, {
        req_type: item.req_type,
        priority: item.priority,
        description: item.description,
        suggestion_id: item.id,
      });
      await load();
    } catch (err) {
      fail(err, "Could not add that suggestion.");
    } finally {
      setSuggestionBusy(null);
    }
  }

  async function dismissSuggestion(item: RequirementSuggestion) {
    setSuggestionBusy(item.id);
    try {
      const data = await api.dismissSuggestion(id, item.id);
      setProject(data);
      setRequirements(data.requirements);
    } catch (err) {
      fail(err, "Could not dismiss that suggestion.");
    } finally {
      setSuggestionBusy(null);
    }
  }

  async function suggestMore() {
    setSuggesting(true);
    setError(null);
    try {
      const data = await api.refreshSuggestions(id);
      setProject(data);
      setRequirements(data.requirements);
    } catch (err) {
      fail(err, "Could not suggest requirements right now.");
    } finally {
      setSuggesting(false);
    }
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
      fail(err, "Could not confirm requirements.");
    } finally {
      setBulkBusy(false);
    }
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
    } catch (err) {
      fail(err, "Could not start extraction.");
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
    } catch (err) {
      fail(err, "Could not regenerate requirements.");
    } finally {
      setRegenerating(false);
    }
  }

  const busy = rerunning || regenerating;

  if (!project) {
    return error ? <ErrorNotice message={error} onRetry={load} /> : <PageSkeleton cards={2} />;
  }

  return (
    <div className="flex flex-col gap-4">
      {error && <ErrorNotice message={error} onRetry={load} />}

      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-end">
        <div>
          <p className="t-label text-primary">Requirements</p>
          <h2 className="t-section mt-0.5 text-ink">Here is how IdeaForm understood your idea</h2>
          <p className="t-body mt-0.5 text-muted">
            Requirements taken from your words, plus the ones IdeaForm inferred to make the idea work
            (marked AI suggestion). Confirm, edit or remove them before the analysis builds on them.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="rounded-full bg-surface px-3 py-1.5 font-mono text-[12px] tabular text-muted shadow-sm">
            {confirmed}/{requirements.length} confirmed
          </span>
          <Button variant="secondary" size="md" onClick={() => openAdd()}>
            <Plus className="size-3.5" /> Add requirement
          </Button>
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

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <section className="flex min-w-0 flex-col gap-4">
          {adding && (
            <Card id="add-requirement" className="flex flex-col gap-3 border-primary/30">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h4 className="t-sub text-ink">
                    {newDraft.suggestion_id ? "Add a suggested requirement" : "Add your own requirement"}
                  </h4>
                  <p className="mt-0.5 text-[12px] text-muted">
                    {addHint
                      ? `Answers: ${addHint}`
                      : "Write one specific, testable statement: who does what, or a measurable target."}
                  </p>
                </div>
                <Button variant="ghost" size="sm" onClick={() => setAdding(false)} aria-label="Close">
                  <X className="size-4" />
                </Button>
              </div>
              <RequirementFields draft={newDraft} onChange={setNewDraft} autoFocus />
              <div className="flex gap-2">
                <Button size="sm" onClick={submitNew} disabled={addBusy || newDraft.description.trim().length < 3}>
                  {addBusy ? <Loader2 className="size-3.5 animate-spin" /> : <Plus className="size-3.5" />}
                  Add to requirements
                </Button>
                <Button size="sm" variant="ghost" onClick={() => setAdding(false)}>
                  Cancel
                </Button>
              </div>
            </Card>
          )}

          {requirements.length === 0 ? (
            <Card className="flex flex-col items-start gap-3">
              <span className="grid size-10 place-items-center rounded-lg bg-warning-soft text-warning">
                <AlertTriangle className="size-5" />
              </span>
              <div>
                <h4 className="t-sub text-ink">No requirements yet</h4>
                <p className="mt-1 max-w-md text-[12.5px] leading-relaxed text-muted">
                  Extraction has not run for this version, or it returned no requirements. Run it
                  again to fill this list, or add your own.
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
                    {group.items.map((requirement) =>
                      editingId === requirement.id ? (
                        <li
                          key={requirement.id}
                          className="flex flex-col gap-2 rounded-xl border border-primary/40 bg-surface p-3.5"
                        >
                          <RequirementFields draft={editDraft} onChange={setEditDraft} autoFocus />
                          <div className="flex gap-2">
                            <Button
                              size="sm"
                              onClick={() => saveEdit(requirement)}
                              disabled={savingId === requirement.id || editDraft.description.trim().length < 3}
                            >
                              {savingId === requirement.id ? (
                                <Loader2 className="size-3.5 animate-spin" />
                              ) : (
                                <Check className="size-3.5" />
                              )}
                              Save
                            </Button>
                            <Button size="sm" variant="ghost" onClick={() => setEditingId(null)}>
                              Cancel
                            </Button>
                          </div>
                        </li>
                      ) : (
                        <li
                          key={requirement.id}
                          className={cn(
                            "group flex items-start gap-3 rounded-xl border p-3.5 transition-colors",
                            requirement.confirmed
                              ? "border-success/25 bg-success-soft/40"
                              : "border-line bg-surface hover:border-primary/25",
                          )}
                        >
                          <button
                            type="button"
                            onClick={() => toggle(requirement)}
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
                              {requirement.source === "ai_suggestion" ? (
                                <Badge tone="info">
                                  <Wand2 className="size-3" /> AI suggestion
                                </Badge>
                              ) : requirement.source === "user" ? (
                                <Badge tone="success">
                                  <UserPen className="size-3" /> Yours
                                </Badge>
                              ) : (
                                <Badge tone="neutral">Extracted</Badge>
                              )}
                            </div>
                          </div>
                          <div className="flex shrink-0 gap-0.5 opacity-70 transition-opacity group-hover:opacity-100">
                            <button
                              type="button"
                              onClick={() => startEdit(requirement)}
                              aria-label={`Edit: ${requirement.description}`}
                              className="grid size-7 place-items-center rounded-md text-muted hover:bg-surface-soft hover:text-ink"
                            >
                              <Pencil className="size-3.5" />
                            </button>
                            <button
                              type="button"
                              onClick={() => remove(requirement)}
                              disabled={savingId === requirement.id}
                              aria-label={`Remove: ${requirement.description}`}
                              className="grid size-7 place-items-center rounded-md text-muted hover:bg-danger-soft hover:text-danger"
                            >
                              <Trash2 className="size-3.5" />
                            </button>
                          </div>
                        </li>
                      ),
                    )}
                  </ul>
                </div>
              ),
            )
          )}
        </section>

        <aside className="flex flex-col gap-4">
          {structured?.clarity?.vague && project?.version && (
            <ClarifyCard
              projectId={id}
              ideaText={project.version.idea_text}
              versionNo={project.version.version_no}
              clarity={structured.clarity}
            />
          )}

          <Card className="flex flex-col gap-3">
            <div className="flex items-start justify-between gap-2">
              <div>
                <h3 className="flex items-center gap-1.5 t-sub text-ink">
                  <Lightbulb className="size-4 text-warning" /> Suggested next requirements
                </h3>
                <p className="mt-0.5 text-[11.5px] leading-snug text-muted">
                  What your idea does not answer yet, turned into requirements you can add.
                </p>
              </div>
              <Button
                variant="ghost"
                size="sm"
                onClick={suggestMore}
                disabled={suggesting || !structured}
                className="h-8 shrink-0 px-2 text-[12px]"
              >
                {suggesting ? <Loader2 className="size-3.5 animate-spin" /> : <RefreshCw className="size-3.5" />}
                {suggestions.length ? "Refresh" : "Suggest"}
              </Button>
            </div>

            {suggestions.length > 0 ? (
              <ul className="flex flex-col gap-2">
                {suggestions.map((item) => (
                  <SuggestionCard
                    key={item.id}
                    item={item}
                    busy={suggestionBusy === item.id}
                    onAdd={() => addSuggestion(item)}
                    onEdit={() =>
                      openAdd(
                        {
                          req_type: item.req_type,
                          priority: item.priority,
                          description: item.description,
                          suggestion_id: item.id,
                        },
                        item.addresses || null,
                      )
                    }
                    onDismiss={() => dismissSuggestion(item)}
                  />
                ))}
              </ul>
            ) : (
              <p className="text-[12px] text-muted">
                {structured
                  ? "No open suggestions. Use Suggest to ask for more."
                  : "Run extraction first; suggestions come from what the idea leaves open."}
              </p>
            )}

            {openGaps.length > 0 && (
              <div className="flex flex-col gap-1.5 border-t border-line pt-3">
                <p className="t-label text-muted">Still missing</p>
                <ul className="flex flex-col gap-1.5">
                  {openGaps.map((item) => (
                    <li
                      key={item}
                      className="flex items-start justify-between gap-2 rounded-lg border border-warning/20 bg-warning-soft/60 px-2.5 py-2 text-[11.5px] leading-snug text-ink/85"
                    >
                      <span>{item}</span>
                      <button
                        type="button"
                        onClick={() => openAdd(EMPTY_DRAFT, item)}
                        className="shrink-0 font-medium text-primary hover:underline"
                      >
                        Answer
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </Card>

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
        </aside>
      </div>

      <div className="sticky bottom-20 z-20 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-surface px-4 py-3 shadow-e1 lg:bottom-4">
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="grid size-8 place-items-center rounded-lg bg-primary-soft text-primary">
            <CheckCheck className="size-4" />
          </span>
          <div className="min-w-0">
            <p className="text-[12.5px] font-medium text-ink">
              {confirmed} of {requirements.length} requirements confirmed
            </p>
            <p className="text-[11px] text-muted">
              Regenerating and re-running both keep the requirements you confirmed, edited or added.
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="secondary"
            onClick={regenerate}
            disabled={busy || requirements.length === 0}
            size="md"
          >
            {regenerating ? (
              <Loader2 className="size-4 animate-spin" />
            ) : (
              <Wand2 className="size-4" />
            )}
            {regenerating ? "Regenerating…" : "Regenerate requirements"}
          </Button>
          <Button onClick={rerun} disabled={busy} size="md">
            {rerunning ? (
              <>
                <Loader2 className="size-4 animate-spin" /> Reading your idea…
              </>
            ) : (
              <>
                <Sparkles className="size-4" /> Re-run extraction
              </>
            )}
          </Button>
        </div>
      </div>
    </div>
  );
}
