import { existsSync } from "node:fs";
import { join } from "node:path";

import { ArrowRight, Briefcase, Check, Code, Cpu, UserRound, Wrench } from "lucide-react";
import Link from "next/link";

import { Logo } from "@/components/brand/Logo";
import { DEFAULT_BUST_SRC, PORTRAIT_SRC } from "@/components/landing/bust-sources";
import { EditorialHero } from "@/components/landing/EditorialHero";
import { Reveal, TiltSurface } from "@/components/landing/Reveal";
import { StagesScene, type Stage } from "@/components/landing/StagesScene";
import { buttonStyles } from "@/components/ui/button";
import { ThemeToggle } from "@/components/ui/theme-toggle";
import { APP_NAME, DISCLAIMER, TAGLINE } from "@/lib/constants";

import "./landing.css";

const stages: Stage[] = [
  {
    title: "Describe",
    body: "Write the idea the way you would say it out loud. No template, no jargon.",
  },
  {
    title: "Understand",
    body: "Category, problem, users, features and typed requirements. Technical users confirm each one; if you are not technical, IdeaForm fills the gaps itself and lists every choice it made.",
  },
  {
    title: "Research",
    body: "Sources searched for your requirements, not for one keyword. Only the passages that serve them are kept, and what the evidence says you are missing becomes a requirement.",
  },
  {
    title: "Evaluate",
    body: "Six scored dimensions with evidence, confidence, risks and a devil's advocate. Accept an improvement and see exactly what moved.",
  },
  {
    title: "Blueprint",
    body: "PRD, UI/UX, architecture and ER diagrams, API specification and a roadmap; for a business, also a startup launch plan with local incubators, funding and registration steps. Regenerate or edit any section on its own.",
  },
];

// Illustrative output only; labelled as an example on the page.
const exampleDimensions = [
  { label: "Technical feasibility", score: 72 },
  { label: "Market opportunity", score: 64 },
  { label: "Competition", score: 45 },
  { label: "Business model", score: 58 },
  { label: "Resource requirements", score: 66 },
  { label: "Execution complexity", score: 52 },
];

const categories = [
  { title: "Business", icon: Briefcase, body: "Marketplaces, services and go-to-market ideas.", note: "Competition, margins, demand" },
  { title: "Software", icon: Code, body: "Apps, tools and information systems.", note: "Feasibility, scope, stack" },
  { title: "Technology", icon: Cpu, body: "Algorithms, hardware and infrastructure.", note: "Novelty, risk, resources" },
];

const modes = [
  {
    title: "I'm not technical",
    icon: UserRound,
    lead: "Describe what you want to build. IdeaForm does the rest.",
    points: [
      "Writes the full specification, including security and privacy",
      "Adds what the research shows you need",
      "Improves the idea itself and keeps the best version",
      "For a business: a launch plan with local incubators and funding",
    ],
  },
  {
    title: "I'm technical",
    icon: Wrench,
    lead: "Stay in control of every requirement and change.",
    points: [
      "Confirm or edit each extracted requirement",
      "Accept research suggestions one by one, with their source",
      "Apply the improvement plan whole, or leave parts out",
      "Schema, API, architecture and roadmap you can regenerate",
    ],
  },
];

const principles = [
  {
    title: "Evidence or a label",
    body: "Every claim is a verified fact with a source, an assumption, or an AI suggestion. You always know which.",
  },
  {
    title: "Choices you can see",
    body: "What your idea does not say is either listed as missing, or, if you let IdeaForm decide, filled in and shown as a decision you can change.",
  },
  {
    title: "Evidence that fits your plan",
    body: "Research reads documents for your requirements and keeps only the sentences that serve them, each linked to its source.",
  },
  {
    title: "Versions you can compare",
    body: "Each improvement creates a new version. Scores are re-run and every change states its reason.",
  },
];

/** Your own portrait when the file is there, else the built-in bust (saves a failed request). */
function bustSource(): string {
  return existsSync(join(process.cwd(), "public", PORTRAIT_SRC)) ? PORTRAIT_SRC : DEFAULT_BUST_SRC;
}

