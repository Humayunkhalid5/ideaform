"""Build a compact, RAG-ready subset of the Yelp Open Dataset (no 8 GB load).

Streams ``Yelp-JSON/Yelp JSON/yelp_dataset.tar`` member by member (nothing is
extracted to disk) and writes, per business domain (Restaurants, Beauty & Spas,
Fitness, Home Services, ...):

1. **Aggregate stats** over *every* business in the domain: closure rate, star
   distribution, closure rate by star band and price level, review volume per year,
   top cities, and which complaint/praise themes show up in 1-2 star vs 4-5 star
   reviews. This is the part that generalises.
2. **Exemplars** in three tiers, ``--per-tier`` businesses each (default 5):
   * successful: still open, stars >= 4.5
   * moderate:   still open, stars 3.0-3.5
   * struggling/closed: is_open = 0 and stars <= 2.5
   each with its most "useful" positive and negative reviews (truncated).

Outputs
    data/scraped_corpus/yelp_subset/<domain>.jsonl  raw compact records (one business per line)
    data/scraped_corpus/yelp_subset/domain_stats.json
    data/scraped_corpus/kb_seed/yelp.jsonl          RAG documents in the seed-corpus shape

Then load them like every other seed source:
    backend/.venv/Scripts/python scripts/seed_kb/ingest.py --only yelp

Usage
    backend/.venv/Scripts/python scripts/seed_kb/yelp_subset.py
    backend/.venv/Scripts/python scripts/seed_kb/yelp_subset.py --per-tier 3 --max-reviews 500000   # quick trial

Licence: the Yelp Open Dataset is for academic / non-commercial use under Yelp's
Dataset User Agreement (PDF next to the tar). Every document carries that note.
Uses only the standard library (orjson is used if installed, for speed).
"""

from __future__ import annotations

import argparse
import heapq
import io
import json
import re
import statistics
import sys
import tarfile
import time
from collections import Counter, defaultdict
from pathlib import Path

try:  # ~3x faster parsing of the 7M review lines when available
    import orjson

    loads = orjson.loads
except ImportError:  # pragma: no cover
    loads = json.loads

ROOT = Path(__file__).resolve().parents[2]
_YELP_DIR = ROOT / "Yelp-JSON" / "Yelp JSON"
# slim repack (business + review + tip only); fall back to the original download
DEFAULT_TAR = next((p for p in (_YELP_DIR / "yelp_rag_slim.tar.gz", _YELP_DIR / "yelp_dataset.tar") if p.exists()),
                   _YELP_DIR / "yelp_rag_slim.tar.gz")
SUBSET_DIR = ROOT / "data" / "scraped_corpus" / "yelp_subset"  # git-ignored: Yelp terms forbid redistributing raw data
CORPUS_FILE = ROOT / "data" / "scraped_corpus" / "kb_seed" / "yelp.jsonl"

LICENCE = (
    "Yelp Open Dataset, academic/non-commercial use under the Yelp Dataset User Agreement; "
    "cite Yelp, do not redistribute raw data"
)
ATTRIBUTION = "Yelp Open Dataset (Yelp Inc.)"

