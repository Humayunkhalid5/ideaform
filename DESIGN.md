# IdeaForm design system and UI build guide

**This is the single source of truth for how IdeaForm looks and moves.** Every page in every
phase (Blueprint, Documents, Export, Settings, anything new) follows it. If this file, the code
and `UI_BUILD_GUIDE.md` disagree, the order is: **this file → `frontend/app/globals.css` →
existing components → `UI_BUILD_GUIDE.md`** (the guide is older and partly superseded; see §11).

Agents: also load the `ideaform-ui-taste` skill (`.claude/skills/ideaform-ui-taste/`) before UI
work. It has the detailed taste rules and the checklist; this file has the project decisions.

**The UI in one minute**

| | |
| --- | --- |
| Apps | Web app in `frontend/` (port 3000) and admin portal in `admin/` (port 3001) |
| Stack | Next.js 15, React 19, Tailwind v4, lucide-react, Recharts, Leaflet, Mermaid; own primitives, no component library |
| Look | Deep teal and terracotta: glacial white reading pages, Abyssal Teal sidebar and landing hero, cyan accents, terracotta calls to action |
| Type | Inter, JetBrains Mono for numbers; Gloock for the landing headline only |
| Shape | 12px cards, 8px controls, soft deep-teal shadows, 1px lines |
| Themes | Light is the default; dark applies only when the user switches it (`ThemeToggle`, saved as `ideaform-theme`) |
| Motion | One shared system in `motion.css`; `motion/react` in the landing hero only |

**Where to look:** colours §2, type §3, layout §5, motion §6, landing §7, map §7b, project assistant §7c,
Improve prompt §7d, sign-in §7e, admin portal §7f, checklists §9 and §10, every page §12, every component §13.

---

## 1. Brand

| Element | Rule |
| --- | --- |
| Name | `APP_NAME` from `frontend/lib/constants.ts`. Never type "IdeaForm" into JSX. |
| Lines | `TAGLINE` = "From Idea to Implementation". `BRAND_LINE` = "The intelligent idea workstation". |
| Mark | The line-drawn hexagon with the light bulb from the brand sheet. **Icon only, no wordmark next to it.** |
| Colours | Terracotta `--if-brand-copper`, cyan `--if-brand-teal`, Abyssal Teal `--if-brand-navy` (the token names are older than the palette). Brand colours are for the mark, brand panels and showcase accents, never for status or data. |
| Wordmark | Only in the landing footer, as the giant outlined `IDEAFORM` (uppercase, weight 800) that fills with terracotta to cyan on hover. |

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
  the dark brand panel. Never recolour the paths by hand.
- **Hover:** the terracotta→cyan line draws itself over the mark (stroke-dashoffset, 700ms). This
  comes from the `group` class on `Logo`; for a bare `BrandMark`, put `group` on its parent.
- **Favicon:** `frontend/app/icon.svg`, generated from the same `PATHS`. If the mark changes,
  run `node scripts/gen-icon.mjs` in `frontend/`.
- Never: draw another logo, use a lucide icon (Sparkles, Lightbulb…) as the logo, put the mark
  in a coloured square, or add the word "IdeaForm" beside it.

## 2. Tokens (the only colours, radii and shadows)

All live in `frontend/app/globals.css`, mapped in `@theme inline`, in three steps: five raw colours, semantic
tokens per theme (`--bg-canvas`, `--bg-surface`, `--bg-elevated`, `--text-primary`, `--text-muted`,
`--border-subtle`, `--accent-primary`, `--accent-cta`), then the `--if-*` names components use.

| Raw colour | Hex | Used for |
| --- | --- | --- |
| Abyssal Teal `abyss` | `#003135` | dark page, sidebar, landing hero, ink on light |
| Oceanic Slate `oceanic` | `#024950` | dark cards, table header bands, headings on light |
| Electric Cyan `cyan` | `#0FA4AF` | bars, dots, indicators, rings, chart key series |
| Glacial Mist `mist` | `#AFDDE5` | secondary text on dark, borders, light tints |
| Terracotta Rust `terracotta` | `#964734` | calls to action, risks, devil's advocate |

