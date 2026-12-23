import type { CSSProperties } from "react";

import { AssistantBust } from "./AssistantBust";
import { WorkMarquee } from "./WorkMarquee";

const HEADLINE = ["Bring the", "rough idea.", "Leave with", "the plan."];

/**
 * Landing hero in three layers, back to front: the band of work cards, the assistant bust with
 * liquid running over it, and the headline.
 */
export function EditorialHero() {
  return (
    <section className="ed-hero if-dark-scope" aria-labelledby="hero-title">
      <h1 id="hero-title" className="ed-title">
        <span className="sr-only">{HEADLINE.join(" ")}</span>
        {HEADLINE.map((line, i) => (
          <span key={line} className="ed-line" aria-hidden="true">
            <span style={{ "--i": i } as CSSProperties}>{line}</span>
          </span>
        ))}
      </h1>

      <div className="ed-scene">
        <WorkMarquee />
        <AssistantBust />
      </div>
    </section>
  );
}
