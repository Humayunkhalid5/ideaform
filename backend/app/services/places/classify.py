"""Rule-based NLP over map tags and page text: what a place is, and which words prove it.

Everything here copies text from a source. No model writes a name, an address or a snippet,
so a listing cannot contain something the source does not say.
"""

from __future__ import annotations

import re

INCUBATOR = re.compile(
    r"\bincubat\w*|\baccelerat(?:or|ors|ion)\b|\bstart-?\s?up (?:cent|hub|lab|studio)\w*|\blaunch\s?pad\b", re.I)
INNOVATION = re.compile(
    r"\binnovation (?:cent(?:re|er)|hub|lab|park|district|campus)|\b(?:software|science|technology|techno|tech|it)"
    r"(?: technology)? ?(?:park|hub|city|tower)\b|\b(?:hacker|maker) ?space\b|\bfab ?lab\b", re.I)
COWORKING = re.compile(r"\bco-?\s?working\b|\bco-?work\b|\bshared (?:office|workspace)", re.I)
SERVICED = re.compile(
    r"\bbusiness cent(?:re|er)\b|\bexecutive suites?\b|\b(?:serviced|virtual|furnished) offices?\b", re.I)
SUPPORT = re.compile(
    r"chambers? of|\bcommerce\b|\binvestment\b|\btrade\b|\bexport|\bentrepreneur|\bsmall (?:and|&) medium|\bsmeda\b|"
    r"\bsmall business|\benterprise\b|\bindustr(?:y|ies|ial)\b|\btechnology\b|\binformation tech|\bproductivity\b|"
    r"\bcompan(?:y|ies) (?:house|regist)|\bsecurities\b|\bintellectual property|\bpatent|\bskills?\b|\beconomic\b", re.I)
FINANCE = re.compile(r"\bventure|\bcapital\b|\bmicro-?finance|\binvest|\bfund(?:s|ing)?\b", re.I)

# parts of a campus that mappers tag like the university itself
CAMPUS_PART = re.compile(
    r"\bparking\b|\blibrary\b|cafe|\bcanteen\b|\badmission|\bexamination|\bdepartment\b|\bdept\b|\bhostel\b|"
    r"\bmosque\b|\bgate\b|\bstudent serv|\bblock\b|شعبہ|پارکنگ", re.I)

UNIVERSITY_KIND = {"university": "University", "research_institute": "Research institute"}
_ONE_BUSINESS = ("amenity", "shop", "healthcare", "craft", "tourism", "leisure", "office")
OFFICE_COMPANY = {"it": "IT company", "software": "Software company", "web_design": "Web design company"}


def classify(tags: dict) -> tuple[str, str] | None:
    """(category, plain-words kind) of a mapped object, or None when it is not about starting up."""
    name = " ".join(filter(None, (tags.get("name:en"), tags.get("name"))))
    amenity, office = tags.get("amenity", ""), tags.get("office", "")
    building, shop = tags.get("building", ""), tags.get("shop", "")
    if CAMPUS_PART.search(name) and (amenity in UNIVERSITY_KIND or tags.get("landuse")):
        return None
    if amenity in UNIVERSITY_KIND and not INCUBATOR.search(name):
        return "university", UNIVERSITY_KIND[amenity]
    if INCUBATOR.search(name):
        return "incubator", "Accelerator" if re.search("accelerat", name, re.I) else "Incubator"
    if amenity == "coworking_space" or office == "coworking" or COWORKING.search(name):
        return "coworking", "Coworking space"
    if tags.get("leisure") == "hackerspace":
        return "innovation", "Makerspace"
    if INNOVATION.search(name):
        return "innovation", "Technology park" if re.search("park|city", name, re.I) else "Innovation hub"
    if office == "research":
        return "university", "Research centre"
    if office == "estate_agent":
        return "rental", "Real estate agent"
    if SERVICED.search(name):
        return "rental", "Business centre"
    if office in OFFICE_COMPANY:
        return "company", OFFICE_COMPANY[office]
    if office in ("government", "association", "foundation", "ngo") and SUPPORT.search(name):
        return "support", "Government office" if office == "government" else "Business association"
    if office in ("financial", "investment", "venture_capital") or (office and FINANCE.search(name)):
        return "support", "Finance office"
    if building == "office":
        return "commercial", "Office building"
    if shop != "mall" and any(tags.get(k) for k in _ONE_BUSINESS):
        return None  # a clinic or a shop that fills its building, not space to rent
    if shop == "mall":
        return "commercial", "Commercial plaza"
    if building == "commercial":
        return "commercial", "Commercial building"
    if tags.get("landuse") == "commercial":
        return "commercial", "Commercial area"
    return None


# Wikidata classes, most specific first
WIKIDATA_CLASSES = {
    "Q1132207": ("incubator", "Incubator"),
    "Q4086495": ("incubator", "Accelerator"),
    "Q97307779": ("coworking", "Coworking space"),
    "Q28689074": ("innovation", "Innovation hub"),
    "Q1281153": ("innovation", "Technology park"),
    "Q1976594": ("innovation", "Science park"),
    "Q338313": ("commercial", "Business park"),
    "Q3918": ("university", "University"),
    "Q31855": ("university", "Research institute"),
}
# filed under research institutes in Wikidata, but nothing a founder would visit for it
WIKIDATA_SKIP = re.compile(r"hospital|cardiolog|clinic|garden|museum|\bzoo\b|library|cemetery|shrine", re.I)

# ------------------------------------------------------------------ page text

