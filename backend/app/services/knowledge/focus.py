"""Requirement-focused RAG (no model calls, deterministic).

A short prompt like "build me a coffee website" used to search for "coffee" and pull in
whole documents about anything with coffee in it. Retrieval is now steered by what the
project actually needs:

* ``NeedProfile`` is built from the project's requirements (must and should first), its
  features, users and problem. Words that say nothing about the need ("app", "website",
  "build", "platform") are ignored, and the single topic word on its own is not enough.
* ``relevance`` scores a passage by how many distinct need terms it covers, so a passage
  that only shares the topic word ("coffee") scores low and is dropped.
* ``focus`` cuts a passage or a whole document down to the sentences that serve the
  requirements, each tagged with the requirement it supports. Only those excerpts are shown
  to the user and handed to the agents; the rest of the document stays out of the way.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from app.services.knowledge.text import ENGLISH_STOPWORDS

# words that describe almost any software or business idea, so they carry no signal
GENERIC = frozenset(
    """
    app apps application applications website websites site web online platform platforms system
    systems build builds building make create need needs want wants user users people customer
    customers product products service services business businesses company solution solutions
    tool tools feature features support allow allows able easy simple new use uses using via
    must should could will can may also provide provides including include includes based
    data information page pages mobile digital manage management ensure within each cannot
    ahead lets let get gets one two various first per minute minutes set specified duration
    achieve implement implements allow level system
    all any every not more most other others such only very much many some than then there
    these those which while when where what who whom how are was were has have had been being
    into from with without upon about over under between after before during per via its their
    shall enable enables enabled specify specified option options able ability capable through
    across along within without
    """.split()
)
# product-name filler: fine as needs ("order ahead"), useless as the subject, because almost
# any article contains "in order to" or "share" ("Coffee Order Hub" is about coffee)
NOT_A_SUBJECT = frozenset(
    """
    order hub finder match share sharing connect link pro plus smart easy quick central direct
    express hub portal market marketplace network space spot zone base box kit lab works
    """.split()
)
# words too common to show what a text is about on their own (subject candidates only)
GENERIC_SUBJECT = frozenset(
    """small big local new people user users customer customers lose loss price prices time day
    daily city town area country business company service services platform app system""".split()
)
# "... in Multan", "... across Pakistan": where an idea happens, cut from what it is about
PLACE_PHRASE = re.compile(r"(?<![A-Za-z])(?:in|across|around|near|from|of)\s+[A-Z]")
# everyday subject words that need a second subject word beside them to count
COMMON_SUBJECT = frozenset(
    """home cook food shop care work job book pay rent ride car house office school farm health
    learn study meal water power market store""".split()
)
_WORD = re.compile(r"[a-z][a-z0-9+#-]{2,}")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")
PRIORITY_WEIGHT = {"must": 3.0, "should": 2.0, "could": 1.0}


def _stem(word: str) -> str:
    # "process", "access", "status", "analysis" keep their ending
    if word.endswith(("ss", "us", "is")):
        return word
    for suffix in ("ings", "ing", "ies", "ers", "es", "ed", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[: -len(suffix)] + ("y" if suffix == "ies" else "")
    return word


def _pairs(text: str) -> list[tuple[str, str]]:
    """(stem, word as written) for the meaningful words of a text, first occurrence only."""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for w in _WORD.findall((text or "").lower()):
        if w in ENGLISH_STOPWORDS or w in GENERIC:
            continue
        s = _stem(w)
        if s not in GENERIC and s not in seen:
            seen.add(s)
            out.append((s, w))
    return out


def terms_of(text: str) -> list[str]:
    """Meaningful, stemmed words of a text (stopwords and generic words removed)."""
    return [s for s, _ in _pairs(text)]


@dataclass
class Need:
    """One requirement (or feature) and the terms that identify text serving it."""

    label: str
    terms: list[str]
    weight: float = 1.0


@dataclass
class NeedProfile:
    topic: list[str] = field(default_factory=list)  # the idea's subject words ("coffee")
    needs: list[Need] = field(default_factory=list)
    surface: dict[str, str] = field(default_factory=dict)  # stem -> the word as written

    def words(self, terms: Iterable[str]) -> list[str]:
        """Stems back to real words, for search queries ("proces" -> "process")."""
        return [self.surface.get(t, t) for t in terms]

    @property
    def weights(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for need in self.needs:
            for t in need.terms:
                out[t] = max(out.get(t, 0.0), need.weight)
        for t in self.topic:
            out.setdefault(t, 0.5)
        return out

    def query_terms(self, limit: int = 10) -> list[str]:
        """The strongest need words, for building search queries (topic excluded, as written)."""
        ranked = sorted(self.weights.items(), key=lambda kv: -kv[1])
        return self.words([t for t, _ in ranked if t not in self.topic][:limit])

    def top_needs(self, limit: int = 6) -> list[Need]:
        return sorted(self.needs, key=lambda n: -n.weight)[:limit]


def build_profile(
    title: str,
    structured: dict | None,
    requirements: Iterable[dict] = (),
    idea_text: str = "",
) -> NeedProfile:
    """``requirements``: dicts with ``description`` and ``priority`` (stored rows)."""
    s = structured or {}
    # the subject ("coffee", "tutor"): from the title, which names the thing, not the need
    topic = ([t for t in terms_of(title) if t not in NOT_A_SUBJECT][:4]
             or [t for t in terms_of(s.get('problem') or idea_text) if t not in NOT_A_SUBJECT][:3])
    needs: list[Need] = []
    surface: dict[str, str] = {}
    for text in [title, s.get("problem") or "", idea_text, *(r.get("description") or "" for r in requirements),
                 *map(str, s.get("key_features") or []), *map(str, s.get("target_users") or [])]:
        for stem, word in _pairs(text):
            surface.setdefault(stem, word)
    for r in requirements:
        terms = terms_of(r.get("description") or "")
        if terms:
            needs.append(Need(label=r.get("description") or "", terms=terms[:8],
                              weight=PRIORITY_WEIGHT.get(r.get("priority") or "should", 2.0)))
    for feature in s.get("key_features") or []:
        terms = terms_of(str(feature))
        if terms:
            needs.append(Need(label=str(feature), terms=terms[:6], weight=2.5))
    for user in s.get("target_users") or []:
        terms = terms_of(str(user))
        if terms:
            needs.append(Need(label=f"Users: {user}", terms=terms[:4], weight=1.5))
    if not needs:  # nothing extracted yet: the idea text itself is the only need
        needs.append(Need(label="The idea", terms=terms_of(idea_text)[:10], weight=1.0))
    if len(topic) < 2 and (s.get("target_users") or s.get("problem")):
        # a one-word title is usually a new brand ("FarmLink"): only namesakes mention it, so the
        # subject is who the idea serves ("vegetable", "farmer") instead of the brand
        described: list[str] = []
        for text in [*(s.get("target_users") or [])[:1], s.get("problem") or ""]:
            # "small vegetable farmers in Multan": the place is where, not what the idea is about
            what = PLACE_PHRASE.split(str(text))[0]
            for t in terms_of(what):
                if t not in NOT_A_SUBJECT and t not in GENERIC_SUBJECT and t not in described and len(described) < 3:
                    described.append(t)
        topic = described or topic
    return NeedProfile(topic=topic, needs=needs, surface=surface)


@dataclass
class Relevance:
    score: float
    matched: list[str]
    best_need: str | None


@dataclass
class _Match:
    need: Need | None  # the ONE requirement the text covers best
    hits: int  # how many of that requirement's own terms it contains (topic excluded)
    topic: bool  # it is about the project's subject ("coffee")


def _match(present: set[str], profile: NeedProfile) -> _Match:
    """Cohesive matching: words must come from the same requirement to count together.

    Summing words across all requirements let unrelated text through ("limit pricing" hit
    "rate limiting", "network effects" hit "network traffic"), so only the best single
    requirement's coverage counts.
    """
    topic = set(profile.topic)
    best, best_hits = None, 0
    for need in profile.needs:
        hits = sum(1 for t in need.terms if t in present and t not in topic)
        if hits > best_hits or (hits and hits == best_hits and best and need.weight > best.weight):
            best, best_hits = need, hits
    # about the subject: a distinctive subject word ("tiffin"), or two of them; an everyday one
    # alone ("home" appears in a biography) is not enough when the subject has several words
    found = topic & present
    about = len(found) >= 2 or len(topic) < 2 and bool(found) or bool(found - COMMON_SUBJECT)
    return _Match(need=best, hits=best_hits, topic=about)


def relevance(text: str, profile: NeedProfile) -> Relevance:
    """How well ``text`` serves the project's needs (topic words alone count for little)."""
    present = set(terms_of(text))
    m = _match(present, profile)
    weights = profile.weights
    matched = [t for t in weights if t in present]
    score = (m.hits * (m.need.weight if m.need else 0.0) * 2) + (1.0 if m.topic else 0.0)
    return Relevance(score=round(score, 2), matched=matched,
                     best_need=m.need.label if m.need and m.hits else None)


