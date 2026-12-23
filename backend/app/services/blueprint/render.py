"""Markdown templates, Mermaid builders and automatic review checks for the blueprint.

The model only fills structured fields; everything a reader sees (headings, tables,
diagrams) is rendered here, so section layout is fixed (AI_DESIGN 6.5) and every Mermaid
diagram is syntactically valid by construction: identifiers and labels are sanitised
instead of trusting model-written diagram code.
"""

from __future__ import annotations

import re

from app.schemas.blueprint import (
    ApiResult,
    ArchitectureResult,
    LaunchPlanResult,
    PrdResult,
    PremisesPlan,
    ProductDesignResult,
    RoadmapResult,
    SchemaResult,
)

# ------------------------------------------------------------------ helpers


def _ident(value: str, prefix: str = "n") -> str:
    """A Mermaid-safe identifier: letters, digits, underscore; starts with a letter."""
    s = re.sub(r"[^A-Za-z0-9_]+", "_", value.strip()).strip("_") or prefix
    return s if s[0].isalpha() else f"{prefix}_{s}"


def _label(value: str, limit: int = 60) -> str:
    """Text for inside a quoted Mermaid label: no quotes, brackets, pipes or newlines."""
    s = re.sub(r"[\"`|<>{}\[\]#;]", "", value or "").replace("\n", " ").strip()
    s = re.sub(r"\s+", " ", s)
    return s[: limit - 1] + "…" if len(s) > limit else s


def _cell(value: str) -> str:
    """Text for a Markdown table cell."""
    return (value or "").replace("|", "\\|").replace("\n", " ").strip() or "—"


def _bullets(items: list[str], empty: str = "None stated.") -> str:
    items = [i.strip() for i in items if i and i.strip()]
    return "\n".join(f"- {i}" for i in items) if items else f"_{empty}_"


def _mermaid(code: str) -> str:
    return f"```mermaid\n{code}\n```"


def _refs_footer(references: list[dict], used: set[str]) -> str:
    rows = [r for r in references if r["id"] in used]
    if not rows:
        return ""
    lines = [f"- [{r['id']}] {r.get('title') or 'Untitled'}" + (f" ({r['url']})" if r.get("url") else "") for r in rows]
    return "\n\n## References (KB-B)\n\n" + "\n".join(lines)


def _used_refs(text: str) -> set[str]:
    return {m.upper() for m in re.findall(r"\[(R\d{1,2})\]", text, flags=re.IGNORECASE)}


def _notes_section(notes: list[str]) -> str:
    if not notes:
        return ""
    return "\n\n## Review notes (automatic checks)\n\n" + _bullets(notes)


# ------------------------------------------------------------------ diagrams

_SHAPES = {
    "frontend": ('["', '"]'),
    "backend": ('["', '"]'),
    "service": ('["', '"]'),
    "worker": ('[/"', '"/]'),
    "database": ('[("', '")]'),
    "cache": ('[("', '")]'),
    "storage": ('[("', '")]'),
    "queue": ('[/"', '"/]'),
    "ai": ('{{"', '"}}'),
    "external": ('(["', '"])'),
}


def architecture_diagram(arch: ArchitectureResult) -> str:
    ids: dict[str, str] = {}
    lines = ["flowchart LR"]
    for comp in arch.components:
        node = _ident(comp.id or comp.name)
        while node in ids.values():
            node += "_"
        ids[comp.id] = node
        ids.setdefault(comp.name, node)
        left, right = _SHAPES.get(comp.kind, _SHAPES["service"])
        lines.append(f"    {node}{left}{_label(comp.name, 40)}{right}")
    for conn in arch.connections:
        a, b = ids.get(conn.source), ids.get(conn.target)
        if not a or not b or a == b:
            continue
        label = _label(conn.label, 32)
        lines.append(f"    {a} -->|\"{label}\"| {b}" if label else f"    {a} --> {b}")
    if len(lines) == 1:
        lines.append('    empty["No components described"]')
    return "\n".join(lines)


_CARD = {"one_to_one": "||--||", "one_to_many": "||--o{", "many_to_many": "}o--o{"}