# domain -> Yelp category labels that put a business in it (first match wins, order matters)
DOMAINS: dict[str, list[str]] = {
    "Coffee & Cafes": ["Coffee & Tea", "Cafes", "Coffee Roasteries"],
    "Bakeries & Desserts": ["Bakeries", "Desserts", "Ice Cream & Frozen Yogurt", "Donuts", "Cupcakes"],
    "Bars & Nightlife": ["Bars", "Nightlife", "Pubs", "Breweries", "Wine Bars", "Cocktail Bars"],
    "Fast Food & Takeaway": ["Fast Food", "Pizza", "Burgers", "Sandwiches", "Food Trucks", "Chicken Wings"],
    "Restaurants (sit-down)": ["Restaurants"],
    "Grocery & Specialty Food": ["Grocery", "Specialty Food", "Convenience Stores", "Farmers Market", "Food"],
    "Hair & Beauty": ["Hair Salons", "Barbers", "Nail Salons", "Beauty & Spas", "Skin Care", "Waxing"],
    "Fitness & Wellness": ["Gyms", "Fitness & Instruction", "Yoga", "Pilates", "Trainers", "Martial Arts"],
    "Pets": ["Pets", "Veterinarians", "Pet Groomers", "Pet Services", "Pet Stores"],
    "Health & Medical": ["Dentists", "Doctors", "Health & Medical", "Chiropractors", "Physical Therapy"],
    "Home Services": ["Home Services", "Contractors", "Plumbing", "Electricians", "Movers", "Home Cleaning", "Landscaping"],
    "Automotive": ["Automotive", "Auto Repair", "Car Dealers", "Car Wash", "Tires", "Oil Change Stations"],
    "Hotels & Travel": ["Hotels", "Hotels & Travel", "Bed & Breakfast", "Tours", "Travel Services"],
    "Events & Entertainment": ["Event Planning & Services", "Arts & Entertainment", "Venues & Event Spaces", "Caterers", "Photographers"],
    "Active Life & Recreation": ["Active Life", "Parks", "Golf", "Bowling", "Amusement Parks"],
    "Fashion & Retail": ["Fashion", "Women's Clothing", "Men's Clothing", "Shoe Stores", "Jewelry", "Shopping"],
    "Education & Childcare": ["Education", "Child Care & Day Care", "Tutoring Centers", "Preschools", "Specialty Schools"],
    "Professional & Financial Services": ["Professional Services", "Financial Services", "Real Estate", "Lawyers", "Accountants", "Insurance"],
    "Local Services": ["Local Services", "Dry Cleaning & Laundry", "Shipping Centers", "Self Storage", "Printing Services"],
}

# lexicon themes: what customers praise / complain about (word-boundary regexes)
THEMES: dict[str, str] = {
    "wait time / slow": r"\b(wait(ed|ing)?|slow|took forever|long line)\b",
    "rude staff": r"\b(rude|attitude|unprofessional|disrespectful)\b",
    "friendly staff": r"\b(friendly|welcoming|helpful|attentive)\b",
    "price / value": r"\b(price[sd]?|expensive|overpriced|cheap|value|worth)\b",
    "cleanliness": r"\b(dirty|clean|filthy|gross|sticky)\b",
    "quality": r"\b(quality|fresh|delicious|bland|stale|cold food)\b",
    "booking / appointments": r"\b(appointment|booking|book(ed)? online|reservation|schedul\w+)\b",
    "phone / responsiveness": r"\b(call(ed)? back|never called|no response|answer the phone|voicemail)\b",
    "billing / refunds": r"\b(refund|charged|overcharg\w*|bill(ing)?|hidden fee)\b",
    "online ordering / delivery": r"\b(delivery|doordash|uber ?eats|grubhub|online order\w*|app)\b",
    "parking / location": r"\b(parking|location|hard to find)\b",
    "management / owner": r"\b(manager|management|owner)\b",
    "hygiene / safety": r"\b(sick|food poisoning|unsafe|hair in)\b",
    "consistency": r"\b(inconsistent|used to be|gone downhill|went downhill|not the same)\b",
}
THEME_RX = {name: re.compile(rx, re.I) for name, rx in THEMES.items()}

TIERS = ("successful", "moderate", "struggling_closed")
REVIEW_CHARS = 900


# ----------------------------------------------------------------------------- helpers

def find_member(tar: tarfile.TarFile, suffix: str) -> tarfile.TarInfo:
    for m in tar.getmembers():
        if m.isfile() and m.name.lower().endswith(suffix) and "/._" not in m.name and not Path(m.name).name.startswith("._"):
            return m
    raise SystemExit(f"no member ending with {suffix!r} in the tar")


def lines(tar: tarfile.TarFile, member: tarfile.TarInfo, limit: int | None = None):
    handle = tar.extractfile(member)
    assert handle is not None
    stream = io.BufferedReader(handle, buffer_size=1 << 20)
    for i, raw in enumerate(stream):
        if limit is not None and i >= limit:
            break
        if raw.strip():
            yield raw


