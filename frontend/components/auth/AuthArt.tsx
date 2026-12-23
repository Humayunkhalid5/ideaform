/**
 * The sign-in panel's picture: a night landscape in the brand colours. A terracotta sun sets behind
 * three dune ridges, under a few twinkling stars. Drawn in SVG from the brand tokens, so there is
 * no image to load and it follows any change to the brand colours.
 */

const mix = (a: string, b: string, pct: number) => `color-mix(in oklab, var(${a}) ${pct}%, var(${b}))`;

// fixed positions so the server and the browser draw the same sky
const STARS = [
  [48, 70, 1.4], [122, 150, 1], [196, 48, 1.6], [262, 118, 1], [318, 36, 1.2], [372, 168, 1.5],
  [438, 84, 1], [506, 44, 1.6], [556, 142, 1.1], [86, 238, 1], [160, 300, 1.3], [244, 220, 1],
  [300, 330, 1.1], [468, 236, 1.3], [534, 300, 1], [586, 214, 1.2], [30, 380, 1], [404, 300, 1],
] as const;

export function AuthArt() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 600 900"
      preserveAspectRatio="xMidYMid slice"
      className="absolute inset-0 size-full"
    >
      <defs>
        <linearGradient id="auth-sky" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" style={{ stopColor: "var(--if-brand-navy)" }} />
          <stop offset="0.45" style={{ stopColor: mix("--if-brand-navy", "--if-brand-teal", 82) }} />
          <stop offset="0.6" style={{ stopColor: mix("--if-brand-copper", "--if-brand-navy", 55) }} />
        </linearGradient>
        <radialGradient id="auth-sun-glow">
          <stop offset="0" style={{ stopColor: "var(--if-brand-copper)", stopOpacity: 0.55 }} />
          <stop offset="1" style={{ stopColor: "var(--if-brand-copper)", stopOpacity: 0 }} />
        </radialGradient>
        <linearGradient id="auth-sun" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" style={{ stopColor: mix("--if-brand-copper", "--if-brand-teal", 90) }} />
          <stop offset="1" style={{ stopColor: mix("--if-brand-copper", "--if-brand-navy", 70) }} />
        </linearGradient>
        <linearGradient id="auth-ridge" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" style={{ stopColor: "var(--if-brand-copper)", stopOpacity: 0.9 }} />
          <stop offset="1" style={{ stopColor: "var(--if-brand-teal)", stopOpacity: 0.7 }} />
        </linearGradient>
        <linearGradient id="auth-front" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" style={{ stopColor: mix("--if-brand-navy", "--if-brand-copper", 80) }} />
          <stop offset="0.5" style={{ stopColor: "var(--if-brand-navy)" }} />
        </linearGradient>
      </defs>

      <rect width="600" height="900" fill="url(#auth-sky)" />

      <g className="if-twinkle" fill="white">
        {STARS.map(([x, y, r], i) => (
          <circle key={i} cx={x} cy={y} r={r} style={{ "--i": i } as React.CSSProperties} />
        ))}
      </g>

      {/* the setting sun */}
      <circle cx="400" cy="500" r="240" fill="url(#auth-sun-glow)" />
      <circle cx="400" cy="500" r="78" fill="url(#auth-sun)" />

      {/* far, middle and near ridges */}
      <path
        d="M0 540 C 110 480 230 462 340 506 S 520 548 600 512 V900 H0Z"
        style={{ fill: mix("--if-brand-teal", "--if-brand-navy", 38) }}
      />
      <path
        d="M0 610 C 140 540 290 534 410 578 S 560 612 600 592 V900 H0Z"
        style={{ fill: mix("--if-terracotta", "--if-brand-navy", 62) }}
      />
      <path d="M0 688 C 170 580 330 612 600 700 V900 H0Z" fill="url(#auth-front)" />
      <path
        d="M0 688 C 170 580 330 612 600 700"
        fill="none"
        stroke="url(#auth-ridge)"
        strokeWidth="1.6"
        strokeLinecap="round"
        className="if-ridge-draw"
        pathLength={1}
      />
    </svg>
  );
}
