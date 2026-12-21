"use client";

import { ArrowRight, Pause, Play } from "lucide-react";
import Link from "next/link";
import { useState, type CSSProperties } from "react";

import { buttonStyles } from "@/components/ui/button";

import { AssistantBust } from "./AssistantBust";
import { AssistantStatus } from "./AssistantStatus";
import { WorkMarquee } from "./WorkMarquee";

/*
 * TO USE YOUR OWN PORTRAIT: save a transparent PNG as `frontend/public/assistant-bust.png`.
 * Nothing in the code changes: it gets the same liquid, mask and cursor tracking. Without that
 * file the built-in layered drawing `public/assistant-bust.svg` is shown.
 *
 * Image generation prompt for that PNG:
 * "Front-facing studio portrait bust of a sleek, futuristic humanoid AI assistant (head and upper
 * shoulders only, cropped cleanly at the chest), looking straight ahead into the camera. Sculpted
 * matte-porcelain and brushed-metal textures with subtle glowing cyan-and-amber neural seam lines,
 * calm intelligent expression, dramatic soft editorial studio rim lighting, isolated on a
 * completely transparent background (alpha channel PNG), centered composition, 8k photorealistic
 * 3D render."
 */

const HEADLINE = ["Bring the", "rough idea.", "Leave with", "the plan."];

/**
 * Landing hero in three layers, back to front: the band of work cards, the assistant bust with
 * liquid running over it, and the type and controls.
 */
export function EditorialHero({ imageSrc }: { imageSrc?: string }) {
  const [paused, setPaused] = useState(false);

  return (
    <section className="ed-hero" aria-labelledby="hero-title">
      <h1 id="hero-title" className="ed-title">
        <span className="sr-only">{HEADLINE.join(" ")}</span>
        {HEADLINE.map((line, i) => (
          <span key={line} className="ed-line" aria-hidden="true">
            <span style={{ "--i": i } as CSSProperties}>{line}</span>
          </span>
        ))}
      </h1>

      <p className="ed-summary">
        Cited research, six scores and a blueprint to build from.
      </p>

      <div className="ed-cta">
        <Link href="/register" className={buttonStyles("primary", "lg", "h-12 rounded-full px-6 text-[15px]")}>
          Start a project <ArrowRight className="size-4" />
        </Link>
      </div>

      <div className="ed-status">
        <AssistantStatus />
        <button
          type="button"
          className="ed-pause"
          aria-label={paused ? "Play the animation" : "Pause the animation"}
          onClick={() => setPaused((value) => !value)}
        >
          {paused ? <Play className="size-4" /> : <Pause className="size-4" />}
        </button>
      </div>

      <div className="ed-scene">
        <WorkMarquee paused={paused} />
        <AssistantBust imageSrc={imageSrc} paused={paused} />
      </div>
    </section>
  );
}