def _passes(m: _Match, profile: NeedProfile, min_need_terms: int) -> bool:
    need_terms = {t for n in profile.needs for t in n.terms} - set(profile.topic)
    if len(need_terms) < 4:  # very thin profile (vague idea): one real need term is enough
        return m.hits >= 1
    # several words of ONE requirement, or the project's subject plus one of its needs
    return m.hits >= min_need_terms or (m.topic and m.hits >= 1)


def is_relevant(text: str, profile: NeedProfile, min_need_terms: int = 2) -> bool:
    """Does ``text`` serve a requirement of this project (not just share words with it)?"""
    return _passes(_match(set(terms_of(text)), profile), profile, min_need_terms)


@dataclass
class Excerpt:
    text: str
    need: str | None
    score: float
    hits: int = 0  # terms of its best requirement it contains
    topic: bool = False  # mentions the project's subject


STRONG_HITS = 3


def is_specific(text: str, profile: NeedProfile) -> bool:
    """About THIS project, not just the same vocabulary: names the subject, or covers one
    requirement strongly. A general article ("Business model", "Pricing strategy") that never
    mentions the subject fails unless a passage of it matches a requirement closely."""
    m = _match(set(terms_of(text)), profile)
    return m.topic or m.hits >= STRONG_HITS


def sentences(text: str) -> list[str]:
    flat = " ".join((text or "").split())
    return [s.strip() for s in _SENTENCE.split(flat) if len(s.strip()) >= 25]