def _entity_name(name: str) -> str:
    return _ident(name, "E").upper()


def _attr_type(value: str) -> str:
    t = re.sub(r"\(.*?\)", "", value or "text").strip().lower()
    return _ident(t.replace(" ", "_"), "t") if t else "text"


def er_diagram(schema: SchemaResult) -> str:
    names = {e.name.lower(): _entity_name(e.name) for e in schema.entities}
    lines = ["erDiagram"]
    for entity in schema.entities:
        lines.append(f"    {_entity_name(entity.name)} {{")
        for f in entity.fields[:24]:
            keys = ",".join(k for k, on in (("PK", f.pk), ("FK", bool(f.fk))) if on)
            lines.append(f"        {_attr_type(f.type)} {_ident(f.name, 'f')}" + (f" {keys}" if keys else ""))
        lines.append("    }")
    for rel in schema.relationships:
        a, b = names.get(rel.source.lower()), names.get(rel.target.lower())
        if a and b:
            lines.append(f'    {a} {_CARD[rel.cardinality]} {b} : "{_label(rel.label, 30) or "has"}"')
    return "\n".join(lines)


def flow_diagram(flow_name: str, steps: list[str]) -> str:
    lines = ["flowchart TD"]
    prev = None
    for i, step in enumerate(steps[:10]):
        node = f"s{i}"
        lines.append(f'    {node}["{_label(step, 48)}"]')
        if prev:
            lines.append(f"    {prev} --> {node}")
        prev = node
    if prev is None:
        lines.append(f'    s0["{_label(flow_name, 48)}"]')
    return "\n".join(lines)


def roadmap_diagram(roadmap: RoadmapResult) -> str:
    lines = ["flowchart LR"]
    prev = None
    for i, phase in enumerate(roadmap.phases[:8]):
        node = f"p{i + 1}"
        label = _label(phase.name, 36) + (f" · {_label(phase.duration, 18)}" if phase.duration else "")
        lines.append(f'    {node}["{label}"]')
        if prev:
            lines.append(f"    {prev} --> {node}")
        prev = node
    if prev is None:
        lines.append('    p1["No phases described"]')
    return "\n".join(lines)


# ------------------------------------------------------------------ automatic review checks


def review_architecture(arch: ArchitectureResult) -> list[str]:
    notes = []
    kinds = {c.kind for c in arch.components}
    if not arch.components:
        notes.append("No components were described.")
    if arch.components and not kinds & {"database", "storage"}:
        notes.append("No database or storage component: say where data is persisted.")
    if not any(re.search(r"auth|login|token|session|oauth|jwt", s, re.I) for s in arch.security):
        notes.append("Security notes do not mention authentication.")
    linked = {c.source for c in arch.connections} | {c.target for c in arch.connections}
    lonely = [c.name for c in arch.components if c.id not in linked and c.name not in linked]
    if arch.connections and lonely:
        notes.append(f"Not connected to anything: {', '.join(lonely[:5])}.")
    backends = [c for c in arch.components if c.kind in ("backend", "service")]
    if len(backends) == 1 and not kinds & {"cache", "queue", "worker"} and not arch.scalability:
        notes.append("A single backend with no cache, queue or scalability notes is a single point of failure.")
    if not arch.stack:
        notes.append("No technology stack was given.")
    return notes


def review_schema(schema: SchemaResult) -> list[str]:
    notes = []
    known = {e.name.lower() for e in schema.entities}
    for e in schema.entities:
        if not any(f.pk for f in e.fields):
            notes.append(f"`{e.name}` has no primary key.")
        for f in e.fields:
            if f.fk and f.fk.split(".")[0].lower() not in known:
                notes.append(f"`{e.name}.{f.name}` references `{f.fk}`, which is not in the schema.")
    for rel in schema.relationships:
        missing = [n for n in (rel.source, rel.target) if n.lower() not in known]
        if missing:
            notes.append(f"Relationship uses unknown entity {', '.join(f'`{m}`' for m in missing)}.")
    if schema.entities and not any(re.search(r"user|account|member", e.name, re.I) for e in schema.entities):
        notes.append("No user or account entity: say who owns the data.")
    return notes


