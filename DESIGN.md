# IdeaForm design system

**This is the single source of truth for how IdeaForm looks and moves.** Every page in every
phase (Blueprint, Documents, Export, Settings, anything new) follows it. If this file, the code
and `UI_BUILD_GUIDE.md` disagree, the order is: **this file → `frontend/app/globals.css` →
existing components → `UI_BUILD_GUIDE.md`** (the guide is older and partly superseded; see §11).

Agents: also load the `ideaform-ui-taste` skill (`.claude/skills/ideaform-ui-taste/`) before UI
work. It has the detailed taste rules and the checklist; this file has the project decisions.

---

## 1. Brand

| Element | Rule |
| --- | --- |
| Name | `APP_NAME` from `frontend/lib/constants.ts`. Never type "IdeaForm" into JSX. |
| Lines | `TAGLINE` = "From Idea to Implementation". `BRAND_LINE` = "The intelligent idea workstation". |
| Mark | The line-drawn hexagon with the light bulb from the brand sheet. **Icon only, no wordmark next to it.** |
| Colours | Copper `--if-brand-copper`, teal `--if-brand-teal`, navy `--if-brand-navy`. Brand colours are for the mark, brand panels and showcase accents, never for status or data. |
| Wordmark | Only on the landing page, as the giant `IDEAFORM` typography (uppercase, weight 800). |

### The logo, everywhere

Use **only** `components/brand/Logo.tsx`:

```tsx
import { Logo, BrandMark } from "@/components/brand/Logo";

<Logo href="/dashboard" />            // clickable icon, aria-label "IdeaForm home"
<Logo href="/" size="size-10" />      // standalone pages
<BrandMark className="size-10 text-ink" animated={false} />  // non-link, e.g. loading screen
```

- **Sizes:** `size-9` (36px) in app chrome (sidebar), `size-8` in the mobile header, `size-10`
  (40px) on standalone pages (landing nav, sign-in/register, 404, error).
- **Colour at rest:** one colour, `currentColor`: `text-ink` on light surfaces, `text-white` on
  the navy brand panel. Never recolour the paths by hand.
- **Hover:** the copper→teal line draws itself over the mark (stroke-dashoffset, 700ms). This
  comes from the `group` class on `Logo`; for a bare `BrandMark`, put `group` on its parent.
- **Favicon:** `frontend/app/icon.svg`, generated from the same `PATHS`. If the mark changes,
  run `node scripts/gen-icon.mjs` in `frontend/`.
- Never: draw another logo, use a lucide icon (Sparkles, Lightbulb…) as the logo, put the mark
  in a coloured square, or add the word "IdeaForm" beside it.

## 2. Tokens (the only colours, radii and shadows)

