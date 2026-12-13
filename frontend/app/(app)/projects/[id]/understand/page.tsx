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
  Lightbulb,
  Loader2,
  MapPin,
  Plus,
  RefreshCw,
  Sparkles,
  Trash2,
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
import { PageHeader } from "@/components/ui/page-header";
import { Select, Textarea } from "@/components/ui/field";
import { BalancedColumns } from "@/components/ui/balanced-columns";
import { PageSkeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { PRIORITY_LABEL, readStructured, REQUIREMENT_GROUPS } from "@/lib/idea";
import type {
  Expertise,
  Priority,
  ProjectDetail,
  Requirement,
  RequirementSuggestion,
  RequirementType,
} from "@/lib/types";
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
      <BalancedColumns from="lg" gap="gap-3">
        {items.map((item) => (
          <div key={item.id} className="flex flex-col gap-2.5 rounded-xl border border-line bg-surface p-3.5">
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
          </div>
        ))}
      </BalancedColumns>
    </Card>
  );
}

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
      {/* tags and actions sit on the card's bottom edge, level across a row of cards */}
      <div className="mt-auto flex flex-col gap-2 pt-1">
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
      </div>
    </li>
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
  useWhenAnalysisFinishes(load);  // the page fills in by itself when the analysis ends

  const structured = readStructured(project?.version?.structured_idea);
  const researchPending = requirements.filter(isPending);
  // non-technical: IdeaForm decided every row, so there is nothing to confirm
  const guided = project?.expertise === "non_technical";
  const autoDone = Boolean(structured?.clarity?.auto_completed);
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
        items: requirements.filter((item) => item.req_type === group.type && !isPending(item)),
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
    ctx.refresh();  // the layout learns the spec changed and applies it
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
    ctx.refresh();  // the layout learns the spec changed and applies it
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
    ctx.refresh();  // the layout learns the spec changed and applies it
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
    ctx.refresh();  // the layout learns the spec changed and applies it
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
    ctx.refresh();  // the layout learns the spec changed and applies it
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
      ctx.refresh();
    } catch (err) {
      fail(err, "Could not regenerate requirements.");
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
    <div className="flex flex-col gap-6">
      {error && <ErrorNotice message={error} onRetry={load} />}

      <PageHeader
        eyebrow={guided ? "Specification" : "Extracted requirements"}
        title={guided ? "IdeaForm completed your specification" : "Here is how IdeaForm understood your idea"}
        description={
          guided
            ? autoDone
              ? "You described the idea; IdeaForm decided everything else, from the core journeys to security and privacy. Nothing needs your confirmation."
              : "Rebuild the specification and IdeaForm will decide every requirement for you."
            : "Everything below comes from your own words. Confirm what is true before the analysis builds on it."
        }
        actions={
          guided ? undefined : (
            <>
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
            </>
          )
        }
      />

      {/* the project's place and working mode sit at the top, apart from the requirements */}
      <section
        aria-label="Location and mode"
        className="if-card flex flex-col divide-y divide-line p-0 md:flex-row md:divide-x md:divide-y-0"
      >
        <div className="flex min-w-0 flex-1 flex-col gap-2 p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="flex items-center gap-1.5 t-sub text-ink">
              <MapPin className="size-4 text-accent" /> Location
            </h3>
            {!editingPlace && (
              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  setPlace(project.location ?? "");
                  setEditingPlace(true);
                }}
              >
                {project.location ? "Change location" : "Add location"}
              </Button>
            )}
          </div>
          {editingPlace ? (
            <form
              className="flex flex-col gap-2 sm:flex-row"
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
              <div className="flex shrink-0 gap-2">
                <Button type="submit" size="sm" disabled={savingPlace}>
                  {savingPlace && <Loader2 className="size-3.5 animate-spin" />} Save
                </Button>
                <Button type="button" size="sm" variant="ghost" onClick={() => setEditingPlace(false)}>
                  Cancel
                </Button>
              </div>
            </form>
          ) : (
            <p className="text-[13px] leading-snug">
              <span className={project.location ? "font-medium text-ink" : "text-muted"}>
                {project.location || "Not given"}
              </span>
              <span className="text-muted">
                {" · "}
                {project.category === "business"
                  ? "Research and the launch plan look for sources, incubators, grants and rules in this place."
                  : "Research looks for market and compliance sources about this place."}
              </span>
            </p>
          )}
        </div>
        <div className="flex min-w-0 flex-1 flex-col gap-2 p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="flex items-center gap-1.5 t-sub text-ink">
              {guided ? <UserRound className="size-4 text-accent" /> : <Wrench className="size-4 text-accent" />}
              {guided ? "IdeaForm decides the details" : "You review the details"}
            </h3>
            <Button variant="secondary" size="sm" onClick={() => switchMode(guided ? "technical" : "non_technical")} disabled={busy}>
              {switching && <Loader2 className="size-3.5 animate-spin" />}
              {guided ? "Switch to technical mode" : "Let IdeaForm decide instead"}
            </Button>
          </div>
          <p className="text-[13px] leading-snug text-muted">
            {guided
              ? "Requirements, security and launch scope are set for you, and improvements are applied as one plan."
              : "You confirm or edit each requirement and choose which improvements to apply."}
          </p>
          {guided && !autoDone && (
            <p className="text-[12px] leading-snug text-warning">
              Rebuild the specification to let IdeaForm fill in every requirement.
            </p>
          )}
        </div>
      </section>

      <div className="flex flex-col gap-6">
        {/* two columns that end level; CSS columns clipped a tall card and let the next one overlap it */}
        <aside aria-label="Specification summary" className="empty:hidden">
          <BalancedColumns from="md">
          {guided && structured?.user_text && (
            <Card key="words" className="flex flex-col gap-2">
              <h3 className="t-sub text-ink">Your words</h3>
              <p className="whitespace-pre-line text-[12.5px] leading-relaxed text-muted">{structured.user_text}</p>
            </Card>
          )}

          {guided && (structured?.auto_completed?.decisions ?? []).length > 0 && (
            <Card key="decisions" className="flex flex-col gap-2">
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
            <Card key="answers" className="flex flex-col gap-2.5">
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
              key="clarify"
              projectId={id}
              ideaText={project.version.idea_text}
              versionNo={project.version.version_no}
              clarity={structured.clarity}
            />
          )}
          </BalancedColumns>
        </aside>

        {/* full width, content in columns: a narrow card in a 3-column flow left most of the row empty */}
        {structured && (
          <Card className="flex flex-col gap-4">
            <h3 className="t-sub text-ink">What we understood</h3>
            <div className="if-grid-keep grid gap-x-8 gap-y-4 md:grid-cols-2 xl:grid-cols-[minmax(0,1.1fr)_minmax(0,0.8fr)_minmax(0,1.3fr)]">
              {structured.problem && (
                <div className="flex flex-col gap-1.5">
                  <p className="t-label text-muted">Problem</p>
                  <p className="text-[13px] leading-relaxed text-ink/85">{structured.problem}</p>
                </div>
              )}

              {(structured.target_users ?? []).length > 0 && (
                <div className="flex flex-col gap-1.5">
                  <p className="t-label text-muted">For</p>
                  <div className="flex flex-wrap gap-1.5">
                    {structured.target_users?.map((user) => (
                      <span key={user} className="rounded-md bg-surface-soft px-2 py-1 text-[12px] text-ink">
                        {user}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              {(structured.key_features ?? []).length > 0 && (
                <div className="flex flex-col gap-1.5 md:col-span-2 xl:col-span-1">
                  <p className="t-label text-muted">Features</p>
                  <ul className="grid gap-x-4 gap-y-1.5 sm:grid-cols-2">
                    {structured.key_features?.map((feature) => (
                      <li key={feature} className="flex items-start gap-1.5 text-[12.5px] leading-snug text-ink/85">
                        <Check className="mt-0.5 size-3.5 shrink-0 text-success" />
                        {feature}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          </Card>
        )}

        {!guided && researchPending.length > 0 && (
          <ResearchSuggestions
            items={researchPending}
            busyId={savingId}
            onAccept={(r) => accept(r)}
            onEdit={(r, text) => accept(r, text)}
            onDismiss={(r) => dismiss(r)}
          />
        )}

          {!guided && (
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
              <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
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
                <ul className="flex flex-wrap gap-1.5">
                  {openGaps.map((item) => (
                    <li
                      key={item}
                      className="flex items-start justify-between gap-2.5 rounded-lg border border-warning/20 bg-warning-soft/60 px-2.5 py-2 text-[11.5px] leading-snug text-ink/85"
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
          )}

        {adding && !guided && (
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

        <section aria-label="Requirements" className="grid min-w-0 items-start gap-6 xl:grid-cols-2">
          {requirements.length === 0 ? (
            <Card className="flex flex-col items-start gap-3">
              <span className="grid size-10 place-items-center rounded-lg bg-warning-soft text-warning">
                <AlertTriangle className="size-5" />
              </span>
              <div>
                <h4 className="t-sub text-ink">No requirements yet</h4>
                <p className="mt-1 max-w-md text-[12.5px] leading-relaxed text-muted">
                  Extraction has not run for this version, or it returned no requirements. Run it
                  again to fill this list{guided ? "" : ", or add your own"}.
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
                // a long group takes the full width with its items in two columns; short ones pair
                // up side by side, so a long list never sits next to an empty column
                <div
                  key={group.type}
                  className={cn("flex flex-col gap-3", group.items.length > 2 && "xl:col-span-2")}
                >
                  <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 px-1">
                    <h4 className="t-label text-muted">{group.label}</h4>
                    <span className="font-mono text-[11px] text-muted/70">{group.items.length}</span>
                    <span className="text-[11px] text-muted/70">· {group.blurb}</span>
                  </div>
                  <ul
                    className={cn(
                      "if-grid-keep grid gap-2.5",
                      group.items.length > 2 && "md:grid-cols-2",
                    )}
                  >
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
                        {!guided && (
                          <div className="flex shrink-0 gap-0.5 opacity-70 transition-opacity group-hover:opacity-100 focus-within:opacity-100">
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
                        )}
                      </li>
                      ),
                    )}
                  </ul>
                </div>
              ),
            )
          )}
        </section>


      </div>

      <div className="z-20 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-surface px-4 py-3 shadow-e1 lg:sticky lg:bottom-4">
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
