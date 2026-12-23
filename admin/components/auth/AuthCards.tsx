"use client";

import { useCallback, useEffect, useState, type ReactNode } from "react";

import { cn } from "@/lib/utils";

/**
 * Sliding cards on the admin sign-in panel: four jobs the portal is for. They advance every
 * 5 seconds, pause while hovered or focused, and stay still under reduced motion. The page is
 * public, so nothing here is real data: every card is a fixed drawing labelled "Example".
 */

const glass = "fill-white/10 stroke-white/20";

const UsersArt = () => (
  <>
    {(
      [
        ["AK", "Ayesha", "Pro", 0.72, false],
        ["BR", "Bilal", "Free", 0.94, true],
        ["SN", "Sana", "Team", 0.38, false],
      ] as const
    ).map(([initials, name, plan, used, near], i) => (
      <g key={name} transform={`translate(28 ${26 + i * 62})`}>
        <rect width="344" height="52" rx="12" className={glass} />
        <circle cx="28" cy="26" r="15" className={near ? "fill-brand-copper/30" : "fill-brand-teal/30"} />
        <text x="28" y="30" textAnchor="middle" fontSize="11" fontWeight="600" className="fill-white">{initials}</text>
        <text x="54" y="31" fontSize="14" fontWeight="500" className="fill-white">{name}</text>
        <rect x="122" y="15" width="48" height="22" rx="11" className="fill-white/10" />
        <text x="146" y="30" textAnchor="middle" fontSize="11.5" className="fill-white/80">{plan}</text>
        <rect x="190" y="23" width="96" height="6" rx="3" className="fill-white/15" />
        <rect x="190" y="23" width={96 * used} height="6" rx="3" className={near ? "fill-brand-copper" : "fill-brand-teal"} />
        <text x="328" y="30" textAnchor="end" fontSize="12" className={near ? "fill-brand-copper" : "fill-white/80"}>
          {Math.round(used * 100)}%
        </text>
      </g>
    ))}
  </>
);

const TicketsArt = () => (
  <>
    <path d="M42 44 H232 a14 14 0 0 1 14 14 V88 a14 14 0 0 1 -14 14 H72 L52 118 V102 H42 a14 14 0 0 1 -14 -14 V58 a14 14 0 0 1 14 -14Z" className={glass} />
    <text x="46" y="69" fontSize="13" className="fill-white">My export has been stuck</text>
    <text x="46" y="88" fontSize="13" className="fill-white">since this morning.</text>
    <path d="M178 134 H358 a14 14 0 0 1 14 14 V170 a14 14 0 0 1 -14 14 V200 L338 184 H178 a14 14 0 0 1 -14 -14 V148 a14 14 0 0 1 14 -14Z" className="fill-brand-teal/20 stroke-brand-teal" />
    <text x="182" y="164" fontSize="13" className="fill-white">Fixed. Please try it again.</text>
    <circle cx="318" cy="72" r="32" fill="none" strokeWidth="6" className="stroke-white/15" />
    <circle cx="318" cy="72" r="32" fill="none" strokeWidth="6" strokeLinecap="round" strokeDasharray="66 202" transform="rotate(-90 318 72)" className="stroke-brand-copper" />
    <text x="318" y="77" textAnchor="middle" fontSize="15" fontWeight="700" className="fill-white">2 h</text>
    <text x="28" y="164" fontSize="12" className="fill-white/60">Answered in time</text>
  </>
);