def review_api(api: ApiResult) -> list[str]:
    notes = []
    seen: set[tuple[str, str]] = set()
    for ep in api.endpoints:
        key = (ep.method, ep.path)
        if key in seen:
            notes.append(f"Duplicate endpoint {ep.method} {ep.path}.")
        seen.add(key)
        public_write = ep.method != "GET" and not ep.auth_required
        if public_write and not re.search(r"auth|login|register|signup|sign-up|token|webhook", ep.path, re.I):
            notes.append(f"{ep.method} {ep.path} changes data without authentication.")
    if api.endpoints and not api.authentication:
        notes.append("The authentication scheme is not described.")
    return notes


# ------------------------------------------------------------------ documents


def render_ui_ux(d: ProductDesignResult) -> str:
    parts = ["# UI/UX concepts", d.summary or ""]
    parts.append("## User roles\n\n" + (
        "\n".join(f"- **{r.name}**: {', '.join(r.goals) or 'goals not stated'}" for r in d.user_roles)
        or "_None stated._"
    ))
    parts.append("## User flows")
    for flow in d.user_flows[:6]:
        steps = "\n".join(f"{i}. {s}" for i, s in enumerate(flow.steps, 1)) or "_No steps._"
        parts.append(f"### {flow.name}\n\n_Actor: {flow.actor}_\n\n{steps}\n\n{_mermaid(flow_diagram(flow.name, flow.steps))}")
    if not d.user_flows:
        parts.append("_No flows described._")
    rows = "\n".join(
        f"| {_cell(s.name)} | {_cell(s.route or '')} | {_cell(s.purpose)} | {_cell(', '.join(s.key_elements))} |"
        for s in d.screens
    )
    parts.append("## Screens\n\n| Screen | Route | Purpose | Key elements |\n| --- | --- | --- | --- |\n" + rows
                 if rows else "## Screens\n\n_None described._")
    parts.append("## Design principles\n\n" + _bullets(d.design_principles))
    parts.append("## Accessibility\n\n" + _bullets(d.accessibility))
    return "\n\n".join(p for p in parts if p).strip() + "\n"


def render_architecture(a: ArchitectureResult, references: list[dict], notes: list[str]) -> str:
    stack = "\n".join(
        f"| {_cell(s.layer)} | {_cell(s.choice)} | {_cell(s.reason)}"
        + (" " + " ".join(f"[{r}]" for r in s.reference_ids) if s.reference_ids else "")
        + f" | {_cell(', '.join(s.alternatives))} |"
        for s in a.stack
    )
    comps = "\n".join(f"| {_cell(c.name)} | {c.kind} | {_cell(c.responsibility)} |" for c in a.components)
    body = "\n\n".join([
        "# Architecture",
        a.summary,
        "## Technology stack\n\n| Layer | Choice | Why | Alternatives |\n| --- | --- | --- | --- |\n" + stack
        if stack else "## Technology stack\n\n_None given._",
        "## Components\n\n" + _mermaid(architecture_diagram(a))
        + ("\n\n| Component | Kind | Responsibility |\n| --- | --- | --- |\n" + comps if comps else ""),
        "## Data flow\n\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(a.data_flow, 1)) if a.data_flow
        else "## Data flow\n\n_Not described._",
        "## Deployment\n\n" + _bullets(a.deployment),
        "## Security\n\n" + _bullets(a.security),
        "## Scalability\n\n" + _bullets(a.scalability),
    ])
    return (body + _notes_section(notes) + _refs_footer(references, _used_refs(body))).strip() + "\n"