_SPACE = (
    r"offices?|desks?|work ?spaces?|co-?working|commercial (?:property|properties|space|spaces|shops?|units?|floors?|"
    r"plazas?|buildings?)|meeting rooms?|business cent(?:re|er)s?")
_LET_STRICT = r"for rent|to let|for lease|on rent|on lease|to rent|rent(?:al|als|ing)?|leas(?:e|es|ing)"
_LET = _LET_STRICT + (
    r"|per (?:month|day|desk|seat)|monthly|memberships?|day pass(?:es)?|hot desks?|dedicated desks?|"
    r"private offices?|book a (?:tour|desk|visit)")
_SPACE_RE = re.compile(rf"\b(?:{_SPACE})\b", re.I)
_LET_RE = re.compile(rf"\b(?:{_LET})\b", re.I)
_LET_STRICT_RE = re.compile(rf"\b(?:{_LET_STRICT})\b", re.I)
PRICE = re.compile(r"(?:PKR|Rs\.?|USD|US\$|EUR|GBP|AED|INR|[$€£₹])\s?\d[\d,.]*", re.I)
NOISE = re.compile(
    r"cookie|privacy policy|all rights reserved|©|copyright|javascript|subscribe|log ?in\b|sign ?up|"
    r"forgot password|your browser|lorem ipsum|google workspace", re.I)
PARKED = re.compile(
    r"domain (?:is|may be|name is) (?:for sale|available)|buy this domain|parked (?:free|domain)|"
    r"account (?:has been )?suspended|index of /|default web page|website is under construction", re.I)
CAN_OFFER_SPACE = {"coworking", "rental", "commercial", "incubator", "innovation"}
TOPIC = {
    "incubator": re.compile(r"incubat|accelerat|start-?up|mentor|cohort|founder", re.I),
    "innovation": re.compile(r"innovat|technolog|research|start-?up|software|science", re.I),
    "coworking": re.compile(r"co-?work|workspace|shared office|desk|private office", re.I),
    "rental": re.compile(r"real estate|propert|commercial|office|\brent|\blease", re.I),
    "commercial": re.compile(r"office|commercial|floor|tenant|tower|plaza|retail|business", re.I),
    "university": re.compile(r"universit|campus|research|student|facult", re.I),
    "support": re.compile(r"business|trade|invest|enterprise|entrepreneur|industry|fund|financ|export|compan", re.I),
    "company": re.compile(r"software|technolog|digital|develop|solution|IT services|cloud|\bapps?\b", re.I),
}


def offers_space(sentence: str, kind: str) -> bool:
    """Does this sentence say that office, desk or commercial space can be rented?"""
    let = _LET_STRICT_RE if kind == "Real estate agent" else _LET_RE
    return bool(_SPACE_RE.search(sentence) and let.search(sentence))


_GENERIC = set(
    "the and for of pvt private limited ltd company group real estate estates property properties associates "
    "consultants marketing builders office offices centre center tower plaza building business park technology "
    "technologies software solutions university institute college commercial coworking space spaces house "
    "services international national pakistan head main branch city market trade".split())


def name_words(name: str) -> set[str]:
    """The distinctive words of a name ("Colossal Offices" -> {"colossal"})."""
    return {w for w in re.findall(r"[a-z0-9]{3,}", name.lower()) if w not in _GENERIC}


def is_about(name: str, host: str, text: str) -> bool:
    """Is the page about this place? Guards against a dead domain that now serves something else."""
    words = name_words(name)
    hay = f"{host.replace('-', '')} {text}".lower()
    if not words:
        return " ".join(name.lower().split()) in hay
    return sum(w in hay for w in words) * 2 >= len(words)


_PROGRAMME = re.compile(
    r"\bincubat(?:or|ion)\b|\baccelerator\b|\binnovation (?:cent(?:re|er)|hub|lab)|\bentrepreneurship (?:cent(?:re|er)|hub)|"
    r"\bstart-?up (?:cent(?:re|er)|hub)", re.I)


def programme_name(text: str) -> str | None:
    """A link text or heading that names an incubator or innovation centre, as it is written."""
    flat = " ".join(text.split()).strip(" -|>»:")
    return flat if 6 <= len(flat) <= 90 and _PROGRAMME.search(flat) and not NOISE.search(flat) else None


def programme_sentence(blocks: list[str]) -> str | None:
    """The fullest statement about the programme on its own page."""
    hits = [b for b in blocks if _PROGRAMME.search(b) and not NOISE.search(b)]
    return max(hits, key=lambda b: (len(b) >= 60, bool(TOPIC["incubator"].search(b)), -blocks.index(b))) if hits else None


def best_sentence(blocks: list[str], category: str, kind: str, name: str, places: set[str]
                  ) -> tuple[str, bool] | None:
    """(the sentence that proves most, whether it offers space), copied from the page."""
    words, best = name_words(name), None
    for order, block in enumerate(blocks):
        if NOISE.search(block):
            continue
        low = block.lower()
        rent = category in CAN_OFFER_SPACE and offers_space(block, kind)
        topic = bool(TOPIC[category].search(block))
        own = any(w in low for w in words)
        if not (rent or (topic and (own or order < 2))):
            continue  # a sentence that names neither an offer nor the place proves nothing
        score = (3 * rent + 2 * topic + bool(PRICE.search(block)) + own
                 + any(p in low for p in places) - order / 1000)
        if best is None or score > best[0]:
            best = (score, block, rent)
    return (best[1], best[2]) if best else None