const RunsArt = () => (
  <>
    {(
      [
        ["Laundry pickup", "Completed", "done"],
        ["Campus coffee", "Failed", "failed"],
        ["Tutor finder", "Running", "running"],
      ] as const
    ).map(([project, label, state], i) => (
      <g key={project} transform={`translate(28 ${26 + i * 62})`}>
        <rect width="344" height="52" rx="12" className={state === "failed" ? "fill-brand-copper/15 stroke-brand-copper" : glass} />
        <circle cx="28" cy="26" r="12" fill="none" strokeWidth="2.5" className={state === "failed" ? "stroke-brand-copper" : state === "running" ? "stroke-white/20" : "stroke-brand-teal"} />
        {state === "done" && <path d="M22.5 26.5 L26.5 30.5 L34 22.5" fill="none" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" className="stroke-brand-teal" />}
        {state === "failed" && <path d="M24 22 L32 30 M32 22 L24 30" fill="none" strokeWidth="2.2" strokeLinecap="round" className="stroke-brand-copper" />}
        {state === "running" && <path d="M28 14 A12 12 0 0 1 28 38" fill="none" strokeWidth="2.5" strokeLinecap="round" className="stroke-brand-teal" />}
        <text x="54" y="23" fontSize="14" fontWeight="500" className="fill-white">{project}</text>
        <text x="54" y="41" fontSize="12" className={state === "failed" ? "fill-brand-copper" : "fill-white/70"}>{label}</text>
        {state !== "done" && (
          <>
            <rect x="264" y="13" width="66" height="26" rx="8" className={state === "failed" ? "fill-white" : "fill-white/10 stroke-white/25"} />
            <text x="297" y="30.5" textAnchor="middle" fontSize="12.5" fontWeight="600" className={state === "failed" ? "fill-brand-navy" : "fill-white"}>
              {state === "failed" ? "Retry" : "Cancel"}
            </text>
          </>
        )}
      </g>
    ))}
  </>
);

const AuditArt = () => (
  <>
    <path d="M42 42 V188" strokeWidth="1.5" className="stroke-white/25" />
    {(
      [
        ["09:14", "Plan changed", "Free to Pro", false],
        ["10:02", "Account suspended", "Reason recorded", true],
        ["11:37", "Role updated", "Support Agent", false],
      ] as const
    ).map(([time, action, detail, risky], i) => (
      <g key={time} transform={`translate(0 ${24 + i * 64})`}>
        <circle cx="42" cy="26" r="6" className={risky ? "fill-brand-copper" : "fill-brand-teal"} />
        <rect x="64" width="308" height="52" rx="12" className={glass} />
        <text x="80" y="22" fontSize="14" fontWeight="500" className="fill-white">{action}</text>
        <text x="80" y="40" fontSize="12" className="fill-white/65">{detail}</text>
        <text x="356" y="31" textAnchor="end" fontSize="12" className="fill-white/65 font-mono">{time}</text>
      </g>
    ))}
  </>
);

type Card = { step: string; title: string; text: string; art: ReactNode };

const CARDS: Card[] = [
  { step: "Users", title: "Every account in one place", text: "Find anyone, see their plan and usage, and set their limits.", art: <UsersArt /> },
  { step: "Tickets", title: "Answer before the deadline", text: "Support requests are ordered by how soon each one needs a reply.", art: <TicketsArt /> },
  { step: "Runs", title: "Catch a failed run early", text: "Analyses and research jobs across all users, with a retry when one fails.", art: <RunsArt /> },
  { step: "Audit log", title: "Every change has a name on it", text: "Who did what, when and why. Entries cannot be edited or removed.", art: <AuditArt /> },
];

export function AuthCards() {
  const [index, setIndex] = useState(0);
  const [paused, setPaused] = useState(false);

  const go = useCallback((next: number) => setIndex((next + CARDS.length) % CARDS.length), []);

  useEffect(() => {
    if (paused || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const timer = window.setTimeout(() => go(index + 1), 5000);
    return () => window.clearTimeout(timer);
  }, [index, paused, go]);

  return (
    <div
      className="relative z-10 mx-auto flex w-full max-w-[400px] flex-col items-center gap-3"
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={() => setPaused(false)}
      role="region"
      aria-roledescription="carousel"
      aria-label="What the admin portal is for"
    >
      <div className="w-full overflow-hidden rounded-[22px]">
        <div
          className="flex transition-transform duration-500 ease-out-soft"
          style={{ transform: `translateX(-${index * 100}%)` }}
        >
          {CARDS.map((card, i) => (
            <article
              key={card.step}
              aria-roledescription="slide"
              aria-label={`${i + 1} of ${CARDS.length}: ${card.step}`}
              aria-hidden={i !== index}
              className="w-full shrink-0 overflow-hidden rounded-[22px] border border-white/15 bg-brand-navy/55 shadow-e3 backdrop-blur-xl"
            >
              <div className="relative h-[200px] border-b border-white/10 xl:h-[230px]">
                <svg viewBox="0 0 400 230" className="absolute inset-0 size-full" aria-hidden="true">
                  {card.art}
                </svg>
              </div>
              <div className="flex flex-col gap-1.5 px-5 pb-5 pt-4">
                <p className="font-mono text-[11px] font-medium uppercase tracking-[0.14em] text-brand-teal">{card.step}</p>
                <h2 className="text-[20px] font-bold leading-tight tracking-[-0.02em] text-white">{card.title}</h2>
                <p className="text-[13px] leading-relaxed text-white/75">{card.text}</p>
                <p className="font-mono text-[10px] uppercase tracking-[0.14em] text-white/60">Example</p>
              </div>
            </article>
          ))}
        </div>
      </div>

      {/* the dots are small, the buttons around them are not */}
      <div className="flex items-center">
        {CARDS.map((card, i) => (
          <button
            key={card.step}
            type="button"
            onClick={() => go(i)}
            aria-label={`Show ${card.step}`}
            aria-current={i === index}
            className="group grid h-6 min-w-6 place-items-center rounded-full px-1 focus-visible:outline-2 focus-visible:outline-white"
          >
            <span
              className={cn(
                "h-2 rounded-full transition-colors duration-200 ease-out-soft",
                i === index ? "w-7 bg-brand-copper" : "w-2 bg-white/35 group-hover:bg-white/60",
              )}
            />
          </button>
        ))}
      </div>
    </div>
  );
}