def render_schema(s: SchemaResult, references: list[dict], notes: list[str]) -> str:
    def keys(f) -> str:
        out = ["PK"] if f.pk else []
        if f.fk:
            out.append(f"FK → {f.fk}")
        out.append("required" if f.pk or not f.nullable else "nullable")
        return ", ".join(out)

    tables = []
    for e in s.entities:
        rows = "\n".join(
            f"| `{_cell(f.name)}` | {_cell(f.type)} | {keys(f)} | {_cell(f.note)} |" for f in e.fields
        )
        tables.append(f"### {e.name}\n\n{e.description}\n\n| Column | Type | Keys | Notes |\n| --- | --- | --- | --- |\n{rows}")
    rels = "\n".join(
        f"- **{r.source}** {r.cardinality.replace('_', ' ')} **{r.target}** ({r.label})" for r in s.relationships
    )
    body = "\n\n".join([
        "# Database schema",
        s.summary,
        "## Entity relationships\n\n" + _mermaid(er_diagram(s)),
        "## Tables\n\n" + ("\n\n".join(tables) if tables else "_No tables described._"),
        "## Relationships\n\n" + (rels or "_None described._"),
        "## Indexes\n\n" + _bullets(s.indexes),
        "## Notes\n\n" + _bullets(s.notes),
    ])
    return (body + _notes_section(notes) + _refs_footer(references, _used_refs(body))).strip() + "\n"


def render_api(api: ApiResult, references: list[dict], notes: list[str]) -> str:
    groups: dict[str, list] = {}
    for ep in api.endpoints:
        groups.setdefault(ep.group or "General", []).append(ep)
    sections = []
    for name, eps in groups.items():
        table = "\n".join(
            f"| `{ep.method}` | `{_cell(ep.path)}` | {_cell(ep.summary)} | {'yes' if ep.auth_required else 'no'} |"
            for ep in eps
        )
        details = "\n\n".join(
            f"#### `{ep.method} {ep.path}`\n\n{ep.summary}\n\n"
            + (f"- **Request:** {ep.request}\n" if ep.request else "")
            + (f"- **Response:** {ep.response}\n" if ep.response else "")
            + (f"- **Status codes:** {', '.join(ep.status_codes)}\n" if ep.status_codes else "")
            for ep in eps
        )
        sections.append(f"### {name}\n\n| Method | Path | Purpose | Auth |\n| --- | --- | --- | --- |\n{table}\n\n{details}")
    body = "\n\n".join([
        "# API specification",
        api.summary,
        f"**Base path:** `{api.base_path}`",
        "## Authentication\n\n" + (api.authentication or "_Not described._"),
        "## Endpoints\n\n" + ("\n\n".join(sections) if sections else "_None described._"),
        "## Errors\n\n" + (api.error_format or "_Not described._"),
        "## Conventions\n\n" + _bullets(api.conventions),
    ])
    return (body + _notes_section(notes) + _refs_footer(references, _used_refs(body))).strip() + "\n"


def render_prd(p: PrdResult, requirements: list[dict]) -> str:
    users = "\n".join(f"- **{u.name}**: {', '.join(u.needs) or 'needs not stated'}" for u in p.target_users)
    features = "\n".join(f"| {_cell(f.name)} | {f.priority} | {_cell(f.description)} |" for f in p.features)
    func = [r for r in requirements if r.get("kind") == "functional"]
    nonfunc = [r for r in requirements if r.get("kind") == "non_functional"]

    def req_table(rows: list[dict]) -> str:
        if not rows:
            return "_None stated._"
        return "| # | Requirement | Priority |\n| --- | --- | --- |\n" + "\n".join(
            f"| {i} | {_cell(r['text'])} | {r.get('priority', 'should')} |" for i, r in enumerate(rows, 1)
        )

    return "\n\n".join([
        "# Product requirements document",
        "## Overview\n\n" + (p.overview or "_Not stated._"),
        "## Problem\n\n" + (p.problem or "_Not stated._"),
        "## Goals\n\n" + _bullets(p.goals),
        "## Non-goals\n\n" + _bullets(p.non_goals),
        "## Target users\n\n" + (users or "_None stated._"),
        "## Scope\n\n**In scope**\n\n" + _bullets(p.scope_in) + "\n\n**Out of scope**\n\n" + _bullets(p.scope_out),
        "## Features\n\n| Feature | Priority | Description |\n| --- | --- | --- |\n" + features
        if features else "## Features\n\n_None stated._",
        "## Functional requirements\n\n" + req_table(func),
        "## Non-functional requirements\n\n" + req_table(nonfunc),
        "## Success metrics\n\n" + _bullets(p.success_metrics),
        "## Assumptions\n\n" + _bullets(p.assumptions),
        "## Risks\n\n" + _bullets(p.risks),
        "## Open questions\n\n" + _bullets(p.open_questions),
        "## Roadmap\n\nSee the Development roadmap section of this blueprint.",
    ]).strip() + "\n"