All live in `frontend/app/globals.css` (`:root` and `.dark`, mapped in `@theme inline`). The palette is
"Cosmic Artistry": Deep Space Navy `#212A31`, Slate Charcoal `#2E3944`, Cosmic Teal `#124E66`, Muted
Steel `#748D92`, Mist Grey `#D3D9D4` (raw tokens `--if-navy` … `--if-mist`; components use the semantic
tokens only). Light: Mist canvas, Mist-tint cards, Navy ink. Dark: Navy canvas, Charcoal cards, Mist ink.
A navy surface inside the light theme (the sidebar, the Devil's Advocate card) uses `.if-navy-scope`.

| Use | Tailwind |
| --- | --- |
| Page / card / soft panel | `bg-canvas`, `bg-surface` / `if-card`, `bg-surface-soft` |
| Text | `text-ink` (primary), `text-muted` (secondary) |
| Lines | `border-line` |
| Primary action, active state, links | `primary`, `primary-hover`, `primary-soft` (Cosmic Teal; text, rings, active states) |
| Filled CTA | `primary-solid`, `primary-solid-hover`, `on-primary` (true Cosmic Teal with white / Mist text in both themes) |
| Charts | `chart-1` (key series, teal), `chart-2` (secondary, steel), `chart-3`, `chart-4`, `--if-chart-grid` |
| Accent (rare highlight) | `accent`, `accent-soft` (steel-teal) |
| Status only | `success`, `warning`, `danger`, `info` (+ `-soft`) |
| Brand | `brand-copper`, `brand-teal`, `brand-navy` |
| Radius | `rounded-lg` controls, `if-card` / `rounded-xl` cards (12px), `rounded-input` fields |
| Shadow | `shadow-e1` … `shadow-e3`, focus `shadow-[var(--if-ring)]` |
| Easing | `ease-out-soft` (Tailwind) / `var(--if-ease)` (plain CSS) |

**Never** put a hex, `rgba()`, Tailwind palette colour (`emerald-300`, `indigo-500`, …) or a new
shadow in a component. Missing token → add it to `globals.css` (both themes) and map it.

Claim labels (Phase 3): `verified_fact` → success, `assumption` → warning, `ai_suggestion` →
info, always with the text label (`ClaimChip` in `components/evaluation/parts.tsx`).

## 3. Type

Inter only (400–800), JetBrains Mono for numbers, ids and code. Use the classes, not new sizes:

| Class | Use |
| --- | --- |
| `t-hero` 30px | page title on Showcase screens |
| `t-section` 24px | section heading |
| `t-title` 18px | card / panel title |
| `t-sub` 16px | sub-heading |
| `t-body` 14px | body text |
| `t-meta` 12px | meta lines |
| `t-label` 11px uppercase | eyebrow labels (`text-primary` or `text-muted`) |
| `t-mono`, `t-mono-xs` | numbers, versions, ids (tabular) |

Big marketing headings on the landing page use `clamp()` sizes with `tracking-[-0.03em]` to
`-0.045em`; nowhere else. The landing hero headline alone is set in the serif Gloock (user decision:
editorial hero), loaded by `app/page.tsx` only. Never use it on another heading or page.

## 4. Page tiers

| Tier | Pages | Allowed |
| --- | --- | --- |
| **Showcase** | landing `/`, sign-in/register brand panel | brand colours, lighting, 3D, scroll scenes, big type |
| **Product** | dashboard, every project tab, new project, run, auth form | the shared motion system (§6): ambient brand light, cursor spotlight on cards, reveal on scroll, page and tab transitions, headline sheen; tilt only on clickable tiles |
| **Utility** | 404, error | the motion system plus a large outlined display word |

Brand light stays ambient (behind the whole app, very low contrast) or on a card's edge and under the
cursor; it never sits as a strong gradient directly behind tables or paragraphs of analysis.

## 5. Layout and components

- App pages live inside `AppShell` (sidebar 248px, sticky header, `max-w-[1220px]` content).
  Project pages live inside `projects/[id]/layout.tsx` with `ProjectTabs`. A new project tab
  (Blueprint, Documents, Export) is added to `ProjectTabs.tsx` and unlocked there; do not build
  a second tab bar.
- Every project tab opens with `PageHeader` (`components/ui/page-header.tsx`: eyebrow, `t-section`
  title, mono meta, description, actions on the right) and uses `SectionTitle` for sections inside
  it. Tab roots use `flex flex-col gap-6`; card grids use `gap-4`. This keeps the title in the
  same place on every tab, so a tab change only cross-fades the content.
- Cards of different heights in a two-column band use `BalancedColumns`
  (`components/ui/balanced-columns.tsx`), not CSS columns (they clip animated cards in Chrome)
  and not a grid (a short card leaves an empty gap under it). It splits the cards by their real
  heights, so both columns end level. Use it for every card band: Understanding, Evaluation,
  Missing information, the suggested requirements. A single summary card goes full width with
  its content in columns ("What we understood"), never alone in a 3-column row.
- No empty space anywhere: in every `sm|md|lg|xl:grid-cols-2`, `lg|xl:grid-cols-3` and
  `xl:grid-cols-4` grid, the last card of a short final row stretches to fill it (`globals.css`,
  "Grids never leave a hole"). Opt a grid out with `.if-grid-keep`. Grid children that hold tables
  get `[&>*]:min-w-0` so they shrink on phones instead of widening the page.
- Live data never reserves space: a section appears when its data lands (no placeholder boxes for
  research still running), and a running analysis shows its stages as cards, the sections of one
  stage side by side (`components/run/AnalysisProgress.tsx`).
- Technical projects have a **Missing information** tab (`projects/[id]/missing`): gaps from the
  text analysis, requirements the knowledge does not support (`GET /projects/{id}/coverage`),
  research questions left open, evaluation risks, weak scores, hidden assumptions and suggested
  improvements. Non-technical projects never show missing information anywhere.
- Use the primitives: `Button` / `buttonStyles` (one primary per view), `Card`, `Badge`,
  `Field` / `Input` / `Select`, `PageSkeleton`, `EmptyState`, `ErrorNotice`, `RadialGauge`,
  `ConfidenceBadge`, `ClaimChip`, `DeltaChip`, `Disclaimer`. Extend them instead of restyling.
- Every page has: a loading skeleton shaped like the result, an empty state (what it is + one
  action), an error state (`ErrorNotice` with retry), long-text and 390px-wide behaviour.
- Icons: lucide-react, 16px in text and buttons, 20px in headers. `Sparkles` means "run the AI
  step" (Understand, Research, Evaluate, Improve, Generate); keep that meaning.
- Generated documents (Blueprint, later Export previews) use `MarkdownDoc` (GitHub-flavoured
  Markdown styled by `.if-doc` in `globals.css`) and `MermaidDiagram` (lazy-loaded Mermaid,
  `securityLevel: "strict"`, theme-aware, falls back to the source). Never render model HTML
  directly, and never let the model write diagram code that is shown unsanitised: build
  diagrams in the backend (`services/blueprint/render.py`).
- Long-running work starts a background run and sends the user to `/projects/{id}/run?run=…`.
  A full analysis shows `AnalysisProgress` (one row per agent step: status, retry, low
  confidence, time, link to the result); never block a page on a multi-minute request.
- Files are downloaded with `api.exportProject` (authenticated fetch + the server's file name);
  never put the token in a URL.
- Pages that call `useSearchParams` wrap their content in `<Suspense>`.
- Two boxes deep at most. Prefer dividers and spacing to another bordered card.

### Important first (layout rules, user decision)

- **The answer comes first.** The first screen of a page shows what the user came for and the
  one next step. The project Overview opens with `AtAGlance` (`components/project/AtAGlance.tsx`):
  overall score, verdict, strongest and weakest dimension, disclaimer, and a single next-step
  button chosen from the project's state. Evaluation shows the improvement plan and the
  biggest risks right under the scores, not only behind its section tabs.
- **No important data in a side rail.** A right-hand column is for secondary help only.
  Summaries that matter (your words, decisions IdeaForm made, location, mode) go in a
  full-width band at the top (`grid md:grid-cols-2 xl:grid-cols-3`), and lists go full width
  below (two columns on wide screens). The Understanding tab is the reference layout.
- **No empty half-columns.** In a two-column section where one side is much shorter, make the
  short side sticky (`lg:sticky lg:top-28 lg:self-start`) or put both sides in one header row.
  Landing `Reveal` observes the whole section, so both columns appear together.
- **The system runs the phases.** No per-phase buttons (research, evaluate, generate): non-technical
  projects resume automatically; technical users get one analysis action in the header plus their
  editing tools. See `docs/phase6_guided_rag.md` §10.
- **Both users.** Every screen reads for a non-technical founder (plain words, IdeaForm's
  decisions explained, no action needed) and a technical user (the controls to change things).
  Branch copy and controls on `project.expertise`; never show a technical-only control to a
  non-technical user, and never hide a decision IdeaForm made.
- **Evidence is focused.** Show the excerpts that serve the requirements (`source.highlights`,
  `requirement.evidence`) with the requirement they support and a link to the source; the
  full document is behind "Show full text". Sources unrelated to the requirements are
  collapsed at the end.
- **Results appear as they land.** Pages use `useWhenAnalysisFinishes(reload)` so each section
  (research sources, evaluation, schema, architecture, launch plan) shows up while the run
  works, not only at the end. Never add a manual "refresh" button for this.
- **Sections that need no score start with research.** Research saves each page as it is stored
  (the Research tab fills line by line), and the UI/UX and architecture sections build in
  parallel with it (`Orchestrator.start_early_design`), because they need the specification,
  not the scores. Only when the run keeps its version: the improvement loop makes a new one.
  The evaluation still waits for evidence, which is the only honest order.
- **Every page has something while the run works.** A quick "first sources" pass starts with
  understanding, preliminary scores (fast model, marked as preliminary on the Evaluation page)
  follow from the knowledge bases and those first sources, and "Source insights" (grounded
  quotes, changes the sources support) land on Research after the full research. The full
  evaluation then replaces the preliminary scores. Pages showing an earlier version's section
  while the new one builds say so ("from idea vN · updating").
- **Side-by-side boxes never leave a hole.** Uneven cards go through `BalancedColumns`
  (`components/ui/balanced-columns.tsx`): it splits cards into two columns by measured height,
  re-splits on resize, and when no split keeps the gap under 48 px it puts the odd card full
  width below. Fixed-height visuals (radar, charts) stretch to fill their cell.
- **Technical-only tools stay technical.** Gap suggestions ("Suggested next requirements"),
  inline add/edit/remove of requirements and the plan advisor render only when
  `expertise === "technical"`; the non-technical view shows IdeaForm's decisions instead.
- **Real places, cited.** Organisations and places in the launch plan come from cited sources
  or OpenStreetMap, shown with a link; the UI never presents a name the system invented.

## 6. Motion (one language on every page)

The whole product moves like the landing page (user decision). The motion system lives in
`frontend/app/motion.css` and `components/motion/MotionFX.tsx` (mounted once in the root
layout), so new pages get it by using the normal primitives.

| Effect | How a page gets it |
| --- | --- |
| Ambient brand light (slow copper/teal drift + faint grid) | automatic in `AppShell` (`.if-ambient`) |
| Cursor spotlight + brand edge on cards | automatic on `.if-card` / `Card`; add `data-fx` to a custom card element |
| Reveal on entering the viewport (fade, rise, de-blur, staggered) | automatic on `.if-card` and `data-fx`; add `data-reveal` to other blocks. Landing: `<Reveal>` per column, triggered by its whole `<section>` (and shown at once if a jump has passed it) |
| 3D tilt toward the cursor | add `data-tilt` (plus `data-fx`) to **clickable tiles only**: project cards, stat tiles, stage cards, export formats. Never on tables, documents or forms |
| Page transition | automatic: `app/(app)/template.tsx`; tab change: `projects/[id]/template.tsx` (the project header does not re-mount) |
| Headline entrance + brand sheen | wrap the page title text in `<span className="if-heading">` (size `text-[clamp(1.75rem,3vw,2.4rem)]`) |
| Sliding tab underline | built into `ProjectTabs` (`.if-tab-indicator`) |
| Light sweep on primary buttons | built into `buttonStyles("primary")` (`.if-sheen`) |
| Logo drawing itself while loading | `<BrandMark className="if-mark-draw" animated={false} />` |
| Big outlined display word, letters rising | `.if-outline-display` with one `<span style={{"--i": i}}>` per letter (sign-in panel, 404) |
| Press, colour, count-up, skeletons | `buttonStyles`, `RadialGauge`, `PageSkeleton` as before |
| Landing only | scroll scenes (§7) |

Rules: animate `transform`, `opacity`, `filter`, colours and `stroke-dashoffset` only; easing
`ease-out-soft` / `var(--if-ease)`; feedback 150–250ms, entrances 400–550ms (page 400ms, cards 550ms, no blur on the page itself); no bounce. Do not
hand-write per-page keyframes: use the classes above so every page stays the same.
**Reduced motion:** `MotionFX` does nothing, `motion.css` and the global rule in `globals.css`
show everything in its final state, and scroll scenes switch to a static layout. Nothing may stay
hidden, and nothing is hidden when JavaScript is off (the reveal only applies under `.fx-ready`).

`motion` is installed for the landing hero only (user decision): it supplies the springs for the
cursor tilt and scroll speed from `motion/react`. Everywhere else stays CSS + one rAF. Do not add
GSAP or Three.js, or use `motion` on Product screens, without asking the user first.

## 7. The landing page (how it works, so it can be extended)

- `app/page.tsx` (server) composes `components/landing/*` and imports `app/landing.css`.
- `useScrollScene(ref, update)` gives a sticky scene its scroll progress 0..1 once per frame;
  `update` only writes CSS custom properties (`--a`, `--p`).
  All visuals read those variables in `landing.css` through `transform` / `opacity`.
- `EditorialHero` has three layers, back to front (classes `.ed-*` in `landing.css`):
  1. `WorkMarquee`: an endless stream of cards that climbs a 9 degree slope from low left to high
     right, each card bobbing on its own beat, faded and slightly blurred at the screen edges. One
     card per product step or output. Invented content is marked "Example"; keep its scores equal
     to the evaluation preview.
  2. `AssistantBust`: the user's robot, `public/assistant-bust.png` (cut out of the supplied picture,
     framed to head and chest), the only picture used. One WebGL2 shader (`liquid.ts`, 7 s loop, no
     library) draws chrome-glass liquid over it, masked by the picture's own alpha.
  3. The headline alone. The user removed the summary, the call to action, the status and pause buttons and the
     header's "Start a project" button; do not bring them back.
  Everything plays by itself; the cards wait while the pointer is on them. Reduced motion shows one still frame; without
  WebGL or JavaScript the plain picture shows.
- Buttons are `rounded-lg`.
- `StagesScene`: stage names on a 3D drum, one face per stage. When a phase
  ships, edit the `stages` array in `app/page.tsx` (status `"Live"`).
- `Reveal` shows a whole section once; `TiltSurface` leans toward the pointer.
- Copy on the landing page must be true today. Example numbers are labelled "Example output".

## 7b. Maps

Use `components/areas/EcosystemMap.tsx` (Leaflet, free OpenStreetMap tiles; details in
`docs/areas_map.md`). Pins take a `--if-pin-*` token plus the category's icon from `lib/places.ts`,
so the pin, its filter and its card tag always match. Popups are built as DOM nodes, never HTML
strings. Every place shown links to its source.

## 8. Copy

- Headings name the thing ("Evaluation scores"), buttons are verb + object ("Run evaluation").
- No filler, no exclamation marks, no fake testimonials or invented metrics.
- Scores always carry the disclaimer: `DISCLAIMER` / the `Disclaimer` component.

## 9. When a new feature ships (checklist)

1. Never show build or release status in the UI (no "Phase N", "live", "beta", "coming soon",
   "in development", version chips). The product simply has the feature or does not show it.
2. `ProjectTabs.tsx`: add the tab; `projects/[id]/page.tsx`: add or update the stage card.
3. `app/page.tsx`: make sure the landing copy is still true.
4. Search for stale wording: `grep -rniE "phase|beta|coming soon|in development|live\b" frontend/app frontend/components`.
5. Build the new screens from §4–§6 with the existing primitives; then walk §10.

## 10. Done means

- [ ] Only tokens and the type classes; no hex / rgba / palette colours in components.
- [ ] Logo via `Logo` / `BrandMark` only, right size for the context.
- [ ] Loading, empty, error, long text and 390px states all work.
- [ ] Light and dark theme both checked.
- [ ] Keyboard: everything reachable, visible focus ring.
- [ ] Reduced motion: content complete and visible.
- [ ] `npx tsc --noEmit` and `npm run build` pass in `frontend/`.
- [ ] Checked in the browser at 1280px and 390px.

## 11. What changed from `UI_BUILD_GUIDE.md`

The guide's "Forged Depth" direction (Sora, crystal brand object, cyan accent, 16px cards,
framer-motion, shadcn) was never built. The live app is: Inter, the hexagon-bulb mark,
indigo primary with teal accent and copper/teal brand colours, 12px cards, CSS-only motion,
own primitives. Use the guide for product intent, screen contents, score/claim semantics and
accessibility; use this file for everything visual.