def focus(text: str, profile: NeedProfile, max_sentences: int = 3, max_chars: int = 450) -> list[Excerpt]:
    """The sentences of ``text`` that serve the needs best, in their original order."""
    scored = []
    for i, sentence in enumerate(sentences(text)):
        if not is_relevant(sentence, profile):
            continue  # only sentences that serve a requirement on their own
        rel = relevance(sentence, profile)
        m = _match(set(terms_of(sentence)), profile)
        scored.append((rel.score, i, sentence, rel.best_need, m.hits, m.topic))
    top = sorted(scored, key=lambda x: -x[0])[:max_sentences]
    out, used = [], 0
    for score, _, sentence, need, hits, topic in sorted(top, key=lambda x: x[1]):
        if used + len(sentence) > max_chars and out:
            break
        out.append(Excerpt(text=sentence[:max_chars], need=need, score=score, hits=hits, topic=topic))
        used += len(sentence)
    return out


def focused_text(text: str, profile: NeedProfile, max_chars: int = 450) -> str:
    """The focused excerpt as one string; falls back to the start of the text."""
    parts = focus(text, profile, max_chars=max_chars)
    if not parts:
        flat = " ".join((text or "").split())
        return flat[:max_chars]
    return " … ".join(p.text for p in parts)[:max_chars]


def match_text(text: str, profile: NeedProfile) -> _Match:
    """Public view of the cohesive match: the best requirement, its hits, and the subject."""
    return _match(set(terms_of(text)), profile)


def is_authentic(text: str, profile: NeedProfile, kb: str | None, source_type: str | None = None) -> bool:
    """May this text be shown or used as evidence FOR THIS PROJECT?

    * A page crawled for the project (KB-C web) must be about the project's subject: sharing
      vocabulary with one long requirement is not enough (a general article on "subscriptions
      in publishing" is not evidence for a coffee-ordering site).
    * A document the user uploaded was chosen by them: it counts when it is about the subject
      or covers one requirement closely.
    * The shared knowledge bases (KB-A business, KB-B technical) hold curated material on many
      topics: a passage counts when it is about the subject or covers one requirement closely.
    """
    m = match_text(text, profile)
    if not _passes(m, profile, 2):
        return False
    if kb == "C" and source_type != "upload":
        return m.topic
    if source_type == "dataset":
        # a dataset profile is mostly column names ("customer, address, category, size"), which
        # match many requirements word for word: it counts only when it is about the subject
        return m.topic
    return m.topic or m.hits >= STRONG_HITS
