"use client";

import { useCallback, useEffect, useState, type ReactNode } from "react";

import { cn } from "@/lib/utils";

/**
 * Sliding cards on the sign-in panel: the five steps from a rough idea to a full set of documents.
 * They advance every 5 seconds, pause while hovered or focused, and stay still under reduced motion.
 * The sample content is labelled "Example".
 */

const stop = (token: string, opacity = 1) => ({ stopColor: `var(${token})`, stopOpacity: opacity });

function Gradients() {
  return (
    <defs>
      <linearGradient id="ac-brand" x1="0" x2="1">
        <stop offset="0" style={stop("--if-brand-copper")} />
        <stop offset="1" style={stop("--if-brand-teal")} />
      </linearGradient>
      <linearGradient id="ac-brand-soft" x1="0" x2="1" y1="0" y2="1">
        <stop offset="0" style={stop("--if-brand-copper", 0.75)} />
        <stop offset="1" style={stop("--if-brand-teal", 0.75)} />
      </linearGradient>
    </defs>
  );
}

const glass = "fill-white/10 stroke-white/20";

function Check({ cx, cy }: { cx: number; cy: number }) {
  return (
    <>
      <circle cx={cx} cy={cy} r="7" className="fill-brand-teal" />
      <path d={`M${cx - 3.5} ${cy} l2.5 2.5 4.5-5`} className="stroke-brand-navy" strokeWidth="1.8" fill="none" />
    </>
  );
}

const DescribeArt = () => (
  <>
    <rect x="46" y="38" width="290" height="118" rx="18" className={glass} />
    <path d="M90 156 l-14 22 34-22z" className="fill-white/10" />
    <text x="68" y="74" className="fill-white" fontSize="14" fontWeight="500">A laundry pickup service in</text>
    <text x="68" y="96" className="fill-white" fontSize="14" fontWeight="500">Lahore, booked on WhatsApp,</text>
    <text x="68" y="118" className="fill-white/55" fontSize="14">paid per kilogram…</text>
    <rect x="196" y="106" width="2" height="16" fill="url(#ac-brand)" />
    <circle cx="330" cy="176" r="26" fill="url(#ac-brand)" />
    <path d="M321 185 l4-12 14-14 6 6-14 14z M325 173 l6 6" className="stroke-brand-navy" strokeWidth="2.2" fill="none" strokeLinejoin="round" />
    <g className="fill-white/35">
      <circle cx="60" cy="196" r="3" />
      <circle cx="74" cy="196" r="3" opacity=".7" />
      <circle cx="88" cy="196" r="3" opacity=".4" />
    </g>
  </>
);

const UnderstandArt = () => (
  <>
    <g fontSize="12.5" className="fill-white">
      {[
        [30, "laundry pickup", 112],
        [150, "busy residents", 112],
        [270, "WhatsApp", 96],
      ].map(([x, label, w]) => (
        <g key={label as string}>
          <rect x={x as number} y="30" width={w as number} height="26" rx="7" className="fill-brand-teal/20 stroke-brand-teal" />
          <text x={(x as number) + 12} y="48" className="fill-white">{label}</text>
        </g>
      ))}
      <rect x="120" y="66" width="104" height="26" rx="7" strokeDasharray="4 3" className="fill-brand-copper/20 stroke-brand-copper" />
      <text x="134" y="84" className="fill-white">price per kg?</text>
    </g>
    <g fill="none" strokeWidth="1.2" className="stroke-white/35">
      <path d="M86 56 C86 120 70 130 70 150" />
      <path d="M206 56 C206 120 200 130 200 150" />
      <path d="M318 56 C318 120 330 130 330 150" />
      <path d="M172 92 C172 120 200 130 200 150" strokeDasharray="4 3" className="stroke-brand-copper" />
    </g>
    <g fontSize="12" textAnchor="middle">
      {[
        [22, "7", "features", false],
        [152, "3", "user groups", false],
        [282, "5", "gaps found", true],
      ].map(([x, n, label, gap]) => (
        <g key={label as string}>
          <rect x={x as number} y="150" width="96" height="54" rx="12" className={gap ? "fill-brand-copper/15 stroke-brand-copper" : glass} />
          <text x={(x as number) + 48} y="174" fontSize="20" fontWeight="700" className={gap ? "fill-brand-copper" : "fill-white"}>{n}</text>
          <text x={(x as number) + 48} y="193" className="fill-white/60">{label}</text>
        </g>
      ))}
    </g>
  </>
);

