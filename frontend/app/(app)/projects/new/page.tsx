"use client";

import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Briefcase,
  Check,
  CheckCircle2,
  CircleHelp,
  Code,
  Cpu,
  Loader2,
  Lock,
  Plus,
  ShieldCheck,
  Sparkles,
  UserRound,
  Wrench,
} from "lucide-react";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";

import { PromptReviewPanel } from "@/components/project/PromptReviewPanel";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { CATEGORIES, HELP_LEVELS, HELP_LEVEL_LABEL } from "@/lib/idea";
import { applyAnswers, type PromptReview } from "@/lib/prompt";
import type { Category, Expertise, HelpLevel } from "@/lib/types";
import { cn } from "@/lib/utils";

type StepKey = "expertise" | "category" | "describe" | "depth" | "review";

const STEP_LABEL: Record<StepKey, string> = {
  expertise: "Your background",
  category: "Category",
  describe: "Describe idea",
  depth: "Help level",
  review: "Review & start",
};

// a non-technical user picks the kind of project and describes it: IdeaForm decides depth and every requirement
const FLOW: Record<Expertise, StepKey[]> = {
  non_technical: ["expertise", "category", "describe", "review"],
  technical: ["expertise", "category", "describe", "depth", "review"],
};

const EXPERTISE_OPTIONS: {
  id: Expertise;
  title: string;
  blurb: string;
  bullets: string[];
  icon: typeof Code;
}[] = [
  {
    id: "non_technical",
    title: "I'm not technical",
    blurb: "Pick the kind of project and describe it in your own words. IdeaForm decides the rest.",
    bullets: [
      "No long forms or requirement lists to fill in",
      "Security, privacy and launch scope set for you",
      "Every decision listed so you can see what was chosen",
    ],
    icon: UserRound,
  },
  {
    id: "technical",
    title: "I'm technical",
    blurb: "Choose the category and depth, then review and edit every requirement.",
    bullets: [
      "Confirm or edit each extracted requirement",
      "Choose which parts of the improvement plan to apply",
      "Full control over versions and re-evaluation",
    ],
    icon: Wrench,
  },
];

const AUTO_DECIDES = [
  "How deep to analyse",
  "Answers to the questions an analyst would ask",
  "A full brief and 15–30 end-to-end requirements",
  "Security, privacy and compliance requirements",
  "Improves the idea itself and re-evaluates it with the evidence",
];

const CATEGORY_ICON: Record<Category, typeof Code> = {
  business: Briefcase,
  software: Code,
  technology: Cpu,
};

const IDEA_HINTS = [
  { label: "The problem", text: "The problem it solves is " },
  { label: "Who it is for", text: "It is for " },
  { label: "How it works", text: "It works by " },
  { label: "Today's alternative", text: "Today people solve this by " },
];

const MAX_IDEA = 12_000; // an improved prompt is about 3,500 characters
const FULL_IDEA = 2000; // the length the readiness meter counts as a full description

type Check_ = { label: string; hint: string; test: RegExp };

const READINESS_CHECKS: Check_[] = [
  {
    label: "Primary users named",
    hint: "e.g. undergraduate students, independent tutors",
    test: /(students?|users?|customers?|teams?|people|parents|teachers|smb|businesses|founders)/i,
  },
  {
    label: "Core problem stated",
    hint: "e.g. agency fees, opaque scheduling",
    test: /(problem|because|struggle|pain|costly|expensive|slow|manual|hard|difficult)/i,
  },
  {
    label: "Current alternative described",
    hint: "e.g. fragmented WhatsApp groups, notice boards",
    test: /(today|currently|instead|alternative|rely on|existing|manual)/i,
  },
  {
    label: "Solution mechanism explained",
    hint: "e.g. matching engine, sensor probe, marketplace",
    test: /(app|platform|api|service|marketplace|device|model|sensor|tool|engine|dashboard)/i,
  },
];

