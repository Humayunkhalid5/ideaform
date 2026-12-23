import { ArrowRight, Check, CircleHelp, FileText, Quote } from "lucide-react";
import type { CSSProperties, ReactNode } from "react";

/*
 * The stream of cards that floats up behind the figure. Each card shows what one part of the product
 * hands over. Cards with invented content (the sample idea "Tutor Match") are marked "Example";
 * their scores match the evaluation preview further down the page.
 */

const bars = [72, 64, 45, 58, 66, 52];

const cards: { step: string; example?: boolean; body: ReactNode }[] = [
  {
    step: "Describe",
    example: true,
    body: (
      <p className="work-lead">
        “Students find a tutor for one hard topic, tonight, and pay per session.”
      </p>
    ),
  },
  {
    step: "Understand",
    example: true,
    body: (
      <ul>
        <li><Check className="text-success" /> Search tutors by topic</li>
        <li><Check className="text-success" /> Book a session for today</li>
        <li><CircleHelp className="text-warning" /> Missing: verify the tutors</li>
      </ul>
    ),
  },
  {
    step: "Research",
    example: true,
    body: (
      <>
        <p className="work-line"><Quote className="text-primary" /> <strong>Study on peer tutoring</strong></p>
        <p className="work-note">One passage kept as evidence E1. It supports “Search tutors by topic”.</p>
      </>
    ),
  },
  {
    step: "Evaluate",
    example: true,
    body: (
      <div className="work-score">
        <p>60<span>/100</span></p>
        <div aria-hidden="true">
          {bars.map((score) => (
            <i key={score} style={{ "--v": score / 100 } as CSSProperties} />
          ))}
        </div>
        <p className="work-note">Six dimensions, each with its evidence</p>
      </div>
    ),
  },
  {
    step: "Claim labels",
    body: (
      <div className="work-chips">
        <span className="bg-success-soft text-success">Verified fact</span>
        <span className="bg-warning-soft text-warning">Assumption</span>
        <span className="bg-info-soft text-info">AI suggestion</span>
        <p className="work-note">Every claim says which one it is.</p>
      </div>
    ),
  },
  {
    step: "Devil’s advocate",
    example: true,
    body: <p className="work-lead">“After one session, why would they not arrange the next one directly?”</p>,
  },
  {
    step: "Improve",
    example: true,
    body: (
      <>
        <p className="work-delta">56 <ArrowRight aria-label="to" /> 60</p>
        <p className="work-note">Version 2 adds tutor checks. Each change states its reason.</p>
      </>
    ),
  },
  {
    step: "Blueprint",
    body: (
      <ul>
        <li><FileText className="text-primary" /> Product requirements</li>
        <li><FileText className="text-primary" /> Architecture and API</li>
        <li><FileText className="text-primary" /> Roadmap</li>
      </ul>
    ),
  },
  {
    step: "Export",
    body: (
      <>
        <p className="work-lead">PDF, Word, Markdown or a ZIP</p>
        <p className="work-note">The whole project, ready to share.</p>
      </>
    ),
  },
];

function Run({ copy = false }: { copy?: boolean }) {
  return (
    <ul className="work-run" aria-hidden={copy || undefined}>
      {cards.map(({ step, example, body }) => (
        <li key={step} className="work-slot">
          <div className="work-card">
            <p className="work-head">
              {step}
              {example && <span>Example</span>}
            </p>
            {body}
          </div>
        </li>
      ))}
    </ul>
  );
}

/**
 * Three identical runs in a row, moved by exactly one run, so the loop has no seam and the tilted
 * band still reaches past both edges of a very wide screen. The band's slope is in landing.css.
 */
export function WorkMarquee() {
  return (
    <div className="work-band">
      <div className="work-track">
        <Run />
        <Run copy />
        <Run copy />
      </div>
    </div>
  );
}