const ResearchArt = () => (
  <>
    <rect x="40" y="40" width="120" height="150" rx="10" transform="rotate(-8 110 110)" className="fill-white/5 stroke-white/20" />
    <rect x="56" y="34" width="120" height="150" rx="10" transform="rotate(4 120 110)" className={glass} />
    <rect x="72" y="30" width="120" height="150" rx="10" className="fill-white/15 stroke-white/30" />
    <g className="fill-white/45">
      <rect x="86" y="50" width="70" height="7" rx="3.5" />
      <rect x="86" y="66" width="90" height="5" rx="2.5" opacity=".6" />
      <rect x="86" y="78" width="80" height="5" rx="2.5" opacity=".6" />
      <rect x="86" y="126" width="86" height="5" rx="2.5" opacity=".6" />
      <rect x="86" y="138" width="70" height="5" rx="2.5" opacity=".6" />
    </g>
    <rect x="84" y="94" width="96" height="22" rx="4" className="fill-brand-teal/30" />
    <g className="fill-white/80">
      <rect x="90" y="100" width="80" height="4" rx="2" />
      <rect x="90" y="108" width="56" height="4" rx="2" />
    </g>
    <circle cx="172" cy="120" r="34" fill="none" stroke="url(#ac-brand)" strokeWidth="5" />
    <path d="M196 144 l26 26" stroke="url(#ac-brand)" strokeWidth="8" strokeLinecap="round" />
    <path d="M180 105 C 240 80 250 70 268 62" strokeDasharray="3 4" fill="none" className="stroke-brand-teal" />
    <g fontSize="12">
      {["Market report", "Competitor prices", "Local directory"].map((label, i) => (
        <g key={label}>
          <rect x="250" y={40 + i * 44} width="130" height="34" rx="9" className={glass} />
          <Check cx={266} cy={57 + i * 44} />
          <text x="280" y={61 + i * 44} className="fill-white">{label}</text>
        </g>
      ))}
    </g>
  </>
);

const EvaluateArt = () => (
  <>
    <g transform="translate(125 118)" fill="none" className="stroke-white/20">
      <polygon points="0,-90 78,-45 78,45 0,90 -78,45 -78,-45" />
      <polygon points="0,-60 52,-30 52,30 0,60 -52,30 -52,-30" />
      <polygon points="0,-30 26,-15 26,15 0,30 -26,15 -26,-15" />
      <path d="M0 0 L0 -90 M0 0 L78 -45 M0 0 L78 45 M0 0 L0 90 M0 0 L-78 45 M0 0 L-78 -45" />
      <polygon points="0,-58 55,-32 47,27 0,36 -40,23 -55,-32" fill="url(#ac-brand-soft)" strokeWidth="1.5" className="stroke-white/80" />
      <g className="fill-white" stroke="none">
        {[[0, -58], [55, -32], [47, 27], [0, 36], [-40, 23], [-55, -32]].map(([x, y]) => (
          <circle key={`${x},${y}`} cx={x} cy={y} r="3" />
        ))}
      </g>
    </g>
    <circle cx="318" cy="80" r="44" fill="none" strokeWidth="8" className="stroke-white/15" />
    <circle cx="318" cy="80" r="44" fill="none" stroke="url(#ac-brand-soft)" strokeWidth="8" strokeLinecap="round" strokeDasharray="141 277" transform="rotate(-90 318 80)" />
    <text x="318" y="88" textAnchor="middle" fontSize="26" fontWeight="800" className="fill-white">51</text>
    <text x="318" y="144" textAnchor="middle" fontSize="11" letterSpacing="1.5" className="fill-white/60">OVERALL</text>
    <rect x="258" y="160" width="120" height="22" rx="11" className="fill-brand-teal/20" />
    <text x="318" y="175" textAnchor="middle" fontSize="11" className="fill-brand-teal">↑ Feasibility 65</text>
    <rect x="258" y="188" width="120" height="22" rx="11" className="fill-brand-copper/20" />
    <text x="318" y="203" textAnchor="middle" fontSize="11" className="fill-brand-copper">↓ Complexity 40</text>
  </>
);