def domain_of(categories: str | None) -> str | None:
    if not categories:
        return None
    cats = {c.strip() for c in categories.split(",")}
    for domain, labels in DOMAINS.items():
        if cats.intersection(labels):
            return domain
    return None


def price_of(attrs: dict | None) -> str | None:
    if not attrs:
        return None
    raw = str(attrs.get("RestaurantsPriceRange2") or "").strip("'\" u")
    return {"1": "$", "2": "$$", "3": "$$$", "4": "$$$$"}.get(raw)


def tier_of(b: dict) -> str | None:
    stars, open_ = b["stars"], b["is_open"]
    if open_ == 1 and stars >= 4.5:
        return "successful"
    if open_ == 1 and 3.0 <= stars <= 3.5:
        return "moderate"
    if open_ == 0 and stars <= 2.5:
        return "struggling_closed"
    return None


def pct(n: int, d: int) -> float:
    return round(100.0 * n / d, 1) if d else 0.0


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


# ----------------------------------------------------------------------------- pass 1: businesses

def scan_businesses(tar, member, per_tier: int, min_reviews: int):
    stats: dict[str, dict] = defaultdict(lambda: {
        "n": 0, "closed": 0, "stars": [], "reviews_open": [], "reviews_closed": [],
        "band": defaultdict(lambda: [0, 0]), "price": defaultdict(lambda: [0, 0]),
        "cities": Counter(), "subcats": Counter(),
    })
    pools: dict[tuple[str, str], list] = defaultdict(list)  # (domain, tier) -> heap of (review_count, id, b)
    business_domain: dict[str, str] = {}

    for raw in lines(tar, member):
        b = loads(raw)
        d = domain_of(b.get("categories"))
        if d is None:
            continue
        business_domain[b["business_id"]] = d
        s = stats[d]
        closed = b.get("is_open", 1) == 0
        s["n"] += 1
        s["closed"] += closed
        s["stars"].append(b["stars"])
        (s["reviews_closed"] if closed else s["reviews_open"]).append(b.get("review_count", 0))
        band = "1-2.5" if b["stars"] <= 2.5 else "3-3.5" if b["stars"] <= 3.5 else "4" if b["stars"] < 4.5 else "4.5-5"
        s["band"][band][0] += 1
        s["band"][band][1] += closed
        p = price_of(b.get("attributes"))
        if p:
            s["price"][p][0] += 1
            s["price"][p][1] += closed
        s["cities"][f"{b.get('city')}, {b.get('state')}"] += 1
        s["subcats"].update(c.strip() for c in (b.get("categories") or "").split(","))

        t = tier_of(b)
        if t and b.get("review_count", 0) >= min_reviews:
            heap = pools[(d, t)]
            slim = {k: b.get(k) for k in ("business_id", "name", "city", "state", "stars", "review_count", "is_open", "categories")}
            slim["price"] = p
            slim["attributes"] = {k: v for k, v in (b.get("attributes") or {}).items()
                                  if k in ("RestaurantsDelivery", "RestaurantsTakeOut", "ByAppointmentOnly",
                                           "BusinessAcceptsCreditCards", "WiFi", "OutdoorSeating", "RestaurantsReservations")}
            slim["hours_days"] = len(b.get("hours") or {})
            item = (b.get("review_count", 0), b["business_id"], slim)
            # keep the most-reviewed (best-evidenced) businesses of each tier
            if len(heap) < per_tier:
                heapq.heappush(heap, item)
            else:
                heapq.heappushpop(heap, item)

    exemplars = {}
    for (d, t), heap in pools.items():
        for _, bid, slim in heap:
            slim["domain"], slim["tier"] = d, t
            exemplars[bid] = slim
    return stats, exemplars, business_domain


# ----------------------------------------------------------------------------- pass 2: reviews