def render_roadmap(r: RoadmapResult) -> str:
    phases = []
    for i, ph in enumerate(r.phases, 1):
        tasks = "\n".join(
            f"| {_cell(t.title)} | {_cell(t.effort)} | {_cell(', '.join(t.depends_on))} |" for t in ph.tasks
        )
        phases.append(
            f"### Phase {i}: {ph.name}" + (f" ({ph.duration})" if ph.duration else "")
            + f"\n\n{ph.goal}\n\n"
            + ("| Task | Effort (estimate) | Depends on |\n| --- | --- | --- |\n" + tasks if tasks else "_No tasks._")
            + "\n\n**Deliverables**\n\n" + _bullets(ph.deliverables)
        )
    return "\n\n".join([
        "# Development roadmap",
        r.summary,
        "> Durations and efforts are rough estimates for planning, not commitments.",
        _mermaid(roadmap_diagram(r)),
        "## Phases\n\n" + ("\n\n".join(phases) if phases else "_No phases described._"),
        "## Milestones\n\n" + _bullets(r.milestones),
        "## Assumptions\n\n" + _bullets(r.assumptions),
    ]).strip() + "\n"


# ------------------------------------------------------------------ startup launch plan

SUPPORT_KIND_LABELS = {
    "incubator": "Incubator", "accelerator": "Accelerator", "grant": "Grant",
    "government_program": "Government programme", "investor_network": "Investor network",
    "coworking": "Coworking space", "mentorship": "Mentorship", "competition": "Competition",
    "other": "Support",
}
_NAME_WORD = re.compile(r"[a-z0-9]{3,}")


def _mentioned(name: str, refs: list[dict], ids: list[str]) -> bool:
    """The programme's name (most of its words) occurs in a passage it cites."""
    words = set(_NAME_WORD.findall(name.lower())) - {"the", "and", "for", "program", "programme"}
    if not words:
        return False
    for r in refs:
        if r["id"] in ids:
            text = f"{r.get('title') or ''} {r.get('content') or ''}".lower()
            if sum(1 for w in words if w in text) / len(words) >= 0.5:
                return True
    return False


_PROGRAMME_NAME = re.compile(
    r"\b(?:the\s+)?((?:[A-Z][\w&'’.-]*\s+){1,5}"
    r"(Fund|Challenge|Competition|Accelerator|Incubator|Programme|Program|Grant|Prize|Network|Hub|Lab))\b"
)


def _unverified_names(items: list[str], sources: str) -> tuple[list[str], list[str]]:
    """Replace programme-like proper names that no search source mentions with a generic phrase."""
    removed: list[str] = []

    def swap(m: re.Match) -> str:
        name = m.group(1).strip()
        if name.lower() in sources:
            return m.group(0)
        removed.append(name)
        return f"a {m.group(2).lower()}"

    return [_PROGRAMME_NAME.sub(swap, item) for item in items], removed


