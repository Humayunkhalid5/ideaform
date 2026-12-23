"""What each project category asks of the agents: one place, so the specification and the
blueprint read the user's choice the same way."""

from __future__ import annotations

# for the specification IdeaForm writes itself (nlp/autocomplete.py)
SPEC_FOCUS = {
    "business": """This is a BUSINESS: the venture comes first and software only supports it.
Decide the offer, who pays and how much, the first market, suppliers or partners, daily
operations and staffing, the kind of place it runs from (premises to rent, a workspace, or none),
and the licences and registration it needs. Mention incubators or coworking only for a team that
develops technology, never for a venture that serves people at its own premises. Requirements must cover the
customer's journey from discovery to repeat purchase, how money is taken and refunded, how the
service is delivered, and how the first customers are won. Keep the technology to the simplest
tools that run the business; do not turn a shop or service into a software product.""",
    "software": """This is SOFTWARE: the application itself is the product. Decide the platform
(web, mobile, desktop or API), every user role and its main screens, the data each role creates
and sees, integrations with other systems, and what is in the first release. Requirements must
cover each core task end to end, accounts and permissions, error and empty cases, and measurable
speed, availability and accessibility targets. Keep the business side to how it is paid for.""",
    "technology": """This is a TECHNOLOGY: the technical capability is the product (an algorithm,
a model, a device, infrastructure). Decide what goes in and what comes out, the method or hardware
approach, the data, components or compute it depends on, and the stages from proof of concept to
prototype to pilot. Requirements must cover the core capability with measurable targets (accuracy,
latency, range, power or throughput, as they apply), how it is tested and validated, failure and
safety behaviour, applicable standards, and the interface others use it through. An app or
dashboard is only that interface, never the whole product.""",
}

# for the blueprint sections (blueprint/generators.py)
BLUEPRINT_FOCUS = {
    "business": """Design for a venture: the screens, components and tasks that win, serve and
charge customers and run daily operations. Prefer ready-made or hosted tools (payments, booking,
messaging) over custom systems, and keep the technology small.""",
    "software": """Design for a software product: complete screens and flows for every role, a clear
split between client, API and data, integrations, automated tests, releases and monitoring.""",
    "technology": """Design around the core technical capability: its inputs, processing (algorithm,
model, device or infrastructure) and outputs come first, and the app or API is the interface to it.
Include the hardware, model or data pipeline layers it needs (a physical device is a component of
kind external), how results are measured and validated, and prototype stages before a full product.""",
}


def spec_focus(category: str | None) -> str:
    return SPEC_FOCUS.get(category or "", "")


def blueprint_focus(category: str | None) -> str:
    text = BLUEPRINT_FOCUS.get(category or "", "")
    return f"PROJECT CATEGORY: {category}. {text}\nThe idea and its requirements still decide the scope." if text else ""