def scan_reviews(tar, member, business_domain, exemplars, per_side: int, limit: int | None):
    years: dict[str, Counter] = defaultdict(Counter)
    themes = defaultdict(lambda: {"neg": Counter(), "pos": Counter(), "neg_n": 0, "pos_n": 0})
    picked: dict[str, dict[str, list]] = {bid: {"pos": [], "neg": []} for bid in exemplars}
    seen = 0
    t0 = time.perf_counter()
    for raw in lines(tar, member, limit):
        seen += 1
        if seen % 1_000_000 == 0:
            print(f"  reviews scanned: {seen:,} ({time.perf_counter() - t0:.0f}s)", flush=True)
        r = loads(raw)
        bid = r["business_id"]
        d = business_domain.get(bid)
        if d is None:
            continue
        years[d][r["date"][:4]] += 1
        stars = r["stars"]
        if stars <= 2 or stars >= 4:
            side = "neg" if stars <= 2 else "pos"
            th = themes[d]
            th[f"{side}_n"] += 1
            text = r["text"]
            for name, rx in THEME_RX.items():
                if rx.search(text):
                    th[side][name] += 1
            if bid in picked:
                heap = picked[bid][side]
                item = (r.get("useful", 0), r["review_id"], {
                    "stars": stars, "date": r["date"][:10], "useful": r.get("useful", 0),
                    "text": text[:REVIEW_CHARS].replace("\n", " ") + ("..." if len(text) > REVIEW_CHARS else ""),
                })
                if len(heap) < per_side:
                    heapq.heappush(heap, item)
                else:
                    heapq.heappushpop(heap, item)
    for bid, sides in picked.items():
        exemplars[bid]["reviews"] = {s: [x[2] for x in sorted(h, reverse=True)] for s, h in sides.items()}
    print(f"  reviews scanned: {seen:,} in {time.perf_counter() - t0:.0f}s")
    return years, themes, seen


# ----------------------------------------------------------------------------- outputs

def summarise(stats, years, themes):
    out = {}
    for d, s in stats.items():
        th = themes.get(d, {"neg": Counter(), "pos": Counter(), "neg_n": 0, "pos_n": 0})
        theme_rows = []
        for name in THEMES:
            neg = pct(th["neg"][name], th["neg_n"])
            pos = pct(th["pos"][name], th["pos_n"])
            theme_rows.append({"theme": name, "neg_pct": neg, "pos_pct": pos, "lift": round(neg - pos, 1)})
        theme_rows.sort(key=lambda r: r["lift"], reverse=True)
        out[d] = {
            "businesses": s["n"],
            "closed_pct": pct(s["closed"], s["n"]),
            "stars_mean": round(statistics.fmean(s["stars"]), 2),
            "stars_median": statistics.median(s["stars"]),
            "median_reviews_open": statistics.median(s["reviews_open"]) if s["reviews_open"] else 0,
            "median_reviews_closed": statistics.median(s["reviews_closed"]) if s["reviews_closed"] else 0,
            "closed_pct_by_stars": {k: pct(v[1], v[0]) for k, v in sorted(s["band"].items())},
            "closed_pct_by_price": {k: {"n": v[0], "closed_pct": pct(v[1], v[0])} for k, v in sorted(s["price"].items())},
            "cities": len(s["cities"]),
            "top_cities": s["cities"].most_common(8),
            "top_subcategories": [c for c, _ in s["subcats"].most_common(15) if c not in DOMAINS.get(d, [])][:10],
            "reviews_per_year": dict(sorted(years.get(d, {}).items())),
            "review_themes": theme_rows,
            "reviews_analysed": {"negative": th["neg_n"], "positive": th["pos_n"]},
        }
    return out


def _band_reading(bands: dict) -> str:
    low, high = bands.get("1-2.5"), bands.get("4.5-5")
    if low is None or high is None:
        return ""
    if low - high >= 5:
        return f"Businesses rated 2.5 stars or less close at {low}% versus {high}% for 4.5+ stars, so reputation is linked to survival in this domain."
    if high - low >= 5:
        return f"Unusually, 4.5+ star businesses close more often ({high}%) than 2.5-star ones ({low}%); rating alone does not explain survival here."
    return f"Closure rates are similar across rating bands ({low}% at 2.5 stars or less, {high}% at 4.5+), so rating alone is a weak survival signal here."