def review_launch_plan(p: LaunchPlanResult, refs: list[dict], status: str = "ok") -> list[str]:
    """Keep only programmes the web search really found; never show an invented organisation."""
    sources = " ".join(f"{r.get('title') or ''} {r.get('content') or ''}" for r in refs).lower()
    unverified: list[str] = []
    for field in ("funding_path", "first_customers", "team_and_hiring", "checklist", "legal_and_registration"):
        cleaned, removed = _unverified_names(getattr(p, field), sources)
        setattr(p, field, cleaned)
        unverified += removed
    for stage in p.stages:
        stage.actions, removed = _unverified_names(stage.actions, sources)
        unverified += removed
    kept, dropped = [], []
    for prog in p.support_programs:
        (kept if prog.reference_ids and _mentioned(prog.name, refs, prog.reference_ids) else dropped).append(prog)
    # a place known only from OpenStreetMap: the map says where it is, not how to apply
    osm = {r["id"] for r in refs if str(r.get("title") or "").endswith("(OpenStreetMap)")}
    for prog in kept:
        if prog.reference_ids and set(prog.reference_ids) <= osm:
            prog.how_to_apply = "Visit or contact them to ask about programmes, desks and prices (see map or website)."
    p.support_programs = kept
    cases = [c for c in p.case_studies if c.reference_ids and _mentioned(c.name, refs, c.reference_ids)]
    dropped += [c for c in p.case_studies if c not in cases]
    p.case_studies = cases
    notes = []
    if dropped:
        notes.append(
            f"Removed {len(dropped)} programme(s) or case studies that the sources did not mention: "
            + ", ".join(d.name for d in dropped[:6]) + "."
        )
    if unverified:
        notes.append("Replaced names the search did not confirm with a general description: "
                     + ", ".join(sorted(set(unverified))[:6]) + ".")
    if status == "off":
        notes.append("The web search could not be reached, so no local programmes are named.")
    elif not refs:
        notes.append("The web search returned nothing for this place, so no local programmes are named.")
    return notes


def _no_programmes(location: str, status: str, startup: bool = True) -> str:
    kinds = "incubators, accelerators and grants" if startup else "grants, loans and sector programmes"
    if status == "off":
        return ("_Local programmes come from a live web search, which could not be reached. "
                "Regenerate this section later to list " + kinds + " near you._")
    if not location:
        return ("_No location is known. Add your city and country to the project on the Understanding "
                "tab, then regenerate this section to find local " + kinds + "._")
    return (f"_The web search found no programmes for {location} that fit this idea. Regenerate this "
            "section later, or try a nearby larger city as the project location._")


def _premises(place: PremisesPlan, steps: list[str]) -> str:
    """The place this idea needs and the one best-value property the plan is calculated with."""
    out = [f"## The place this idea needs\n\n{place.summary}"]
    if place.not_needed:
        out.append(place.not_needed)
    if place.rent:
        out.append(
            "| Recommended to rent | Location | Size | Asking rent per month |\n| --- | --- | --- | --- |\n"
            f"| [{_cell(place.title)}]({place.url}) | {_cell(place.locality)} | {_cell(place.size) or 'not stated'} "
            f"| {place.rent} |")
        out.append(f"**Why this one:** {place.reason}.")
        out.append(f"_Read on {place.source} on {place.checked}. An advert can be let or changed any day: "
                   "confirm the rent, and that this use is permitted there, before you commit. Every other option, with its rent, "
                   "is on the project's Understanding page._")
    elif place.needs_space and place.status == "no_source":
        out.append("_No source of advertised rents can be read for this location, so the plan states no rent._")
    elif place.needs_space and place.status in ("ok", "busy"):
        out.append("_No advert that fits this idea's size could be read near this location, so the plan states "
                   "no rent._")
    title = "How to secure it" if place.needs_space else "Working without rented space"
    return "\n\n".join([*out, f"### {title}\n\n{_bullets(steps)}"])


