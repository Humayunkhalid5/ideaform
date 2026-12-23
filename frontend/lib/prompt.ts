import type { ImprovedPrompt, PromptQuestion } from "./types";

/** The mark every detail carries that the user did not state (services/nlp/provenance.py). */
export const ASSUMPTION_MARK = "(assumption)";
const OPEN_QUESTIONS = "Open questions";

/** What the page remembers about an improved prompt while the user edits the text itself. */
export type PromptReview = {
  original: string;
  areas: ImprovedPrompt["areas"];
  questions: PromptQuestion[];
  answers: Record<string, string>;
};

const isBullet = (line: string) => /^\s*[-*•]\s+\S/.test(line);
const isHeading = (line: string, label: string) =>
  line.trim().replace(/:$/, "").toLowerCase() === label.toLowerCase();

/** Index of the heading and of the line after its last bullet, or null when it is not there. */
function section(lines: string[], label: string): { start: number; end: number } | null {
  const start = lines.findIndex((line) => isHeading(line, label));
  if (start < 0) return null;
  let end = start + 1;
  while (end < lines.length && isBullet(lines[end])) end += 1;
  return { start, end };
}

/** Counted from the text as it is now, so it follows the user's edits. */
export function promptStats(text: string, areas: ImprovedPrompt["areas"]) {
  const lines = text.split("\n");
  const covered = areas.map((area) => {
    const found = section(lines, area.label);
    return { ...area, covered: found !== null && found.end > found.start + 1 };
  });
  return {
    areas: covered,
    covered: covered.filter((area) => area.covered).length,
    assumptions: lines.filter((line) => line.toLowerCase().includes(ASSUMPTION_MARK)).length,
  };
}

/** Move each answered question out of "Open questions" into its section, as the user's own words. */
export function applyAnswers(text: string, review: PromptReview): string {
  let lines = text.split("\n");
  for (const item of review.questions) {
    const answer = (review.answers[item.question] ?? "").replace(/\s+/g, " ").trim();
    if (!answer) continue;
    lines = lines.filter((line) => !(isBullet(line) && line.replace(/^\s*[-*•]\s+/, "").trim() === item.question));
    const line = `- ${item.question} ${answer}`;
    const target = section(lines, item.area_label);
    if (target) {
      lines.splice(target.end, 0, line);
    } else {
      const open = section(lines, OPEN_QUESTIONS);
      lines.splice(open ? open.start : lines.length, 0, ...(open ? [] : [""]), item.area_label, line, ...(open ? [""] : []));
    }
  }
  const open = section(lines, OPEN_QUESTIONS);
  if (open && open.end === open.start + 1) lines.splice(open.start, 1); // every question is answered
  return lines.join("\n").replace(/\n{3,}/g, "\n\n").trim();
}