A dark surface inside the light theme (sidebar, landing nav, hero, stages, closing section and footer, sign-in
panel, live tracker, assistant header, Devil's Advocate card) uses `.if-dark-scope`. `.if-lit` (with the scope)
adds the micro-gradient, cyan glow and lit top edge; use it only on the live tracker and the assistant button.

Two limits to remember: Electric Cyan is 3:1 on white and 3.4:1 on Oceanic Slate, so it is for shapes, never
for text; text uses `primary`. Text on terracotta is white (6.5:1); Glacial Mist on it is 4.4:1 and fails AA.

| Use | Tailwind |
| --- | --- |
| Page / card / soft panel | `bg-canvas`, `bg-surface` / `if-card`, `bg-surface-soft` |
| Text | `text-ink` (primary), `text-muted` (secondary) |
| Lines | `border-line` |
| Primary action, active state, links | `primary`, `primary-hover`, `primary-soft` (deep cyan on light, lifted cyan on dark; text and active states) |
| Filled CTA | `cta`, `cta-hover`, `on-cta` (Terracotta Rust with white text in both themes), through `buttonStyles("primary")` |
| Selected or repeated action | `buttonStyles("solid")` (Oceanic Slate), so a list of rows is not a wall of terracotta |
| Other filled marks | `cyan-deep` with white text; `cyan` for bars and dots; `cyan-glow` for borders |
| Citations, verified facts | `cite`, `cite-soft` |
| Risks, weak scores | `risk`, `risk-soft`; `danger` is only for errors and deleting |
| Headings, table headers | `text-heading`; `.if-thead` (`th`, `on-th`) |
| Charts | `chart-1` (key series, cyan), `chart-2` (comparison, terracotta), `chart-3`, `chart-4`, `--if-chart-grid` |
| Accent (rare highlight) | `accent`, `accent-soft` (grey-teal) |
| Status only | `success`, `warning`, `danger`, `info` (+ `-soft`) |
| Brand | `brand-copper`, `brand-teal`, `brand-navy` |
| Radius | `rounded-lg` controls, `if-card` / `rounded-xl` cards (12px), `rounded-input` fields |
| Shadow | `shadow-e1` … `shadow-e3`, focus `shadow-[var(--if-ring)]` |
| Easing | `ease-out-soft` (Tailwind) / `var(--if-ease)` (plain CSS) |

### Colour values

Values are for reading, mock-ups and slides; code uses the token names. Mixed tokens are written as
`color-mix()` in `globals.css`, and the hex here is the rounded result.

| Token | Light | Dark (and `.if-dark-scope`) |
| --- | --- | --- |
| `canvas` | `#F4FAFB` | `#003135` |
| `surface` | `#FFFFFF` | `#024950` |
| `surface-soft` | `#E3F2F5` | `#13585F` |
| `line` | `#C9E8ED` | Glacial Mist at 16% |
| `ink` | `#003135` | `#F4FAFB` |
| `muted` | `#3F656B` | `#AFDDE5` |
| `heading` | `#024950` | `#F4FAFB` |
| `primary` | `#0A6F78` | `#7ED6DE` |
| `primary-hover` | `#024950` | `#AFDDE5` |
| `primary-soft` | `#DDF2F4` | Electric Cyan at 20% |
| `cta` | `#964734` | `#964734` |
| `cta-hover` | `#7D3827` | `#A9533E` |
| `focus` | `#0C8A94` | `#0FA4AF` |
| `cite` | `#024950` | `#AFDDE5` |
| `risk` | `#964734` | `#F0B9A6` |
| `accent` | `#48616A` | `#A3CDD5` |
| `success` | `#166A45` | `#86EFB8` |
| `warning` | `#7A5200` | `#F5C96A` |
| `danger` | `#A3212F` | `#FFB0B0` |
| `info` | `#0A5A63` | `#9FD8E1` |
| `brand-copper` | `#964734` | `#E09A84` |
| `brand-teal` | `#0FA4AF` | `#4FC3CD` |
| `chart-1` … `chart-4` | cyan, terracotta, oceanic, mist | cyan, `#E09A84`, mist, `#4F8791` |

Contrast, calculated from these values: light `ink` on `canvas` 13.4:1, `muted` on `canvas` 6.1:1, `primary` on
`canvas` 5.6:1; dark `ink` on `surface` 9.6:1, `muted` on `surface` 6.9:1, `primary` on `surface` 6.1:1; white
on `cta` 6.5:1. A new text colour must reach 4.5:1 on the surface it sits on, and `muted` is never faded
further with an opacity.

**Never** put a hex, `rgba()`, Tailwind palette colour (`emerald-300`, `indigo-500`, …) or a new
shadow in a component. Missing token → add it to `globals.css` (both themes) and map it.

Claim labels (Phase 3): `verified_fact` → cite, `assumption` → warning, `ai_suggestion` →
accent, always with the text label (`ClaimChip` in
`components/evaluation/parts.tsx`, and the same tints on the landing page).

Score tones (`scoreTone` in `components/scores/RadialGauge.tsx`): 80 and up Strong (success), 60 to 79
Good (primary), 40 to 59 Mixed (warning), below 40 Weak (risk). Confidence (`ConfidenceBadge`): high →
success, medium → info, low → warning with an icon. Always show the word, never the colour alone.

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
| **Utility** | 404, error | the motion system; the 404 adds a large outlined display word |
| **Admin** | everything in `admin/` | flat and dense: tables, filters, stat cards; no ambient light, tilt or reveal, except the sign-in panel (§7f) |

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
| Ambient light (slow cyan drift + faint grid) | automatic in `AppShell` (`.if-ambient`) |
| Cursor spotlight + brand edge on cards | automatic on `.if-card` / `Card`; add `data-fx` to a custom card element |
| Reveal on entering the viewport (fade, rise, de-blur, staggered) | automatic on `.if-card` and `data-fx`; add `data-reveal` to other blocks. Landing: `<Reveal>` per column, triggered by its whole `<section>` (and shown at once if a jump has passed it) |
| 3D tilt toward the cursor | add `data-tilt` (plus `data-fx`) to **clickable tiles only**: project cards, stat tiles, stage cards, export formats. Never on tables, documents or forms |
| Page transition | automatic: `app/(app)/template.tsx`; tab change: `projects/[id]/template.tsx` (the project header does not re-mount) |
| Headline entrance + brand sheen | wrap the page title text in `<span className="if-heading">` (size `text-[clamp(1.75rem,3vw,2.4rem)]`) |
| Sliding tab underline | built into `ProjectTabs` (`.if-tab-indicator`) |
| Light sweep on primary buttons | built into `buttonStyles("primary")` (`.if-sheen`) |
| Logo drawing itself while loading | `<BrandMark className="if-mark-draw" animated={false} />` |
| Big outlined display word, letters rising | `.if-outline-display` with one `<span style={{"--i": i}}>` per letter (404) |
| Statement rising word by word | `.if-word-rise` (sign-in panel) |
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
  3. The headline alone, in Gloock: "Bring the rough idea. Leave with the plan." The user removed the summary, the call to action, the status and pause buttons and the
     header's "Start a project" button; do not bring them back.
  Everything plays by itself; the cards wait while the pointer is on them. Reduced motion shows one still frame; without
  WebGL or JavaScript the plain picture shows.
- Buttons are `rounded-lg`.
- `StagesScene`: stage names on a 3D drum, one face per stage. The names and texts are the `stages`
  array in `app/page.tsx` (title and body only, no status). `landing.css` lists five stages by number,
  so a sixth needs its own rules there.
- Order of the page: hero, stages, two ways to work, evaluation preview, three kinds of idea,
  principles, closing call to action, footer. The nav holds the logo, four section links, the theme
  toggle and "Sign in".
- To change the robot, replace `public/assistant-bust.png` with another transparent PNG. The liquid
  follows its alpha; update the `aspect-ratio` of `.bust` in `landing.css` if the size changes.
- `Reveal` shows a whole section once; `TiltSurface` leans toward the pointer.
- Copy on the landing page must be true today. Example numbers are labelled "Example output".

## 7b. Maps

Use `components/areas/EcosystemMap.tsx` (Leaflet, free OpenStreetMap tiles; details in
`docs/areas_map.md`). Pins take a `--if-pin-*` token plus the category's icon from `lib/places.ts`,
so the pin, its filter and its card tag always match. Popups are built as DOM nodes, never HTML
strings. Every place shown links to its source.

## 7c. Project assistant

`components/qa/FloatingQAAgent.tsx`, mounted once in the root layout through `QAAgentMount` (loaded on
the client after the page). It shows only to a signed-in user on a page of a project.

- **Button:** a dark glass pill (`.if-lit`), "Ask about this project", fixed bottom right; it sits above the mobile tab
  bar on small screens. Do not place other fixed controls in that corner.
- **Panel:** 460px wide, almost full height, full width with small margins on phones. Dark header and
  composer (`.if-dark-scope`), light body. Escape or the close button closes it.
- **Ask tab, top to bottom:** a progress strip (state, steps done, time left), four suggested questions
  while the chat is empty, the messages (user in deep cyan on the right, answers in a bordered bubble on the
  left, errors in the danger tint), and the input. Enter sends, Shift+Enter adds a line, 800 characters
  at most.
- **Admin tabs** (Live status, Visual tests, AI fix) appear only for admins, and only when the QA tools
  are switched on in both the web app and the API. Never show them to other users.

## 7d. New project and Improve prompt

`app/(app)/projects/new/page.tsx` is a step wizard: a step bar on top, the current step in the wide
column, tips in the narrow one.

| Mode | Steps |
| --- | --- |
| Not technical | Your background, Category, Describe, Review |
| Technical | Your background, Category, Describe, Depth, Review |

**Improve prompt** sits under the idea field on the Describe step as a secondary button with
`Sparkles` (it runs AI, but Continue stays the primary action). It is active from 3 characters.

1. While it works the field is read-only, the button shows a spinner, and one line says what is being
   written and how long it usually takes.
2. The result replaces the text in the same field, which grows from 7 to 18 rows. The user edits that
   text directly; there is no second copy of it.
3. `PromptReviewPanel` opens below: how many areas have details, how many lines are marked
   `(assumption)`, the list of areas, and the questions only the user can answer (optional).
4. "Restore my words" brings the original text back. Answers that were typed but not added are added
   when the user continues.

Keep these rules: everything IdeaForm assumed carries the visible mark, the counts follow the user's
edits, and nothing runs until the user submits. An error appears in one line under the button and
leaves the text as it was.

## 7e. Sign-in and register

`components/auth/AuthForm.tsx` serves both pages. The brand panel holds `AuthArt` (a night dune
landscape drawn in SVG from the brand tokens), `AuthCards` (five sliding example cards, 5 seconds
each, paused on hover and focus, still under reduced motion) and one punch line rising word by word.
The form panel has the heading, the fields and `PasswordStrength`. Below 1024px the logo moves above
the form.

## 7f. Admin portal

`admin/` is a separate app with its own copies of the primitives and the same
deep teal and terracotta tokens (without the map pins and `.if-lit`). **When a token or shared primitive changes in `frontend/`, make the same change in `admin/`.**

- **It must never look like the product:** a solid Abyssal Teal rail (240px) with a terracotta "Admin" chip next
  to the logo and a cyan edge on the active item, set with the `rail` tokens (`bg-rail`, `text-rail-muted`, `bg-rail-active`, …) that exist only
  in `admin/app/globals.css`. On small screens the rail opens as a drawer.
- **Sign-in, 2FA and invite** share `components/shell/AuthFrame.tsx`: the split layout of §7e with the
  portal's own content in `components/auth/`. `AuthArt` is a lighthouse whose beam sweeps the night sky
  (no sun), `AuthCards` has four example cards (users, tickets, runs, audit log), and the terracotta
  "Admin" chip stays beside the logo. The page is public: never show real figures or activity on it.
  This panel is the one place in `admin/` with ambient motion.
- **Navigation:** the `SECTIONS` array in `components/shell/Shell.tsx` (Operations, Support, Platform,
  Team). Each item names its permission; items the admin cannot open are hidden, and
  `RequirePermission` guards a whole page.
- **Building blocks:** `Stat`, `Table` with `Th` / `Td` / `Tr` / `Pagination`, `SearchBox`,
  `FilterSelect`, `Tabs`, `Dialog`, `DailyBars`, `TableSkeleton`, `EmptyState`, `ErrorState`,
  `InlineError`.
- **Risky actions** go through `ActionDialog`; with `reasonLabel` it asks for a reason that is recorded
  in the audit log.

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

The guide is the plan from before the build. Its "Forged Depth" direction (Sora, crystal brand object,
indigo and cyan, 16px cards, framer-motion everywhere, shadcn) was never built. The app uses Inter, the
hexagon-bulb mark, the deep teal and terracotta palette, 12px cards, the shared CSS motion system and its own
primitives. Use the guide only for product intent and accessibility background; use this file for
everything visual, and §12 for the pages that exist.

## 12. Pages

Web app (`frontend/app`):

| Route | What it shows |
| --- | --- |
| `/` | Landing page (§7) |
| `/login`, `/register`, `/reset-password` | Account access (§7e) |
| `/dashboard` | The user's projects |
| `/projects/new` | New project wizard and Improve prompt (§7d) |
| `/projects/[id]` | Overview: `AtAGlance`, then the stage cards |
| `/projects/[id]/understand` | The specification or extracted requirements, and, except for software, the areas map and places to rent |
| `/projects/[id]/research` | Evidence for the requirements, source insights |
| `/projects/[id]/evaluation` | Scores, improvement plan, risks, devil's advocate |
| `/projects/[id]/missing` | Missing information (technical users only) |
| `/projects/[id]/compare` | Two versions side by side |
| `/projects/[id]/blueprint` | The build plan and its diagrams |
| `/projects/[id]/documents` | Reports and plans |
| `/projects/[id]/versions` | Version history |
| `/projects/[id]/export` | PDF, Word, Markdown or ZIP |
| `/projects/[id]/run` | Live analysis progress |
| `/account`, `/support`, `/support/[id]` | Account and usage, help requests |

Admin portal (`admin/app`): overview, users, projects, runs, tickets, knowledge base, plans,
announcements, settings, system, admins, roles, audit log, account, sign-in with 2FA, invite.

`AppShell` also shows account states above or instead of a page: announcements, the read-only support
view, a suspended account, maintenance, and an API that cannot be reached.

## 13. Components

All paths are under `frontend/components/`.

| Folder | Components |
| --- | --- |
| `ui/` | `Button` / `buttonStyles`, `Card`, `Badge`, `StatusBadge`, `Field`, `Label`, `Input`, `Textarea`, `Select`, `PageHeader`, `SectionTitle`, `BalancedColumns`, `Skeleton`, `PageSkeleton`, `ThemeToggle` |
| `brand/`, `motion/` | `Logo`, `BrandMark`; `MotionFX` |
| `layout/` | `AppShell`, `ProjectTabs`, `AccountNotice`, `AnnouncementBar` |
| `states/`, `scores/` | `EmptyState`, `ErrorNotice`; `RadialGauge` |
| `evaluation/` | `ScoreCard`, `ClaimChip`, `ConfidenceBadge`, `DeltaChip`, `CitedText`, `EvidenceItem`, `Disclaimer`, `DimensionRadar`, `ScoreBars` |
| `project/`, `plan/`, `understand/` | `AtAGlance`, `AutoPilot`, `PromptReviewPanel`; `PlanAdvisor`; `ClarifyCard` |
| `research/`, `run/` | `EvidenceForRequirements`, `SourceInsights`; `AnalysisProgress`, `PipelineLiveTracker`, `PipelineTimeline` |
| `blueprint/`, `areas/` | `MarkdownDoc`, `MermaidDiagram`; `AreaExplorer`, `EcosystemMap`, `ListingCard`, `PlaceSearch`, `RentalList` |
| `landing/`, `auth/`, `qa/` | §7; §7e; §7c |

Buttons: `primary` (one per view), `secondary`, `ghost`, `solid` (Oceanic Slate), `danger`; sizes `sm` 36px,
`md` 40px, `lg` 44px. Badge tones: `neutral`, `primary`, `success`, `warning`, `danger`, `accent`,
`info`. `GlassCard` and the `glass` button are old names for the plain card and `secondary`; do not use
them in new code.

```tsx
<div className="flex flex-col gap-6">
  <PageHeader
    eyebrow="Versions"
    title="Version history"
    description="Every change to the idea, newest first."
    actions={<Button size="sm">Compare versions</Button>}
  />
  <div className="grid gap-4 md:grid-cols-2">
    <Card>…</Card>
    <Card>…</Card>
  </div>
</div>
```