def render_launch_plan(p: LaunchPlanResult, refs: list[dict], notes: list[str], status: str = "ok") -> str:
    by_id = {r["id"]: r for r in refs}
    startup = p.place is None or p.place.startup_places
    stages = []
    for i, st in enumerate(p.stages, 1):
        head = f"### Stage {i}: {st.name}" + (f" ({st.timeframe})" if st.timeframe else "")
        cost = f"\n\n**Cost (estimate):** {st.cost_estimate}" if st.cost_estimate else ""
        stages.append(f"{head}\n\n{st.goal}\n\n{_bullets(st.actions)}{cost}")
    rows = []
    for prog in p.support_programs:
        src = by_id.get(prog.reference_ids[0]) if prog.reference_ids else None
        link = f"[{src.get('title') or 'source'}]({src['url']})" if src and src.get("url") else "—"
        cites = " ".join(f"[{r}]" for r in prog.reference_ids)
        rows.append(
            f"| {_cell(prog.name)} {cites} | {SUPPORT_KIND_LABELS.get(prog.kind, 'Support')} | "
            f"{_cell(prog.why)} | {_cell(prog.how_to_apply)} | {link} |"
        )
    programmes = (
        "| Programme | Type | Why it fits | How to apply | Source |\n| --- | --- | --- | --- | --- |\n"
        + "\n".join(rows)
        if rows
        else _no_programmes(p.location, status, startup)
    )
    where = p.location or "your area"
    cases = []
    for case in p.case_studies:
        src = by_id.get(case.reference_ids[0]) if case.reference_ids else None
        link = f" ([source]({src['url']}))" if src and src.get("url") else ""
        cites = " ".join(f"[{r}]" for r in case.reference_ids)
        cases.append(f"- **{case.name}** {cites}: {case.what_they_did}"
                     + (f"\n  - _Lesson:_ {case.lesson}" if case.lesson else "") + link)
    place_rows = []
    for w in p.workspaces:
        link = f"[website]({w.website})" if w.website else ""
        link += (" · " if link else "") + f"[map]({w.osm_url})" if w.osm_url else ""
        place_rows.append(f"| {_cell(w.name)} | {'Incubator / tech park' if w.kind == 'incubator' else 'Coworking / shared office'} "
                          f"| {_cell(w.address) or '—'} | {link or '—'} |")
    places_block = (
        "| Place | Type | Address | Links |\n| --- | --- | --- | --- |\n" + "\n".join(place_rows)
        + "\n\n_From OpenStreetMap. Ask each place for current prices, day passes and availability._"
        if place_rows else
        ("_No coworking spaces or incubators are mapped in OpenStreetMap for this place yet._"
         if p.location else "_Add your city and country to the project to list places near you._")
    )
    case_block = "\n".join(cases) if cases else (
        "_No successful startups with a similar idea were found in the sources yet. Research the "
        "project or upload case studies to the Documents tab, then regenerate this section._")
    body = "\n\n".join([
        "# Startup launch plan",
        p.summary,
        f"**Location:** {p.location or 'not given (steps are general)'}",
        "> Timeframes and costs are rough estimates. Programmes come from a live web search; "
        "check eligibility and deadlines on their own websites before applying.",
        "## Stages\n\n" + ("\n\n".join(stages) if stages else "_No stages described._"),
        f"## {'Incubators, accelerators and funding' if startup else 'Programmes and funding'} in {where}\n\n{programmes}",
        f"## Startups that succeeded with a similar idea\n\n{case_block}",
        _premises(p.place, p.premises) if p.place
        else "## Start cheaply: where to work or sell from\n\n" + _bullets(p.premises),
        *([f"## Places to work from in {where}\n\n{places_block}"] if startup else []),
        "## Register the business\n\n" + _bullets(p.legal_and_registration),
        "## Licences and compliance\n\n" + _bullets(p.licences_and_compliance),
        "## Funding path\n\n" + _bullets(p.funding_path),
        "## Banking and finance\n\n" + _bullets(p.banking_and_finance),
        "## Team and hiring\n\n" + _bullets(p.team_and_hiring),
        "## First customers\n\n" + _bullets(p.first_customers),
        # plain bullets: "- [ ]" task items show as empty squares in the page, PDF and Word exports
        "## Next 90 days\n\n" + "\n".join(f"- {c}" for c in p.checklist if c.strip()) if p.checklist else "## Next 90 days\n\n_None stated._",
        "## Assumptions\n\n" + _bullets(p.assumptions),
    ])
    used = _used_refs(body)
    sources = [r for r in refs if r["id"] in used]
    footer = ""
    if sources:
        footer = "\n\n## Local sources (web search)\n\n" + "\n".join(
            f"- [{r['id']}] {r.get('title') or 'Untitled'}" + (f" ({r['url']})" if r.get("url") else "") for r in sources
        )
    return (body + _notes_section(notes) + footer).strip() + "\n"