def stats_doc(d: str, s: dict) -> dict:
    yr = s["reviews_per_year"]
    trend = ""
    if yr:
        ys = sorted(yr)
        recent = [y for y in ys if y >= "2017"]
        trend = "Review volume per year: " + ", ".join(f"{y}: {yr[y]:,}" for y in recent) + "."
    neg_themes = [r for r in s["review_themes"] if r["lift"] > 0][:5]
    pos_themes = sorted(s["review_themes"], key=lambda r: r["lift"])[:4]
    band = "; ".join(f"{k} stars: {v}% closed" for k, v in s["closed_pct_by_stars"].items())
    price = "; ".join(f"{k}: {v['closed_pct']}% closed (n={v['n']:,})" for k, v in s["closed_pct_by_price"].items())
    text = f"""# Yelp market evidence: {d}

## Market size and survival
The Yelp Open Dataset lists {s['businesses']:,} {d} businesses in {s['cities']:,} cities. {s['closed_pct']}% of them are marked permanently closed. Average rating is {s['stars_mean']} stars (median {s['stars_median']}). Open businesses have a median of {s['median_reviews_open']:g} reviews versus {s['median_reviews_closed']:g} for closed ones.

## What predicts closure
Closure rate by rating band: {band}.
{('Closure rate by price level: ' + price + '.') if price else ''}
{_band_reading(s['closed_pct_by_stars'])}

## What customers complain about
Share of 1-2 star reviews mentioning each theme, compared with 4-5 star reviews: {'; '.join(f"{r['theme']}: {r['neg_pct']}% of negative vs {r['pos_pct']}% of positive" for r in neg_themes)}.
These are the recurring pain points in {d}; a new business or a tool aimed at this sector should show how it removes them.

## What customers praise
{'; '.join(f"{r['theme']}: {r['pos_pct']}% of positive vs {r['neg_pct']}% of negative" for r in pos_themes)}.

## Demand trend
{trend} (The 2020-2021 figures include the COVID-19 period; the dataset snapshot ends in January 2022.)

## Common sub-segments and cities
Sub-segments: {', '.join(s['top_subcategories'])}. Largest cities in the sample: {', '.join(c for c, _ in s['top_cities'][:6])}.

Caveat: Yelp covers consumer-facing local businesses in about 11 US/Canadian metro areas; "closed" includes relocations and is a snapshot, not a verified failure.
"""
    return _doc(f"Yelp market evidence: {d}", text, d, f"yelp-dataset://domain/{slug(d)}")


TIER_LABEL = {
    "successful": "successful, open with 4.5+ stars",
    "moderate": "moderate, open with 3-3.5 stars",
    "struggling_closed": "struggling, closed with 2.5 stars or less",
}


def exemplar_doc(b: dict) -> dict:
    r = b.get("reviews", {"pos": [], "neg": []})
    attrs = ", ".join(f"{k}={v}" for k, v in b["attributes"].items()) or "none recorded"
    def fmt(rs):
        return "\n".join(f"- ({x['stars']}★, {x['date']}, {x['useful']} useful) {x['text']}" for x in rs) or "- none"
    text = f"""# Case study ({TIER_LABEL[b['tier']]}): {b['name']}, {b['city']} {b['state']}

## Profile
Domain: {b['domain']}. Yelp categories: {b['categories']}. Rating {b['stars']} stars from {b['review_count']:,} reviews; currently {'open' if b['is_open'] else 'closed'}. Price level: {b['price'] or 'n/a'}. Open {b['hours_days']} days a week. Attributes: {attrs}.

## What customers valued
{fmt(r['pos'])}

## What customers complained about
{fmt(r['neg'])}
"""
    return _doc(f"Yelp case study ({b['tier'].replace('_', '/')}): {b['name']} ({b['domain']})", text,
                b["domain"], f"yelp-dataset://business/{b['business_id']}")