export default function NewProjectPage() {
  const router = useRouter();
  const [step, setStep] = useState(0);
  const [expertise, setExpertise] = useState<Expertise | null>(null);
  const [category, setCategory] = useState<Category | null>(null);
  const [title, setTitle] = useState("");
  const [location, setLocation] = useState("");
  const [idea, setIdea] = useState("");
  const [helpLevel, setHelpLevel] = useState<HelpLevel>("everything");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [review, setReview] = useState<PromptReview | null>(null);
  const [improving, setImproving] = useState(false);
  const [improveError, setImproveError] = useState<string | null>(null);

  const checks = useMemo(
    () => READINESS_CHECKS.map((check) => ({ ...check, passed: check.test.test(idea) })),
    [idea],
  );

  const passed = checks.filter((check) => check.passed).length;
  const density = Math.round(
    Math.min(100, Math.min(1, idea.trim().length / FULL_IDEA) * 55 + (passed / checks.length) * 45),
  );
  const readinessLabel =
    density >= 75 ? "High potential" : density >= 45 ? "Getting there" : "Needs detail";

  const flow = FLOW[expertise ?? "technical"];
  const current = flow[Math.min(step, flow.length - 1)];
  const guided = expertise === "non_technical";
  const placed = category !== "software"; // software has no location, map or premises
  const titleOk = guided
    ? title.trim().length === 0 || title.trim().length >= 3
    : title.trim().length >= 3;

  const canContinue =
    current === "expertise"
      ? expertise !== null
      : current === "category"
        ? category !== null
        : current === "describe"
          ? titleOk && idea.trim().length >= 20 && !improving
          : true;

  function chooseExpertise(value: Expertise) {
    setExpertise(value);
    if (value === "non_technical") setHelpLevel("everything");
  }

  function goTo(key: StepKey) {
    const index = flow.indexOf(key);
    if (index >= 0) setStep(index);
  }

  function appendHint(text: string) {
    setIdea((current) => {
      const next = current ? `${current.trimEnd()} ${text}` : text;
      return next.slice(0, MAX_IDEA);
    });
  }

  async function improve() {
    setImproving(true);
    setImproveError(null);
    try {
      const result = await api.improvePrompt({
        idea_text: idea.trim(),
        title: title.trim() || undefined,
        location: placed ? location.trim() || undefined : undefined,
        category: category ?? undefined,
        expertise: expertise ?? "technical",
      });
      setReview({ original: idea, areas: result.areas, questions: result.questions, answers: {} });
      setIdea(result.prompt);
    } catch (err) {
      setImproveError(err instanceof Error ? err.message : "Could not improve the prompt.");
    } finally {
      setImproving(false);
    }
  }

  function addAnswers() {
    if (!review) return;
    setIdea(applyAnswers(idea, review));
    const open = review.questions.filter((q) => !review.answers[q.question]?.trim());
    setReview({ ...review, questions: open, answers: {} });
  }

  function restoreWords() {
    if (!review) return;
    setIdea(review.original);
    setReview(null);
  }

  function next() {
    if (!canContinue) return;
    if (current === "describe") addAnswers(); // typed but not added yet: never lose them
    setStep((value) => Math.min(flow.length - 1, value + 1));
  }

  async function submit(mode: "analyse" | "understand") {
    if (!expertise || !category) return;
    setBusy(true);
    setError(null);
    try {
      const project = await api.createProject({
        // a non-technical user may leave the name empty: IdeaForm names the project
        title: title.trim() || undefined,
        location: placed ? location.trim() || undefined : undefined,
        idea_text: idea.trim(),
        category,
        help_level: guided ? "everything" : helpLevel,
        expertise,
      });
      try {
        if (mode === "analyse") {
          // one submission: the orchestrator runs every stage of this help level in the background
          const analysis = await api.analyse(project.id, guided ? "everything" : helpLevel);
          router.push(`/projects/${project.id}/run?run=${analysis.run_id}`);
          return;
        }
        const run = await api.understand(project.id);
        if (run.status === "queued") {
          router.push(`/projects/${project.id}/run?run=${run.run_id}`);
          return;
        }
      } catch {
        /* extraction can be retried from the project page */
      }
      router.push(`/projects/${project.id}/understand`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create the project.");
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto flex w-full max-w-[1120px] flex-col gap-6">
      {/* ---------------- Stepper ---------------- */}
      <section className="rounded-xl border border-line bg-surface px-4 py-3 shadow-sm">
        <div className="flex items-center justify-between gap-4">
          <nav aria-label="Wizard steps" className="no-scrollbar flex items-center gap-2 overflow-x-auto">
            {flow.map((key, index) => {
              const label = STEP_LABEL[key];
              const done = index < step;
              const active = index === step;
              return (
                <div key={label} className="flex items-center gap-2">
                  <div
                    aria-current={active ? "step" : undefined}
                    className={cn(
                      "flex items-center gap-1.5 whitespace-nowrap rounded-full py-1 pl-1 pr-2.5 text-[13px] transition-colors",
                      active && "bg-primary-soft font-semibold text-primary shadow-sm",
                      done && "font-medium text-ink",
                      !active && !done && "text-muted",
                    )}
                  >
                    <span
                      className={cn(
                        "grid size-6 place-items-center rounded-full font-mono text-[11px]",
                        active && "bg-cyan-deep text-white",
                        done && "bg-success-soft text-success",
                        !active && !done && "bg-surface-soft text-muted",
                      )}
                    >
                      {done ? <Check className="size-3.5" /> : index + 1}
                    </span>
                    {label}
                    {active && <span className="ml-0.5 size-1.5 animate-pulse rounded-full bg-primary" />}
                  </div>
                  {index < flow.length - 1 && (
                    <span className="hidden h-0.5 w-8 rounded-full bg-line sm:block" />
                  )}
                </div>
              );
            })}
          </nav>
          <div className="hidden items-center gap-1.5 font-mono text-[11.5px] text-muted lg:flex">
            <span className="size-1.5 rounded-full bg-success" />
            <span>Steps are saved on create</span>
          </div>
        </div>
      </section>

      <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-12">
        {/* ---------------- Main column ---------------- */}
        <div className="flex flex-col gap-5 lg:col-span-8">
          <div>
            <div className="mb-1 flex items-center gap-2">
              <span className="t-label font-semibold text-primary">
                Step {String(step + 1).padStart(2, "0")} / {String(flow.length).padStart(2, "0")}
              </span>
              <span className="text-muted">•</span>
              <span className="text-[12px] font-medium text-accent">
                {current === "expertise"
                  ? "Decides how much IdeaForm does for you"
                  : current === "category"
                    ? guided
                      ? "Shapes everything IdeaForm writes"
                      : "Category guides the extraction"
                    : current === "describe"
                      ? guided
                        ? "IdeaForm fills in the details"
                        : "Semantic parser ready"
                      : current === "depth"
                        ? "Depth is stored with the project"
                        : guided
                          ? "IdeaForm takes it from here"
                          : "Review before extraction runs"}
              </span>
            </div>
            <h1 className="text-[clamp(1.75rem,3vw,2.4rem)] font-semibold leading-[1.08] tracking-[-0.035em]">
              <span key={current} className="if-heading">
              {current === "expertise"
                ? "How technical are you?"
                : current === "category"
                  ? "What do you want to build?"
                  : current === "describe"
                    ? guided
                      ? "Tell us what you are building"
                      : "Describe your idea"
                    : current === "depth"
                      ? "What should IdeaForm help with?"
                      : "Review and start"}
              </span>
            </h1>
            <p className="t-body mt-1 max-w-2xl text-muted">
              {current === "expertise"
                ? "Choose how you want to work. You can switch later on the project's understanding page."
                : current === "category"
                  ? guided
                    ? "Choose the closest match. IdeaForm keeps your choice and writes the requirements and plan to fit it."
                    : "The category decides which questions matter, and IdeaForm keeps your choice."
                  : current === "describe"
                    ? guided
                      ? "One sentence is enough to start. Improve prompt turns it into a full description you can check, and IdeaForm decides whatever is still open."
                      : "Write it the way you would say it out loud. IdeaForm records what you state and lists the rest as missing information. Improve prompt fills the gaps with marked assumptions you can check."
                    : current === "depth"
                      ? "Depth is saved with the project so the analysis knows how far to take it."
                      : guided
                        ? "IdeaForm writes the full specification from your words and the evidence it finds, researches and evaluates it, improves it itself over several rounds, and builds the blueprint from the best version. Your own words are kept unchanged."
                        : review
                          ? "Extraction reads the improved prompt. What you did not state or confirm stays labelled as a suggestion."
                          : "Nothing is invented. Extraction reads this version of the idea text."}
            </p>
          </div>

          <div className="flex flex-col gap-5 rounded-xl border border-line bg-surface p-5 shadow-sm sm:p-6">
            {/* ---- Background: technical or not ---- */}
            {current === "expertise" && (
              <div role="radiogroup" aria-label="Your background" className="grid gap-3 sm:grid-cols-2">
                {EXPERTISE_OPTIONS.map((item) => {
                  const Icon = item.icon;
                  const selected = expertise === item.id;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      role="radio"
                      aria-checked={selected}
                      aria-label={item.title}
                      onClick={() => chooseExpertise(item.id)}
                      className={cn(
                        "flex flex-col gap-3 rounded-xl border p-4 text-left transition-colors",
                        selected
                          ? "border-primary bg-primary-soft/60 ring-1 ring-primary/20"
                          : "border-line hover:border-primary/30 hover:bg-surface-soft",
                      )}
                    >
                      <div className="flex items-center justify-between">
                        <span
                          className={cn(
                            "grid size-9 place-items-center rounded-lg",
                            selected ? "bg-cyan-deep text-white" : "bg-surface-soft text-primary",
                          )}
                        >
                          <Icon className="size-4.5" />
                        </span>
                        {selected && <CheckCircle2 className="size-4 text-primary" />}
                      </div>
                      <div>
                        <p className="text-[14.5px] font-semibold text-ink">{item.title}</p>
                        <p className="mt-0.5 text-[12.5px] leading-snug text-muted">{item.blurb}</p>
                      </div>
                      <ul className="mt-1 flex flex-col gap-1 border-t border-line/70 pt-2">
                        {item.bullets.map((bullet) => (
                          <li key={bullet} className="flex items-start gap-1.5 text-[11.5px] text-muted">
                            <Check className="mt-0.5 size-3 shrink-0 text-success" /> {bullet}
                          </li>
                        ))}
                      </ul>
                    </button>
                  );
                })}
              </div>
            )}

            {/* ---- Category ---- */}
            {current === "category" && (
              <div
                role="radiogroup"
                aria-label="Idea category"
                className="grid gap-3 sm:grid-cols-3"
              >
                {CATEGORIES.map((item) => {
                  const Icon = CATEGORY_ICON[item.id];
                  const selected = category === item.id;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      role="radio"
                      aria-checked={selected}
                      aria-label={item.title}
                      onClick={() => setCategory(item.id)}
                      className={cn(
                        "flex flex-col gap-3 rounded-xl border p-4 text-left transition-colors",
                        selected
                          ? "border-primary bg-primary-soft/60 ring-1 ring-primary/20"
                          : "border-line hover:border-primary/30 hover:bg-surface-soft",
                      )}
                    >
                      <div className="flex items-center justify-between">
                        <span
                          className={cn(
                            "grid size-9 place-items-center rounded-lg",
                            selected ? "bg-cyan-deep text-white" : "bg-surface-soft text-primary",
                          )}
                        >
                          <Icon className="size-4.5" />
                        </span>
                        {selected && <CheckCircle2 className="size-4 text-primary" />}
                      </div>
                      <div>
                        <p className="text-[14.5px] font-semibold text-ink">{item.title}</p>
                        <p className="mt-0.5 text-[12.5px] leading-snug text-muted">{item.blurb}</p>
                      </div>
                      <ul className="mt-1 flex flex-col gap-1">
                        {item.bullets.map((bullet) => (
                          <li key={bullet} className="flex items-center gap-1.5 text-[11.5px] text-muted">
                            <span className="size-1 rounded-full bg-current" />
                            {bullet}
                          </li>
                        ))}
                      </ul>
                    </button>
                  );
                })}
              </div>
            )}

            {/* ---- Describe ---- */}
            {current === "describe" && (
              <div className="flex flex-col gap-5">
                <div className="flex flex-col gap-1.5">
                  <label
                    htmlFor="project-title"
                    className="flex items-center justify-between text-[14px] font-medium text-ink"
                  >
                    {guided ? (
                      <span>
                        Project name <span className="font-normal text-muted">(optional)</span>
                      </span>
                    ) : (
                      <span>
                        Project title <span className="text-danger">*</span>
                      </span>
                    )}
                    <span className="text-[12px] font-normal text-muted">
                      {guided ? "Leave it empty and IdeaForm names it" : "Public identifier in your workspace"}
                    </span>
                  </label>
                  <div className="relative flex items-center">
                    <input
                      id="project-title"
                      value={title}
                      maxLength={200}
                      onChange={(event) => setTitle(event.target.value)}
                      placeholder="e.g. Tutor Match — campus tutoring marketplace"
                      className="h-11 w-full rounded-lg border border-line bg-surface px-3.5 pr-10 text-[14px] text-ink outline-none transition-colors placeholder:text-muted focus:border-primary/60 focus:ring-4 focus:ring-primary/10"
                    />
                    {title.trim().length >= 3 && (
                      <CheckCircle2 className="absolute right-3 size-4 text-success" />
                    )}
                  </div>
                </div>

                {placed && (
                  <div className="flex flex-col gap-1.5">
                    <label
                      htmlFor="project-location"
                      className="flex items-center justify-between text-[14px] font-medium text-ink"
                    >
                      <span>
                        Where are you based? <span className="font-normal text-muted">(optional)</span>
                      </span>
                      <span className="text-[12px] font-normal text-muted">
                        {category === "business"
                          ? "Finds places to rent, grants and local rules for your launch plan"
                          : "Used for local market and compliance research"}
                      </span>
                    </label>
                    <input
                      id="project-location"
                      value={location}
                      maxLength={200}
                      autoComplete="address-level2"
                      onChange={(event) => setLocation(event.target.value)}
                      placeholder="City and country, e.g. Lahore, Pakistan"
                      className="h-11 w-full rounded-lg border border-line bg-surface px-3.5 text-[14px] text-ink outline-none transition-colors placeholder:text-muted focus:border-primary/60 focus:ring-4 focus:ring-primary/10"
                    />
                  </div>
                )}

                <div className="flex flex-col gap-1.5">
                  <div className="flex items-center justify-between">
                    <label htmlFor="idea" className="text-[14px] font-medium text-ink">
                      {guided ? "What are you building?" : "Detailed concept statement"}{" "}
                      <span className="text-danger">*</span>
                    </label>
                    <div className="flex items-center gap-1.5 font-mono text-[11.5px]">
                      <Check
                        className={cn("size-3.5", idea.trim().length >= 20 ? "text-success" : "text-muted")}
                      />
                      <span
                        className={cn(
                          "font-medium",
                          idea.length > MAX_IDEA * 0.95 ? "text-warning" : "text-muted",
                        )}
                      >
                        {idea.length} / {MAX_IDEA} characters
                      </span>
                    </div>
                  </div>
                  <textarea
                    id="idea"
                    rows={review ? 18 : 7}
                    maxLength={MAX_IDEA}
                    value={idea}
                    readOnly={improving}
                    aria-busy={improving}
                    onChange={(event) => setIdea(event.target.value)}
                    placeholder={
                      guided
                        ? "e.g. An app where university students can find and book affordable tutors near campus."
                        : "Describe your customer's current alternative, pain point, and core mechanism…"
                    }
                    className="w-full resize-none rounded-lg border border-line bg-surface p-3.5 text-[14px] leading-relaxed text-ink outline-none transition-colors placeholder:text-muted focus:border-primary/60 focus:ring-4 focus:ring-primary/10"
                  />
                  {idea.trim().length > 0 && idea.trim().length < 20 && (
                    <p className="flex items-center gap-1.5 text-[12px] text-warning">
                      <AlertTriangle className="size-3.5" /> Add a little more detail — 20 characters
                      minimum.
                    </p>
                  )}

                  {!review && (
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 pt-1">
                      <Button
                        type="button"
                        variant="secondary"
                        size="sm"
                        onClick={improve}
                        disabled={improving || idea.trim().length < 3}
                      >
                        {improving ? (
                          <Loader2 className="size-4 animate-spin" />
                        ) : (
                          <Sparkles className="size-4 text-primary" />
                        )}
                        {improving ? "Improving prompt…" : "Improve prompt"}
                      </Button>
                      <p className="min-w-0 flex-1 basis-56 text-[12px] leading-snug text-muted" aria-live="polite">
                        {improving
                          ? "Writing the requirements, users, costs and rules your idea needs. This usually takes 5 to 30 seconds."
                          : placed
                            ? "Adds requirements, users, costs, rules and the kind of place your idea needs. You check the result before anything runs."
                            : "Adds functional and non-functional requirements, users, costs and rules. You check the result before anything runs."}
                      </p>
                    </div>
                  )}
                  {improveError && (
                    <p role="alert" className="text-[12.5px] text-danger">
                      {improveError}
                    </p>
                  )}

                  <div className={cn("flex flex-wrap items-center gap-2 pt-1", (review || improving) && "hidden")}>
                    <span className="text-[12px] text-muted">Start a sentence:</span>
                    {IDEA_HINTS.map((hint) => (
                      <button
                        key={hint.label}
                        type="button"
                        onClick={() => appendHint(hint.text)}
                        className="inline-flex items-center gap-1 rounded-md bg-surface-soft px-2 py-1 text-[11.5px] text-muted transition-colors hover:text-ink"
                      >
                        <Plus className="size-3" /> {hint.label}
                      </button>
                    ))}
                  </div>
                </div>

                {review && (
                  <PromptReviewPanel
                    text={idea}
                    review={review}
                    onAnswer={(question, answer) =>
                      setReview({ ...review, answers: { ...review.answers, [question]: answer } })
                    }
                    onAddAnswers={addAnswers}
                    onRestore={restoreWords}
                  />
                )}

                <div className={cn("rounded-lg bg-surface-soft p-3.5", (guided || review) && "hidden")}>
                  <p className="flex items-center gap-1.5 text-[12px] font-medium text-ink">
                    <Sparkles className="size-3.5 text-primary" />
                    {passed} of {checks.length} description signals detected
                  </p>
                  <div className="mt-2 flex gap-1">
                    {checks.map((check) => (
                      <span
                        key={check.label}
                        title={check.label}
                        className={cn(
                          "h-1.5 flex-1 rounded-full",
                          check.passed ? "bg-primary" : "bg-line",
                        )}
                      />
                    ))}
                  </div>
                </div>
              </div>
            )}

            {/* ---- Help level (technical) ---- */}
            {current === "depth" && (
              <div role="radiogroup" aria-label="Depth" className="grid gap-3 sm:grid-cols-2">
                {HELP_LEVELS.map((level) => {
                  const selected = helpLevel === level.id;
                  return (
                    <button
                      key={level.id}
                      type="button"
                      role="radio"
                      aria-checked={selected}
                      aria-label={level.title}
                      onClick={() => setHelpLevel(level.id)}
                      className={cn(
                        "flex flex-col gap-2.5 rounded-xl border p-4 text-left transition-colors",
                        selected
                          ? "border-primary bg-primary-soft/60 ring-1 ring-primary/20"
                          : "border-line hover:border-primary/30 hover:bg-surface-soft",
                      )}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <p className="text-[14.5px] font-semibold text-ink">{level.title}</p>
                        {selected ? (
                          <CheckCircle2 className="size-4 shrink-0 text-primary" />
                        ) : level.recommended ? (
                          <span className="rounded bg-primary-soft px-1.5 py-0.5 font-mono text-[10px] font-medium uppercase text-primary">
                            Recommended
                          </span>
                        ) : null}
                      </div>
                      <p className="text-[12.5px] leading-snug text-muted">{level.blurb}</p>
                      <ul className="mt-auto flex flex-col gap-1 border-t border-line/70 pt-2">
                        {level.outputs.map((output) => (
                          <li key={output} className="flex items-center gap-1.5 text-[11.5px] text-muted">
                            <Check className="size-3 text-success" /> {output}
                          </li>
                        ))}
                      </ul>
                    </button>
                  );
                })}
              </div>
            )}

            {/* ---- Review ---- */}
            {current === "review" && (
              <div className="flex flex-col gap-4">
                <dl className="flex flex-col divide-y divide-line overflow-hidden rounded-xl border border-line">
                  {(
                    (guided
                      ? [
                          { label: "Name", value: title.trim() || "Named by IdeaForm", step: "describe" },
                          ...(placed ? [{ label: "Location", value: location.trim() || "Not given", step: "describe" }] : []),
                          { label: "Category", value: category ?? "—", step: "category" },
                          { label: "Mode", value: "IdeaForm decides the details", step: "expertise" },
                        ]
                      : [
                          { label: "Title", value: title.trim(), step: "describe" },
                          ...(placed ? [{ label: "Location", value: location.trim() || "Not given", step: "describe" }] : []),
                          { label: "Category", value: category ?? "—", step: "category" },
                          { label: "Depth", value: HELP_LEVEL_LABEL[helpLevel], step: "depth" },
                        ]) as { label: string; value: string; step: StepKey }[]
                  ).map((row) => (
                    <div
                      key={row.label}
                      className="flex items-center justify-between gap-3 px-3.5 py-2.5"
                    >
                      <dt className="t-label text-muted">{row.label}</dt>
                      <dd
                        className={cn(
                          "flex items-center gap-2 text-[13px] font-medium text-ink",
                          row.label === "Category" && "capitalize",
                        )}
                      >
                        {row.value}
                        <button
                          type="button"
                          onClick={() => goTo(row.step)}
                          className="text-[11.5px] font-normal text-primary hover:underline"
                        >
                          Edit
                        </button>
                      </dd>
                    </div>
                  ))}
                  <div className="flex flex-col gap-1.5 px-3.5 py-3">
                    <dt className="t-label text-muted">Idea</dt>
                    <dd className="line-clamp-5 whitespace-pre-line text-[12.5px] leading-relaxed text-muted">
                      {idea.trim()}
                    </dd>
                  </div>
                </dl>

                <div className="rounded-xl border border-primary/20 bg-primary-soft/50 p-4">
                  <p className="t-label text-primary">
                    {guided ? "IdeaForm will decide and produce" : "Extraction will produce"}
                  </p>
                  <ul className="mt-2 grid gap-2 sm:grid-cols-2">
                    {(guided
                      ? AUTO_DECIDES
                      : [
                          "Category and problem statement",
                          "Target users and key features",
                          "Typed, prioritised requirements",
                          "A list of what is still missing",
                        ]
                    ).map((item) => (
                      <li key={item} className="flex items-center gap-2 text-[12.5px] text-ink">
                        <Check className="size-3.5 shrink-0 text-success" />
                        {item}
                      </li>
                    ))}
                  </ul>
                </div>

                {error && (
                  <p
                    role="alert"
                    className="rounded-lg border border-danger/25 bg-danger-soft px-3 py-2 text-[12.5px] text-danger"
                  >
                    {error}
                  </p>
                )}
              </div>
            )}

            {/* ---- Actions ---- */}
            <div className="flex items-center justify-between gap-3 border-t border-line pt-4">
              <Button
                variant="secondary"
                onClick={() => setStep((value) => Math.max(0, value - 1))}
                disabled={step === 0 || busy}
              >
                <ArrowLeft className="size-4" /> Back
              </Button>

              {step < flow.length - 1 ? (
                <Button onClick={next} disabled={!canContinue}>
                  Continue <ArrowRight className="size-4" />
                </Button>
              ) : (
                <div className="flex flex-wrap items-center justify-end gap-2">
                  {!guided && (
                    <Button variant="ghost" onClick={() => submit("understand")} disabled={busy}>
                      Understand only, confirm first
                    </Button>
                  )}
                  <Button onClick={() => submit("analyse")} disabled={busy} size="md">
                    {busy ? (
                      <>
                        <Loader2 className="size-4 animate-spin" /> Starting…
                      </>
                    ) : (
                      <>
                        <Sparkles className="size-4" /> Run full analysis
                      </>
                    )}
                  </Button>
                </div>
              )}
            </div>
            {current === "review" && (
              <p className="-mt-2 text-right text-[11.5px] text-muted">
                {guided
                  ? "Full analysis runs every stage in the background (about 3–8 minutes) and shows its progress. Nothing needs your confirmation."
                  : "Full analysis runs every stage of the chosen help level in the background (about 3–8 minutes) and shows its progress. Or understand the idea first and confirm the requirements before going on."}
              </p>
            )}
          </div>
        </div>

        {/* ---------------- Right rail ---------------- */}
        <aside className="flex flex-col gap-4 lg:col-span-4">
          {guided && (
            <div className="rounded-xl border border-line bg-surface p-5 shadow-sm">
              <div className="mb-3 flex items-center gap-2">
                <ShieldCheck className="size-4 text-accent" />
                <h2 className="t-title text-ink">What IdeaForm decides for you</h2>
              </div>
              <p className="mb-3 text-[12px] leading-snug text-muted">
                You choose the category and describe the idea. Everything below is decided and kept up to date by
                IdeaForm, and each choice is listed on the understanding page.
              </p>
              <ul className="flex flex-col gap-2">
                {AUTO_DECIDES.map((item) => (
                  <li key={item} className="flex items-start gap-2.5 rounded-lg bg-surface-soft p-2">
                    <Check className="mt-0.5 size-4 shrink-0 text-success" />
                    <p className="text-[13px] text-ink">{item}</p>
                  </li>
                ))}
              </ul>
              <div className="mt-4 flex items-start gap-2 border-t border-line pt-3 text-muted">
                <Lock className="mt-0.5 size-3.5 shrink-0" />
                <p className="text-[11.5px] leading-tight">
                  Your idea is private to your workspace and is never shared publicly.
                </p>
              </div>
            </div>
          )}
          <div
            className={cn(
              "rounded-xl border border-line bg-surface p-5 shadow-sm",
              // writing tips only help someone who writes the full description themselves
              (guided || current === "expertise" || review) && "hidden",
            )}
          >
            <div className="mb-3 flex items-center justify-between">
              <span className="t-label text-muted">Description readiness</span>
              <span
                className={cn(
                  "rounded-full px-2 py-0.5 font-mono text-[10.5px] font-semibold",
                  density >= 75
                    ? "bg-success-soft text-success"
                    : density >= 45
                      ? "bg-warning-soft text-warning"
                      : "bg-surface-soft text-muted",
                )}
              >
                {readinessLabel}
              </span>
            </div>
            <div className="mb-2 flex items-baseline gap-2">
              <span className="t-section tabular text-ink">{density}%</span>
              <span className="text-[12px] text-muted">of prompt context density</span>
            </div>
            <div className="mb-4 h-2 w-full overflow-hidden rounded-full bg-surface-soft">
              <div
                className={cn(
                  "h-full rounded-full transition-all duration-300",
                  density >= 75 ? "bg-success" : density >= 45 ? "bg-warning" : "bg-primary",
                )}
                style={{ width: `${Math.max(3, density)}%` }}
              />
            </div>

            <div className="mb-3 flex items-center gap-2">
              <CircleHelp className="size-4 text-accent" />
              <h2 className="t-title text-ink">Tips for a clean extraction</h2>
            </div>
            <p className="mb-3 text-[12px] leading-snug text-muted">
              These four answers give the parser the most to work with.
            </p>
            <ul className="flex flex-col gap-2">
              {checks.map((check) => (
                <li
                  key={check.label}
                  className="flex items-start gap-2.5 rounded-lg bg-surface-soft p-2"
                >
                  {check.passed ? (
                    <Check className="mt-0.5 size-4 shrink-0 text-success" />
                  ) : (
                    <CircleHelp className="mt-0.5 size-4 shrink-0 text-muted" />
                  )}
                  <div>
                    <p className="text-[13px] font-medium text-ink">{check.label}</p>
                    <p className="text-[11.5px] leading-snug text-muted">{check.hint}</p>
                  </div>
                </li>
              ))}
            </ul>

            <div className="mt-4 flex items-start gap-2 border-t border-line pt-3 text-muted">
              <Lock className="mt-0.5 size-3.5 shrink-0" />
              <p className="text-[11.5px] leading-tight">
                Your idea is private to your workspace and is never shared publicly.
              </p>
            </div>
          </div>

          <div className="rounded-xl bg-surface-soft p-4">
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-1 text-[12px] font-semibold text-ink">
                <Sparkles className="size-3.5 text-primary" /> What runs next
              </span>
              <span className="font-mono text-[11px] text-muted">Full analysis</span>
            </div>
            <p className="mt-1.5 text-[12px] leading-snug text-muted">
              {guided
                ? "Creating the project stores your words. IdeaForm then writes the full specification and runs research, evaluation and the blueprint, and you can follow every step live."
                : "Creating the project stores version 1 of your text. Full analysis then runs understanding, research, evaluation and the blueprint for your help level, and you can follow every step live."}
            </p>
          </div>
        </aside>
      </div>
    </div>
  );
}
