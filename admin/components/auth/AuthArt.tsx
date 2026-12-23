/**
 * The admin sign-in picture: the web app's night landscape, seen from the watch post. A lighthouse
 * stands on the far ridge and its beam sweeps the sky; the sun of the product's page is not here, so
 * the two sign-ins are related but never mistaken for each other. SVG from the brand tokens only.
 */

const mix = (a: string, b: string, pct: number) => `color-mix(in oklab, var(${a}) ${pct}%, var(${b}))`;

// fixed positions so the server and the browser draw the same sky
const STARS = [
  [48, 170, 1.4], [122, 210, 1], [196, 148, 1.6], [262, 188, 1], [318, 156, 1.2], [372, 208, 1.5],
  [438, 164, 1], [506, 194, 1.6], [556, 242, 1.1], [86, 278, 1], [60, 340, 1.3], [244, 250, 1],
  [300, 330, 1.1], [468, 266, 1.3], [586, 214, 1.2], [30, 410, 1], [404, 300, 1], [100, 440, 1.2],
] as const;

// the lamp: the beam turns around this point
const LAMP = { x: 524, y: 372 };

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
          <stop offset="0.62" style={{ stopColor: mix("--if-brand-navy", "--if-brand-teal", 66) }} />
        </linearGradient>
        <radialGradient id="auth-lamp-glow">
          <stop offset="0" style={{ stopColor: "var(--if-brand-copper)", stopOpacity: 0.6 }} />
          <stop offset="1" style={{ stopColor: "var(--if-brand-copper)", stopOpacity: 0 }} />
        </radialGradient>
        <linearGradient id="auth-beam" x1="1" y1="0" x2="0" y2="0">
          <stop offset="0" style={{ stopColor: "var(--if-brand-copper)", stopOpacity: 0.6 }} />
          <stop offset="1" style={{ stopColor: "var(--if-brand-copper)", stopOpacity: 0 }} />
        </linearGradient>
        <linearGradient id="auth-ridge" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" style={{ stopColor: "var(--if-brand-teal)", stopOpacity: 0.7 }} />
          <stop offset="1" style={{ stopColor: "var(--if-brand-copper)", stopOpacity: 0.9 }} />
        </linearGradient>
        <linearGradient id="auth-front" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" style={{ stopColor: mix("--if-brand-navy", "--if-brand-teal", 88) }} />
          <stop offset="0.5" style={{ stopColor: "var(--if-brand-navy)" }} />
        </linearGradient>
      </defs>

      <rect width="600" height="900" fill="url(#auth-sky)" />

      <g className="if-twinkle" fill="white">
        {STARS.map(([x, y, r], i) => (
          <circle key={i} cx={x} cy={y} r={r} style={{ "--i": i } as React.CSSProperties} />
        ))}
      </g>

      {/* the beam, then the tower in front of it */}
      <g className="if-beam" style={{ transformOrigin: `${LAMP.x}px ${LAMP.y}px` }}>
        <path d={`M${LAMP.x} ${LAMP.y} L-140 ${LAMP.y - 105} V${LAMP.y + 55}Z`} fill="url(#auth-beam)" />
      </g>
      <circle cx={LAMP.x} cy={LAMP.y} r="96" fill="url(#auth-lamp-glow)" />
      <g>
        <path d="M513 390 H535 L541 540 H507Z" style={{ fill: mix("--if-mist", "--if-brand-navy", 78) }} />
        <path d="M511.6 424 H536.4 L537.7 456 H510.3Z M509 488 H539 L540.2 518 H507.8Z" className="fill-terracotta" />
        <rect x="508" y="385" width="32" height="5" rx="1.5" style={{ fill: mix("--if-mist", "--if-brand-navy", 55) }} />
        <rect x="515" y="361" width="18" height="24" rx="1.5" className="fill-brand-copper" />
        <path d="M524 361 V385" strokeWidth="1.2" className="stroke-brand-navy/50" />
        <path d="M511 361 L524 347 L537 361Z" className="fill-terracotta" />
      </g>

      {/* far, middle and near ridges */}
      <path
        d="M0 560 C 120 540 250 560 360 536 S 500 508 600 520 V900 H0Z"
        style={{ fill: mix("--if-brand-teal", "--if-brand-navy", 38) }}
      />
      <path
        d="M0 596 C 120 570 260 590 380 616 S 540 622 600 590 V900 H0Z"
        style={{ fill: mix("--if-terracotta", "--if-brand-navy", 62) }}
      />
      <path d="M0 690 C 200 610 420 580 600 660 V900 H0Z" fill="url(#auth-front)" />
      <path
        d="M0 690 C 200 610 420 580 600 660"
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