def _doc(title: str, text: str, domain: str, url: str) -> dict:
    return {
        "title": title[:300], "text": text, "url": url, "kb": "A", "source_type": "dataset",
        "publisher": "Yelp Open Dataset", "published_at": "2022-01-19",
        "licence_note": LICENCE, "attribution": ATTRIBUTION, "category": "business",
        "adapter": "yelp",
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tar", type=Path, default=DEFAULT_TAR)
    ap.add_argument("--per-tier", type=int, default=5, help="exemplar businesses per tier per domain")
    ap.add_argument("--reviews-per-side", type=int, default=3, help="positive and negative reviews kept per exemplar")
    ap.add_argument("--min-reviews", type=int, default=50, help="exemplars need at least this many reviews")
    ap.add_argument("--max-reviews", type=int, default=None, help="stop after N review lines (trial runs)")
    ap.add_argument("--subset-dir", type=Path, default=SUBSET_DIR)
    ap.add_argument("--corpus-file", type=Path, default=CORPUS_FILE)
    args = ap.parse_args()

    if not args.tar.exists():
        raise SystemExit(f"tar not found: {args.tar}")
    started = time.perf_counter()
    # Stream mode ("r|*"): the file is gzip-compressed despite the .tar name, so random
    # access would re-decompress it per member. business.json precedes review.json in
    # the archive, so one sequential pass handles both; nothing is extracted to disk.
    stats = exemplars = bdom = None
    years = themes = None
    with tarfile.open(args.tar, "r|*") as tar:
        for member in tar:
            name = Path(member.name).name.lower()
            if not member.isfile() or name.startswith("._"):
                continue
            if name.endswith("business.json"):
                print("businesses...", flush=True)
                stats, exemplars, bdom = scan_businesses(tar, member, args.per_tier, args.min_reviews)
                print(f"  {len(bdom):,} businesses in {len(stats)} domains, {len(exemplars)} exemplars")
            elif name.endswith("review.json"):
                if bdom is None:
                    raise SystemExit("review.json comes before business.json in the tar; cannot stream")
                print("reviews (one streamed pass)...", flush=True)
                years, themes, _ = scan_reviews(tar, member, bdom, exemplars,
                                                args.reviews_per_side, args.max_reviews)
                break  # tip/user members are not needed
    if years is None:
        raise SystemExit("business.json / review.json not found in the tar")

    summary = summarise(stats, years, themes)
    args.subset_dir.mkdir(parents=True, exist_ok=True)
    (args.subset_dir / "domain_stats.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    by_domain = defaultdict(list)
    for b in exemplars.values():
        by_domain[b["domain"]].append(b)
    order = {t: i for i, t in enumerate(TIERS)}
    for d, items in by_domain.items():
        items.sort(key=lambda b: (order[b["tier"]], -b["review_count"]))
        with (args.subset_dir / f"{slug(d)}.jsonl").open("w", encoding="utf-8") as f:
            for b in items:
                f.write(json.dumps(b, ensure_ascii=False) + "\n")

    docs = [stats_doc(d, summary[d]) for d in DOMAINS if d in summary]
    for d in DOMAINS:
        docs += [exemplar_doc(b) for b in by_domain.get(d, [])]
    args.corpus_file.parent.mkdir(parents=True, exist_ok=True)
    with args.corpus_file.open("w", encoding="utf-8") as f:
        for doc in docs:
            f.write(json.dumps(doc, ensure_ascii=False) + "\n")

    tiers = Counter(b["tier"] for b in exemplars.values())
    print(f"\n{len(summary)} domains, exemplars by tier: {dict(tiers)}")
    print(f"wrote {args.subset_dir} ({len(by_domain)} domain files + domain_stats.json)")
    print(f"wrote {args.corpus_file} ({len(docs)} RAG documents)")
    print(f"done in {time.perf_counter() - started:.0f}s. Next: scripts/seed_kb/ingest.py --only yelp")


if __name__ == "__main__":
    sys.exit(main())
