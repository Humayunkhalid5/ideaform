"""Grounding: every extracted value must be backed by a verbatim quote that is really in the source.

Three deterministic steps that run after any extraction and before anything is stored:

1. **Verify** (``verify_quote``): the quote must appear in the source text. Both sides are
   normalised (Unicode, case, quotes and dashes, Markdown table pipes and emphasis, whitespace)
   and compared with rapidfuzz ``partial_ratio``; a score of ``GROUNDING_MIN_SCORE`` (88) or more
   passes. Short quotes must match exactly, since a fuzzy match of a few characters proves nothing.
2. **Abstain** (``ground_fields``): a field whose quote is missing or fails, or whose value is not
   in its own quote, is set to ``None`` and logged. A record with no verified field left is dropped.
3. **Normalise and deduplicate** (``canonical_url``, ``normalize_phone``, ``dedupe_records``):
   records about the same entity are merged, keeping the best-verified one and the union of their
   evidence quotes.

``GroundedValue`` / ``ground_model`` give the same rules to Pydantic schemas that a model fills:
each field is ``{"value": ..., "evidence_quote": ...}`` and may be ``null``.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import BaseModel

logger = logging.getLogger(__name__)

GROUNDING_MIN_SCORE = 88.0
EXACT_BELOW_CHARS = 12  # quotes shorter than this must be found exactly
MIN_QUOTE_CHARS = 4

_QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'", "\u2032": "'",
                         "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u2033": '"',
                         "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-",
                         "\u2212": "-", "\u00a0": " ", "\u2026": "..."})
_MD_NOISE = re.compile(r"[|*_`#>]+|^-{3,}$", re.M)
_WS = re.compile(r"\s+")


def normalize_for_match(text: str | None) -> str:
    """The comparable form of a text: NFKC, lower case, plain quotes and dashes, no Markdown marks."""
    text = unicodedata.normalize("NFKC", text or "").translate(_QUOTES).lower()
    text = _MD_NOISE.sub(" ", text)
    return _WS.sub(" ", text).strip()


@dataclass(frozen=True)
class QuoteCheck:
    verified: bool
    score: float


def verify_quote(quote: str | None, source: str | None, threshold: float = GROUNDING_MIN_SCORE,
                 *, normalized_source: str | None = None) -> QuoteCheck:
    """Is ``quote`` (nearly) verbatim in ``source``? Score 0-100 from rapidfuzz ``partial_ratio``."""
    from rapidfuzz import fuzz

    q = normalize_for_match(quote)
    s = normalized_source if normalized_source is not None else normalize_for_match(source)
    if len(q) < MIN_QUOTE_CHARS or not s:
        return QuoteCheck(False, 0.0)
    if q in s:
        return QuoteCheck(True, 100.0)
    if len(q) < EXACT_BELOW_CHARS:
        return QuoteCheck(False, 0.0)
    if len(q) > len(s):
        # partial_ratio would look for the *source* inside the quote: a long invented quote
        # that contains a short source would pass
        score = fuzz.ratio(q, s)
    else:
        score = fuzz.partial_ratio(q, s)
    return QuoteCheck(score >= threshold, round(float(score), 1))


def value_in_quote(value: Any, quote: str | None, threshold: float = GROUNDING_MIN_SCORE) -> bool:
    """The extracted value must be what the quote says, not a different value next to a real quote."""
    if isinstance(value, bool):
        return True  # a flag is judged by its quote alone
    text = str(value).strip()
    if not text:
        return False
    if re.fullmatch(r"[+\d\s().-]{6,}", text):  # phone-like: compare the digits
        digits = re.sub(r"\D", "", text)
        return bool(digits) and digits[-7:] in re.sub(r"\D", "", quote or "")
    return verify_quote(text, quote, threshold).verified


# ------------------------------------------------------------------ field-level grounding


@dataclass
class GroundedRecord:
    fields: dict[str, Any]  # every field; ungrounded ones are None
    evidence: dict[str, str] = field(default_factory=dict)  # field -> verified verbatim quote
    scores: dict[str, float] = field(default_factory=dict)
    rejected: list[str] = field(default_factory=list)  # fields nulled by the check

    @property
    def verified_count(self) -> int:
        return len(self.evidence)

    @property
    def verified(self) -> bool:
        return bool(self.evidence)


def ground_fields(
    values: dict[str, Any],
    quotes: dict[str, str | None],
    source: str,
    *,
    always_keep: Iterable[str] = (),
    critical: Iterable[str] = (),
    threshold: float = GROUNDING_MIN_SCORE,
    context: str = "",
) -> GroundedRecord | None:
    """Keep only the values whose quote is in ``source`` and says that value.

    ``always_keep`` names fields that are not claims about the source (an id, the page url).
    ``critical`` fields are logged at warning level when they fail. Returns ``None`` when no
    field could be verified: the record has nothing that the source proves.
    """
    keep, crit = set(always_keep), set(critical)
    norm_source = normalize_for_match(source)
    out = GroundedRecord(fields={})
    for name, value in values.items():
        if name in keep:
            out.fields[name] = value
            continue
        if value is None or (isinstance(value, str) and not value.strip()):
            out.fields[name] = None  # abstained: nothing to verify
            continue
        quote = (quotes.get(name) or "").strip()
        check = verify_quote(quote, source, threshold, normalized_source=norm_source)
        if check.verified and value_in_quote(value, quote, threshold):
            out.fields[name] = value
            out.evidence[name] = quote
            out.scores[name] = check.score
            continue
        out.fields[name] = None
        out.rejected.append(name)
        logger.log(
            logging.WARNING if name in crit else logging.INFO,
            "grounding: dropped ungrounded field",
            extra={"grounding": {"field": name, "score": check.score, "critical": name in crit,
                                 "quote_found": check.verified, "context": context[:200]}},
        )
    if not out.evidence:
        logger.warning("grounding: dropped record with no verified field",
                       extra={"grounding": {"context": context[:200], "rejected": out.rejected}})
        return None
    return out


class GroundedValue(BaseModel):
    """One extracted field: the value and the verbatim words of the source that state it."""

    value: str | None = None
    evidence_quote: str | None = None


def ground_model(model: BaseModel, source: str, **kwargs) -> GroundedRecord | None:
    """``ground_fields`` for a schema whose fields are ``GroundedValue`` (others are kept as they are)."""
    values: dict[str, Any] = {}
    quotes: dict[str, str | None] = {}
    plain: list[str] = []
    for name in type(model).model_fields:
        item = getattr(model, name)
        if isinstance(item, GroundedValue):
            values[name], quotes[name] = item.value, item.evidence_quote
        else:
            values[name] = item
            plain.append(name)
    return ground_fields(values, quotes, source, always_keep=[*plain, *kwargs.pop("always_keep", ())], **kwargs)


# ------------------------------------------------------------------ normalisation

_TRACKING = re.compile(r"^(utm_\w+|fbclid|gclid|dclid|msclkid|mc_cid|mc_eid|igshid|yclid|_ga|_gl|ref|ref_src|source)$",
                       re.I)


def canonical_url(url: str | None, *, keep_www: bool = False) -> str:
    """Lower-case scheme and host, no default port, fragment, tracking parameters or trailing slash.

    ``www.`` is dropped too (a comparison key), unless ``keep_www`` asks for an address to show
    and open: some sites answer only on one of the two.
    """
    raw = (url or "").strip()
    if not raw:
        return ""
    if "://" not in raw:
        raw = f"https://{raw}"
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError:
        return raw
    host = (parts.hostname or "").lower()
    if not keep_www:
        host = host.removeprefix("www.")
    if port and not ((parts.scheme == "http" and port == 80) or (parts.scheme == "https" and port == 443)):
        host = f"{host}:{port}"
    query = urlencode(sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                             if not _TRACKING.match(k)))
    path = re.sub(r"/{2,}", "/", parts.path).rstrip("/")
    return urlunsplit((parts.scheme.lower() or "https", host, path, query, ""))


def normalize_whitespace(text: str | None) -> str:
    return _WS.sub(" ", unicodedata.normalize("NFKC", text or "")).strip()


def normalize_phone(phone: str | None, country_code: str = "") -> str:
    """``+<digits>`` when the number has an international prefix, otherwise its digits.

    "0092 42 111-222-333" -> "+9242111222333"; "(042) 3577 1234" -> "04235771234". The first of
    several numbers ("a; b") is kept. ``country_code`` is a calling code ("92") used to make a
    national number international.
    """
    first = re.split(r"[;,/]| or ", phone or "")[0].strip()
    digits = re.sub(r"\D", "", first)
    if not digits:
        return ""
    if first.startswith("+"):
        return f"+{digits}"
    if digits.startswith("00"):
        return f"+{digits[2:]}"
    if country_code and digits.startswith("0"):
        return f"+{country_code}{digits[1:]}"
    return digits


_NAME_STOP = re.compile(r"\b(the|pvt|private|ltd|limited|llc|inc|co|company|smc)\b")


def normalize_name(name: str | None) -> str:
    """Comparable entity name: case, accents, punctuation and legal suffixes removed."""
    text = unicodedata.normalize("NFKD", name or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower().replace("&", " and ")
    text = re.sub(r"[^\w\s]", " ", text)
    return _WS.sub(" ", _NAME_STOP.sub(" ", text)).strip()


def normalize_location(location: str | None) -> str:
    """Tidy a written address or place: single spaces, one comma between parts, no empty parts."""
    parts = [normalize_whitespace(p).strip(" .") for p in re.split(r"[,\n]", location or "")]
    seen: list[str] = []
    for part in parts:
        if part and part.lower() not in (s.lower() for s in seen):
            seen.append(part)
    return ", ".join(seen)


def location_key(location: str | None) -> str:
    return normalize_name(normalize_location(location))


# ------------------------------------------------------------------ deduplication


def dedupe_records(
    records: list[Any],
    *,
    url: Callable[[Any], str | None],
    name: Callable[[Any], str | None],
    address: Callable[[Any], str | None],
    score: Callable[[Any], int],
    merge: Callable[[Any, Any], None],
    same_url_ok: Callable[[Any, Any], bool] = lambda a, b: True,
) -> list[Any]:
    """Merge records about one entity, keyed by ``(canonical_url, name)`` or ``(name, address)``.

    Of each group the record with the highest ``score`` (verified non-null fields) is kept, in the
    position of the group's first record; ``merge(kept, other)`` folds each other one into it
    (evidence quotes, proofs). ``same_url_ok`` can veto a url match (chain branches share a site).
    """
    parent = list(range(len(records)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    by_url: dict[tuple[str, str], list[int]] = {}
    by_address: dict[tuple[str, str], int] = {}
    for i, rec in enumerate(records):
        n = normalize_name(name(rec))
        if not n:
            continue
        u = canonical_url(url(rec))
        if u:
            for j in by_url.get((u, n), []):
                if same_url_ok(records[j], rec):
                    parent[find(i)] = find(j)
                    break
            by_url.setdefault((u, n), []).append(i)
        a = location_key(address(rec))
        if a:
            if (n, a) in by_address:
                parent[find(i)] = find(by_address[(n, a)])
            else:
                by_address[(n, a)] = i

    groups: dict[int, list[int]] = {}
    for i in range(len(records)):
        groups.setdefault(find(i), []).append(i)
    out: list[tuple[int, Any]] = []
    for members in groups.values():
        best = max(members, key=lambda i: (score(records[i]), -i))
        for i in members:
            if i != best:
                merge(records[best], records[i])
        out.append((min(members), records[best]))
    return [rec for _, rec in sorted(out, key=lambda pair: pair[0])]


def merge_quotes(*lists: Iterable[dict]) -> list[dict]:
    """Union of evidence quote entries, keyed by (url, normalised quote), first one kept."""
    seen: set[tuple[str, str]] = set()
    out: list[dict] = []
    for items in lists:
        for item in items or []:
            key = (canonical_url(item.get("url")), normalize_for_match(item.get("quote") or item.get("excerpt")))
            if key not in seen:
                seen.add(key)
                out.append(item)
    return out