const DocumentArt = () => (
  <>
    {[
      [-18, "fill-brand-teal/40"],
      [-9, "fill-white/15"],
      [9, "fill-brand-copper/30"],
      [18, "fill-brand-copper/45"],
    ].map(([deg, cls]) => (
      <rect key={deg as number} x="150" y="40" width="100" height="130" rx="10" transform={`rotate(${deg} 200 250)`} className={cn(cls as string, "stroke-white/25")} />
    ))}
    <rect x="150" y="34" width="100" height="136" rx="10" className="fill-white" />
    <rect x="150" y="34" width="100" height="6" rx="3" fill="url(#ac-brand)" />
    <text x="200" y="62" textAnchor="middle" fontSize="13" fontWeight="800" className="fill-brand-navy">PRD</text>
    <g className="fill-brand-navy/25">
      {[[74, 72], [86, 60], [98, 68], [118, 72], [130, 50]].map(([y, w]) => (
        <rect key={y} x="164" y={y} width={w} height="5" rx="2.5" />
      ))}
    </g>
    <rect x="164" y="146" width="72" height="14" rx="7" fill="url(#ac-brand)" />
    <text x="200" y="156.5" textAnchor="middle" fontSize="9" fontWeight="700" className="fill-brand-navy">EXPORT</text>
    <text x="22" y="210" fontSize="11" className="fill-white/75">Architecture · Schema · API · Roadmap · Launch</text>
  </>
);

type Card = { step: string; title: string; text: string; art: ReactNode };

const CARDS: Card[] = [
  { step: "Describe", title: "Tell us your idea in plain words", text: "A startup, a business or a software project. One paragraph is enough to start.", art: <DescribeArt /> },
  { step: "Understand", title: "NLP finds the structure", text: "Users, features, constraints and missing pieces, pulled out of your own words.", art: <UnderstandArt /> },
  { step: "Research", title: "RAG gathers real evidence", text: "Sources are found, read and linked to the requirement they support, so every claim is cited.", art: <ResearchArt /> },
  { step: "Evaluate", title: "Scored on six dimensions", text: "Each score points at its evidence, with your strongest point and what to fix first.", art: <EvaluateArt /> },
  { step: "Document", title: "Every document, ready to build from", text: "A complete plan you can export and hand to a team, from PRD to launch.", art: <DocumentArt /> },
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
      className="relative z-10 mx-auto flex w-full max-w-[400px] flex-col items-center gap-5"
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={() => setPaused(false)}
      role="region"
      aria-roledescription="carousel"
      aria-label="How it works"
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
              className="w-full shrink-0 overflow-hidden rounded-[22px] border border-white/15 bg-brand-navy/45 shadow-e3 backdrop-blur-xl"
            >
              <div className="relative h-[200px] border-b border-white/10 xl:h-[230px]">
                <svg viewBox="0 0 400 230" className="absolute inset-0 size-full" aria-hidden="true">
                  <Gradients />
                  {card.art}
                </svg>
              </div>
              <div className="flex flex-col gap-1.5 px-5 pb-5 pt-4">
                <p className="flex items-center gap-2 font-mono text-[10.5px] font-semibold uppercase tracking-[0.14em] text-brand-teal">
                  <span className="grid size-5 place-items-center rounded-md bg-brand-teal/15 text-white/90">{i + 1}</span>
                  {card.step}
                </p>
                <h3 className="text-[20px] font-bold leading-tight tracking-[-0.02em] text-white">{card.title}</h3>
                <p className="text-[13px] leading-relaxed text-white/65">{card.text}</p>
                <p className="font-mono text-[9.5px] uppercase tracking-[0.14em] text-white/40">Example</p>
              </div>
            </article>
          ))}
        </div>
      </div>

      <div className="flex items-center gap-2">
        {CARDS.map((card, i) => (
          <button
            key={card.step}
            type="button"
            onClick={() => go(i)}
            aria-label={`Show step ${i + 1}: ${card.step}`}
            aria-current={i === index}
            className={cn(
              "h-2 rounded-full transition-colors duration-200 ease-out-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white",
              i === index ? "w-7 bg-gradient-to-r from-brand-copper to-brand-teal" : "w-2 bg-white/25 hover:bg-white/45",
            )}
          />
        ))}
      </div>
    </div>
  );
}