export default function LandingPage() {
  return (
    <div className="bg-canvas">
      {/* the editorial headline face, loaded on this page only */}
      <link
        rel="stylesheet"
        precedence="default"
        href="https://fonts.googleapis.com/css2?family=Gloock&display=swap"
      />

      {/* ---------------- Nav ---------------- */}
      <header className="fixed inset-x-0 top-0 z-50 bg-canvas/70 backdrop-blur-md">
        <div className="mx-auto grid w-full max-w-[1180px] grid-cols-[1fr_auto] items-center gap-4 px-5 py-4 sm:px-8 md:grid-cols-[1fr_auto_1fr]">
          <Logo href="/" size="size-10" className="justify-self-start" />
          <nav className="hidden items-center gap-7 text-[13px] text-muted md:flex">
            <a className="transition-colors duration-150 hover:text-ink" href="#stages">Stages</a>
            <a className="transition-colors duration-150 hover:text-ink" href="#modes">Who it is for</a>
            <a className="transition-colors duration-150 hover:text-ink" href="#evaluation">Evaluation</a>
            <a className="transition-colors duration-150 hover:text-ink" href="#principles">Principles</a>
          </nav>
          <div className="flex items-center gap-1 justify-self-end sm:gap-2">
            <ThemeToggle />
            <Link href="/login" className={buttonStyles("ghost", "sm")}>
              Sign in
            </Link>
            <Link href="/register" className={buttonStyles("solid", "md", "rounded-full px-4 font-semibold sm:px-5")}>
              Start a project
            </Link>
          </div>
        </div>
      </header>

      <main>
        <EditorialHero imageSrc={bustSource()} />
        <StagesScene stages={stages} />

        {/* ---------------- Two ways to work ---------------- */}
        <section id="modes" className="border-t border-line">
          <div className="mx-auto w-full max-w-[1180px] px-5 py-24 sm:px-8">
            <Reveal className="grid items-end gap-6 lg:grid-cols-[1fr_1fr]">
              <div>
                <p className="t-label text-primary">Two ways to work</p>
                <h2 className="mt-1.5 max-w-[20ch] text-[clamp(1.75rem,3.4vw,2.6rem)] font-semibold leading-[1.08] tracking-[-0.03em] text-ink">
                  Built for founders and for engineers.
                </h2>
              </div>
              <p className="max-w-[52ch] t-body text-muted lg:justify-self-end">
                Choose when you start a project and switch at any time. Both get the same research,
                scores and blueprint; only who makes the decisions changes.
              </p>
            </Reveal>
            <Reveal delay={100} className="mt-10 grid gap-4 md:grid-cols-2">
              {modes.map((mode) => (
                <div key={mode.title} className="if-card flex flex-col gap-4 p-6" data-fx>
                  <div className="flex items-center gap-3">
                    <span className="grid size-10 place-items-center rounded-lg bg-primary-soft text-primary">
                      <mode.icon className="size-5" />
                    </span>
                    <h3 className="t-title text-ink">{mode.title}</h3>
                  </div>
                  <p className="text-[15px] leading-relaxed text-ink/85">{mode.lead}</p>
                  <ul className="flex flex-col gap-2 border-t border-line pt-4">
                    {mode.points.map((point) => (
                      <li key={point} className="flex items-start gap-2 text-[13.5px] leading-snug text-ink/85">
                        <Check className="mt-0.5 size-4 shrink-0 text-success" /> {point}
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </Reveal>
          </div>
        </section>

        {/* ---------------- Evaluation preview ---------------- */}
        <section id="evaluation" className="border-t border-line">
          <div className="mx-auto grid w-full max-w-[1180px] items-center gap-14 px-5 py-28 sm:px-8 lg:grid-cols-[0.9fr_1.1fr]">
            <Reveal className="flex flex-col gap-5">
              <p className="t-label text-primary">Evaluation</p>
              <h2 className="text-[clamp(2rem,4.2vw,3.25rem)] font-semibold leading-[1.04] tracking-[-0.035em] text-ink">
                Scores that show their working.
              </h2>
              <p className="max-w-[44ch] t-body text-muted">
                Each dimension carries a confidence level, the passages it relied on, and the
                assumptions it could not verify. Low evidence lowers confidence instead of
                inflating certainty.
              </p>
              <Link href="/register" className={buttonStyles("secondary", "md", "w-fit")}>
                Evaluate an idea <ArrowRight className="size-4" />
              </Link>
            </Reveal>

            <Reveal delay={120}>
              <TiltSurface>
                <div className="if-card p-6 shadow-e3">
                  <div className="flex items-start justify-between gap-4">
                    <div>
                      <p className="t-label text-muted">Example output</p>
                      <p className="mt-1 t-title text-ink">Tutor Match · v2</p>
                    </div>
                    <div className="text-right">
                      <p className="font-display text-[40px] font-semibold leading-none tabular text-ink">60</p>
                      <p className="mt-1 font-mono text-[11px] text-success">+4 vs v1</p>
                    </div>
                  </div>
                  <ul className="mt-6 flex flex-col gap-3.5">
                    {exampleDimensions.map((dim) => (
                      <li key={dim.label} className="grid grid-cols-[1fr_auto] items-center gap-x-4 gap-y-1.5">
                        <span className="text-[12.5px] text-ink">{dim.label}</span>
                        <span className="font-mono text-[12px] tabular text-muted">{dim.score}</span>
                        <span className="col-span-2 h-1.5 overflow-hidden rounded-full bg-surface-soft">
                          <span
                            className="grow-x block h-full rounded-full bg-gradient-to-r from-brand-copper to-brand-teal"
                            style={{ "--v": dim.score / 100 } as React.CSSProperties}
                          />
                        </span>
                      </li>
                    ))}
                  </ul>
                  <div className="mt-6 flex flex-wrap gap-2 border-t border-line pt-4 text-[11px]">
                    <span className="rounded-full bg-success-soft px-2.5 py-0.5 font-medium text-success">Verified fact · E3</span>
                    <span className="rounded-full bg-warning-soft px-2.5 py-0.5 font-medium text-warning">Assumption</span>
                    <span className="rounded-full bg-info-soft px-2.5 py-0.5 font-medium text-info">AI suggestion</span>
                  </div>
                </div>
              </TiltSurface>
            </Reveal>
          </div>
        </section>

        {/* ---------------- Categories ---------------- */}
        <section className="border-t border-line">
          <div className="mx-auto w-full max-w-[1180px] px-5 py-24 sm:px-8">
            <Reveal>
              <p className="t-label text-primary">Three kinds of idea</p>
              <h2 className="mt-1.5 max-w-[24ch] text-[clamp(1.75rem,3.4vw,2.6rem)] font-semibold leading-[1.08] tracking-[-0.03em] text-ink">
                Each one gets the questions it deserves.
              </h2>
            </Reveal>
            <Reveal delay={100} className="mt-12 grid border-t border-line md:grid-cols-3">
              {categories.map((category, index) => (
                <div
                  key={category.title}
                  className="group flex flex-col gap-4 border-b border-line py-8 md:border-b-0 md:border-l md:px-8 md:first:border-l-0 md:first:pl-0"
                >
                  <div className="flex items-center justify-between">
                    <category.icon className="size-5 text-muted transition-colors duration-150 group-hover:text-primary" />
                    <span className="font-mono text-[11px] text-muted/70">0{index + 1}</span>
                  </div>
                  <h3 className="text-[clamp(1.75rem,3vw,2.25rem)] font-semibold tracking-[-0.035em] text-ink">
                    {category.title}
                  </h3>
                  <p className="t-body text-muted">{category.body}</p>
                  <p className="mt-auto font-mono text-[11.5px] text-muted">{category.note}</p>
                </div>
              ))}
            </Reveal>
          </div>
        </section>

        {/* ---------------- Principles ---------------- */}
        <section id="principles" className="border-t border-line bg-surface">
          <div className="mx-auto grid w-full max-w-[1180px] gap-12 px-5 py-24 sm:px-8 lg:grid-cols-[0.8fr_1.2fr]">
            <Reveal className="lg:sticky lg:top-28 lg:self-start">
              <p className="t-label text-primary">Why it feels different</p>
              <h2 className="mt-1.5 max-w-[16ch] text-[clamp(1.75rem,3.4vw,2.6rem)] font-semibold leading-[1.08] tracking-[-0.03em] text-ink">
                Structure you can inspect, not prose you have to trust.
              </h2>
            </Reveal>
            <Reveal delay={100}>
              <ol className="flex flex-col">
                {principles.map((item, index) => (
                  <li key={item.title} className="grid grid-cols-[3rem_1fr] gap-4 border-t border-line py-6 last:border-b">
                    <span className="font-mono text-[12px] text-muted">0{index + 1}</span>
                    <div className="flex flex-col gap-1.5">
                      <h3 className="t-title text-ink">{item.title}</h3>
                      <p className="max-w-[56ch] t-body text-muted">{item.body}</p>
                    </div>
                  </li>
                ))}
              </ol>
            </Reveal>
          </div>
        </section>

        {/* ---------------- CTA ---------------- */}
        <section className="border-t border-line">
          <Reveal className="mx-auto flex w-full max-w-[1180px] flex-col items-center px-5 py-28 text-center sm:px-8">
            <h2 className="max-w-[18ch] text-[clamp(2.25rem,6vw,4.75rem)] font-semibold leading-[1] tracking-[-0.045em] text-ink">
              Your idea deserves a real answer.
            </h2>
            <p className="mt-5 max-w-[44ch] t-body text-muted">
              Describe it once. Get the structure, the evidence, the scores and a blueprint you can build from.
            </p>
            <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
              <Link href="/register" className={buttonStyles("primary", "lg")}>
                Start your project <ArrowRight className="size-4" />
              </Link>
              <Link href="/login" className={buttonStyles("secondary", "lg")}>
                I already have an account
              </Link>
            </div>
          </Reveal>
        </section>
      </main>

      {/* ---------------- Footer ---------------- */}
      <footer className="overflow-hidden border-t border-line bg-surface">
        <div className="mx-auto flex w-full max-w-[1180px] flex-col gap-6 px-5 pt-12 sm:px-8 md:flex-row md:items-start md:justify-between">
          <div className="flex max-w-sm flex-col gap-3">
            <Logo href="/" />
            <p className="text-[12.5px] leading-relaxed text-muted">
              {TAGLINE}. An evidence-first idea analysis workspace.
            </p>
          </div>
          <div className="grid grid-cols-2 gap-x-10 gap-y-2 text-[12.5px] text-muted sm:grid-cols-3">
            <a className="transition-colors duration-150 hover:text-ink" href="#stages">Stages</a>
            <a className="transition-colors duration-150 hover:text-ink" href="#evaluation">Evaluation</a>
            <a className="transition-colors duration-150 hover:text-ink" href="#principles">Principles</a>
            <Link className="transition-colors duration-150 hover:text-ink" href="/login">Sign in</Link>
            <Link className="transition-colors duration-150 hover:text-ink" href="/register">Create account</Link>
          </div>
        </div>
        <div className="mx-auto w-full max-w-[1180px] px-5 sm:px-8">
          <p className="mt-10 rounded-lg border border-line bg-canvas px-4 py-3 text-[11.5px] leading-relaxed text-muted">
            {DISCLAIMER} Every project exports as PDF, Word, Markdown or a ZIP package.
          </p>
        </div>
        <p
          aria-hidden="true"
          className="outline-word mt-6 select-none text-center text-[19vw] font-extrabold leading-[0.78] tracking-[-0.06em]"
        >
          {APP_NAME.toUpperCase()}
        </p>
        <p className="mx-auto w-full max-w-[1180px] px-5 pb-8 pt-4 text-[11px] text-muted/70 sm:px-8">
          © {new Date().getFullYear()} {APP_NAME}. All rights reserved.
        </p>
      </footer>
    </div>
  );
}
