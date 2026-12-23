"use client";

import { Check, Minus, Plus, Undo2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/field";
import { ASSUMPTION_MARK, promptStats, type PromptReview } from "@/lib/prompt";
import { cn } from "@/lib/utils";

/**
 * Shown under the idea once "Improve prompt" has filled it in: what the text covers now, what
 * IdeaForm assumed, and the few things only the user can answer. The text itself stays the
 * single thing that is edited and sent.
 */
export function PromptReviewPanel({
  text,
  review,
  onAnswer,
  onAddAnswers,
  onRestore,
}: {
  text: string;
  review: PromptReview;
  onAnswer: (question: string, answer: string) => void;
  onAddAnswers: () => void;
  onRestore: () => void;
}) {
  const stats = promptStats(text, review.areas);
  const answered = review.questions.filter((q) => review.answers[q.question]?.trim()).length;

  return (
    <section aria-label="Improved prompt" className="flex flex-col gap-4 rounded-lg bg-surface-soft p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1 basis-72">
          <h2 className="t-sub text-ink">
            {stats.covered} of {stats.areas.length} areas have details
          </h2>
          <p className="mt-0.5 text-[12.5px] leading-snug text-muted">
            {stats.assumptions > 0
              ? `${stats.assumptions} ${stats.assumptions === 1 ? "line is" : "lines are"} marked ${ASSUMPTION_MARK}: IdeaForm chose ${stats.assumptions === 1 ? "it" : "them"}, not you. Change or delete what is wrong, or remove the mark to confirm a line.`
              : "Every line is in your own words or confirmed by you."}
          </p>
        </div>
        <Button type="button" variant="secondary" size="sm" onClick={onRestore}>
          <Undo2 className="size-3.5" /> Restore my words
        </Button>
      </div>

      <ul className="flex flex-wrap gap-x-4 gap-y-1.5">
        {stats.areas.map((area) => (
          <li
            key={area.key}
            className={cn("flex items-center gap-1.5 text-[12px]", area.covered ? "text-ink" : "text-muted")}
          >
            {area.covered ? (
              <Check className="size-3.5 text-success" />
            ) : (
              <Minus className="size-3.5" />
            )}
            {area.label}
            {!area.covered && <span className="sr-only">(no details)</span>}
          </li>
        ))}
      </ul>

      {review.questions.length > 0 && (
        <div className="flex flex-col gap-3 border-t border-line pt-4">
          <div>
            <h3 className="text-[14px] font-medium text-ink">Only you can answer these</h3>
            <p className="text-[12px] text-muted">Optional. Answer what you know; the rest stays an open question.</p>
          </div>
          {review.questions.map((q) => (
            <label key={q.question} className="flex flex-col gap-1.5">
              <span className="text-[13px] font-medium text-ink">{q.question}</span>
              {q.why && <span className="text-[12px] leading-snug text-muted">{q.why}</span>}
              <Input
                value={review.answers[q.question] ?? ""}
                maxLength={300}
                onChange={(event) => onAnswer(q.question, event.target.value)}
                className="h-10 text-[13px]"
              />
            </label>
          ))}
          <Button
            type="button"
            variant="secondary"
            size="sm"
            className="self-start"
            onClick={onAddAnswers}
            disabled={answered === 0}
          >
            <Plus className="size-3.5" /> Add answers to the prompt
          </Button>
        </div>
      )}
    </section>
  );
}
