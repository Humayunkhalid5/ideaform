"""Build compact, RAG-ready evidence for general tech and B2B SaaS ideas.

The Yelp seed (yelp_subset.py) covers local consumer businesses only. This script
does the same job for tech / B2B SaaS / startup ideas, mirroring its shape:

1. **Per-sector stats docs**: outcome rates (active / acquired / public / shut down),
   survival by founding cohort, team size by outcome, which tags over-index among
   shut-down companies, funding patterns, pricing benchmarks.
2. **Case studies in three tiers** per sector (``--per-tier`` each, default 4):
   * successful:  public, acquired, YC "top company", or active with 100+ staff
   * moderate:    still active after 4+ years, 5-60 staff
   * failed:      marked Inactive (shut down) in the YC directory

Sources (see SOURCES below for licence notes; each document carries its own):
    * Y Combinator company directory via the open yc-oss/api mirror (downloaded live)
    * 10 sample datasets/startup/startup data.csv            (Crunchbase-derived, acquired vs closed)
    * 10 sample datasets/startup funding_sass/sf.csv         (Indian startup funding 2015-2017)
    * 10 sample datasets/sass dataset/top_100_saas_companies_2025.csv
    * 10 sample datasets/student discount and price_sass/student-software-pricing.csv
    * 10 sample datasets/business-ideas-dataset-main         (MIT, scored SaaS/app ideas)
    * 10 sample datasets/vague/github_ai_intelligence_2026.csv (AI open-source ecosystem)

Outputs (small: about 1 MB in total; the raw YC download is not kept unless --cache-yc)
    data/scraped_corpus/kb_seed/tech_saas.jsonl            RAG documents in the seed-corpus shape
    data/scraped_corpus/tech_saas_subset/sector_stats.json  the numbers behind the stats docs

Then load them like every other seed source:
    backend/.venv/Scripts/python scripts/seed_kb/ingest.py --only tech_saas

Usage
    backend/.venv/Scripts/python scripts/seed_kb/tech_saas_subset.py
    backend/.venv/Scripts/python scripts/seed_kb/tech_saas_subset.py --yc-json path/to/all.json   # offline
Standard library only.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
import sys
import time
import urllib.request
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "10 sample datasets"
SUBSET_DIR = ROOT / "data" / "scraped_corpus" / "tech_saas_subset"
CORPUS_FILE = ROOT / "data" / "scraped_corpus" / "kb_seed" / "tech_saas.jsonl"
YC_URL = "https://raw.githubusercontent.com/yc-oss/api/main/companies/all.json"
TODAY = date.today().isoformat()

SOURCES = {
    "yc": dict(
        publisher="Y Combinator company directory (via yc-oss/api)",
        licence="Public company facts from ycombinator.com/companies, mirrored by the open-source yc-oss/api "
                "project; facts only, cite and link Y Combinator",
        attribution="Y Combinator company directory; yc-oss/api (github.com/yc-oss/api)",
    ),
    "crunchbase": dict(
        publisher="Startup Success Prediction dataset (Kaggle, Crunchbase-derived)",
        licence="Kaggle dataset derived from a Crunchbase snapshot (about 2013); academic use, cite the source",
        attribution="Kaggle 'Startup Success Prediction' (Crunchbase data)",
    ),
    "inda": dict(
        publisher="Indian Startup Funding dataset (Kaggle)",
        licence="Kaggle 'Indian Startup Funding' (trak.in deals 2015-2017); academic use, cite the source",
        attribution="Kaggle 'Indian Startup Funding' (sudalairajkumar), data from trak.in",
    ),
    "top100": dict(
        publisher="Top 100 SaaS Companies 2025 (Kaggle-style compilation)",
        licence="Public compilation of company-reported and press figures; provenance not verified, use as indicative",
        attribution="top_100_saas_companies_2025.csv (sample dataset)",
    ),
    "pricing": dict(
        publisher="Student Software Pricing dataset",
        licence="Compilation of public list prices from vendor websites; indicative, prices change",
        attribution="student-software-pricing.csv (sample dataset)",
    ),
    "ideas": dict(
        publisher="Business Ideas Database",
        licence="MIT licence (github.com/theomarsoliman/business-ideas-dataset); AI-scored ideas, not outcomes",
        attribution="Business Ideas Database (2026), businessideasdb.com",
    ),
    "ghai": dict(
        publisher="GitHub AI repository intelligence 2026 (sample dataset)",
        licence="Public GitHub repository metadata compiled into a dataset; indicative",
        attribution="github_ai_intelligence_2026.csv (public GitHub metadata)",
    ),
}

TIERS = ("successful", "moderate", "failed")
TIER_LABEL = {
    "successful": "successful: public, acquired, YC top company, or 100+ staff",
    "moderate": "moderate: still operating after 4+ years with a small team",
    "failed": "failed: shut down (Inactive in the YC directory)",
}
MIN_SECTOR = 40  # YC sectors smaller than this are folded into "<industry> (other)"


# ----------------------------------------------------------------------------- helpers

def pct(n: float, d: float) -> float:
    return round(100.0 * n / d, 1) if d else 0.0


def med(values) -> float | None:
    values = [v for v in values if v is not None]
    return statistics.median(values) if values else None


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def money(v: float | None) -> str:
    if v is None:
        return "n/a"
    for unit, div in (("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if abs(v) >= div:
            return f"${v / div:.1f}{unit}"
    return f"${v:,.0f}"


def parse_money(raw: str | None) -> float | None:
    """'$1.2B', '$65.4M', '1,300,000', '$3T' -> float dollars."""
    if not raw:
        return None
    m = re.search(r"([\d.,]+)\s*([KMBT]?)", raw.replace("$", ""), re.I)
    if not m:
        return None
    try:
        num = float(m.group(1).replace(",", ""))
    except ValueError:
        return None
    return num * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12}[m.group(2).upper()]


def doc(src: str, title: str, text: str, url: str, published_at: str | None = TODAY,
        category: str = "business") -> dict:
    s = SOURCES[src]
    return {
        "title": title[:300], "text": text.strip() + "\n", "url": url, "kb": "A", "source_type": "dataset",
        "publisher": s["publisher"], "published_at": published_at, "licence_note": s["licence"],
        "attribution": s["attribution"], "category": category, "adapter": "tech_saas",
    }


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", errors="replace", newline="") as f:
        return list(csv.DictReader(f))


# ----------------------------------------------------------------------------- 1. YC directory

def load_yc(path: Path | None, cache: Path | None) -> list[dict]:
    if path:
        return json.loads(path.read_text(encoding="utf-8"))
    print(f"downloading {YC_URL} ...", flush=True)
    req = urllib.request.Request(YC_URL, headers={"User-Agent": "ideaform-kb-seed/1.0"})
    with urllib.request.urlopen(req, timeout=120) as r:
        raw = r.read()
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(raw)
    return json.loads(raw)


def batch_year(batch: str | None) -> int | None:
    m = re.search(r"(\d{4})", batch or "")
    return int(m.group(1)) if m else None


def cohort(year: int | None) -> str | None:
    if year is None:
        return None
    for lo, hi in ((2005, 2012), (2013, 2016), (2017, 2020), (2021, 2023)):
        if lo <= year <= hi:
            return f"{lo}-{hi}"
    return "2024+"


def yc_sector(c: dict) -> str:
    sub = c.get("subindustry") or c.get("industry") or "Unspecified"
    if "->" in sub:
        ind, s = (p.strip() for p in sub.split("->", 1))
        return f"{ind}: {s}"
    return f"{sub} (general)"


def yc_tier(c: dict, this_year: int) -> str | None:
    st, team = c.get("status"), c.get("team_size") or 0
    if st in ("Public", "Acquired") or (st == "Active" and (c.get("top_company") or team >= 100)):
        return "successful"
    if st == "Inactive":
        return "failed"
    y = batch_year(c.get("batch"))
    if st == "Active" and y and this_year - y >= 4 and 5 <= team <= 60:
        return "moderate"
    return None


def yc_tier_rank(c: dict, tier: str):
    desc = len(c.get("long_description") or "")
    if tier == "successful":
        return (c["status"] != "Public", not c.get("top_company"), -(c.get("team_size") or 0), c["name"])
    if tier == "moderate":
        return (batch_year(c.get("batch")) or 9999, -desc, c["name"])
    return (-min(desc, 600), -(c.get("team_size") or 0), c["name"])  # failed: richest descriptions first


def yc_stats(cs: list[dict]) -> dict:
    n = len(cs)
    status = Counter(c["status"] for c in cs)
    by_cohort = defaultdict(Counter)
    for c in cs:
        k = cohort(batch_year(c.get("batch")))
        if k:
            by_cohort[k][c["status"]] += 1
            by_cohort[k]["n"] += 1
    team = {st: med(c.get("team_size") for c in cs if c["status"] == st) for st in status}
    tags_all = Counter(t for c in cs for t in set(c.get("tags") or []))
    tags_dead = Counter(t for c in cs if c["status"] == "Inactive" for t in set(c.get("tags") or []))
    dead_rate = pct(status["Inactive"], n)
    risky, resilient = [], []
    for t, k in tags_all.items():
        if k < 12:
            continue
        r = pct(tags_dead[t], k)
        (risky if r >= dead_rate + 5 else resilient if r <= dead_rate - 5 else []).append((t, r, k))
    risky.sort(key=lambda x: -x[1])
    resilient.sort(key=lambda x: x[1])
    regions = Counter(r for c in cs for r in set(c.get("regions") or []))
    return {
        "n": n,
        "status_pct": {k: pct(v, n) for k, v in status.most_common()},
        "status_n": dict(status),
        "cohorts": {k: {"n": v["n"], "inactive_pct": pct(v["Inactive"], v["n"]),
                        "exit_pct": pct(v["Acquired"] + v["Public"], v["n"])}
                    for k, v in sorted(by_cohort.items())},
        "median_team": {k: v for k, v in team.items() if v is not None},
        "growth_stage_pct": pct(sum(c.get("stage") == "Growth" for c in cs), n),
        "top_tags": [t for t, _ in tags_all.most_common(12)],
        "riskier_tags": risky[:6],
        "safer_tags": resilient[:6],
        "top_regions": [r for r, _ in regions.most_common(6)],
    }


def yc_stats_text(name: str, s: dict, overall: dict) -> str:
    sp = s["status_pct"]
    cohorts = "; ".join(f"{k}: {v['inactive_pct']}% shut down, {v['exit_pct']}% exited (n={v['n']})"
                        for k, v in s["cohorts"].items())
    team = ", ".join(f"{k} {v:g}" for k, v in s["median_team"].items())
    risky = "; ".join(f"{t} ({r}% shut down, n={k})" for t, r, k in s["riskier_tags"]) or "none stand out"
    safer = "; ".join(f"{t} ({r}% shut down, n={k})" for t, r, k in s["safer_tags"]) or "none stand out"
    old = s["cohorts"].get("2013-2016") or s["cohorts"].get("2005-2012")
    reading = ""
    if old and old["n"] >= 15:
        reading = (f"Of the companies that went through YC in an older cohort ({old['n']} in "
                   f"{'2013-2016' if '2013-2016' in s['cohorts'] else '2005-2012'}), {old['inactive_pct']}% have "
                   f"since shut down and {old['exit_pct']}% were acquired or went public, so the long-run picture "
                   "for this sector is much harsher than the recent-cohort figures suggest.")
    return f"""# Startup outcomes in {name} (Y Combinator portfolio evidence)

## Outcome rates
{s['n']:,} YC-funded companies are in this sector. Current status: {', '.join(f'{k} {v}%' for k, v in sp.items())}.
Across all {overall['n']:,} YC companies the shut-down (Inactive) rate is {overall['status_pct'].get('Inactive', 0)}% and the acquired/public rate is {round(overall['status_pct'].get('Acquired', 0) + overall['status_pct'].get('Public', 0), 1)}%.
{s['growth_stage_pct']}% of the companies are tagged growth stage (the rest early stage).

## Survival by founding cohort (YC batch year)
{cohorts}.
{reading} Recent cohorts have had little time to fail, so their low shut-down rate is not evidence of a safer market.

## Team size
Median team size by status: {team}. Small teams among the still-active companies usually mean they have not found scalable demand yet.

## Which sub-niches fail more or less often
Tags with a clearly higher shut-down rate than this sector's average: {risky}.
Tags with a clearly lower shut-down rate: {safer}.
Most common tags: {', '.join(s['top_tags'])}. Main regions: {', '.join(s['top_regions'])}.

Caveat: YC companies are selected, funded and mentored, so these rates are better than for typical startups. "Inactive" means YC lists the company as no longer operating; it does not give the reason. "Acquired" includes small acqui-hires, so it is not always a good outcome.
"""


def yc_case_text(c: dict, tier: str, sector: str) -> str:
    desc = (c.get("long_description") or "").strip().replace("\n", " ")
    if len(desc) > 900:
        desc = desc[:900].rsplit(" ", 1)[0] + "..."
    outcome = {
        "Public": "the company is publicly listed",
        "Acquired": "the company was acquired (this can range from a large exit to an acqui-hire)",
        "Active": "the company is still operating",
        "Inactive": "the company has shut down or is no longer operating",
    }[c["status"]]
    return f"""# Case study ({TIER_LABEL[tier]}): {c['name']}

## Profile
Sector: {sector}. One-liner: {c.get('one_liner') or 'n/a'}. Y Combinator batch: {c.get('batch')}. Status: {c['status']}, meaning {outcome}. Team size: {c.get('team_size') or 'unknown'}. Stage: {c.get('stage') or 'n/a'}. Location: {c.get('all_locations') or 'n/a'}. Tags: {', '.join(c.get('tags') or []) or 'none'}.{' Listed by YC as a top company.' if c.get('top_company') else ''}

## What it does / did
{desc or c.get('one_liner') or 'No description published.'}

## Takeaway for similar ideas
{'This is a proven model in this sector; a new idea here needs a clear wedge against it rather than the same pitch.' if tier == 'successful' else 'The company survived but stayed small, a common outcome: the problem is real but the market or distribution limited growth.' if tier == 'moderate' else 'A funded team with this pitch did not make it. Anyone pursuing a similar idea should find out why (demand, distribution, competition or unit economics) before building.'}
"""


def build_yc(companies: list[dict], per_tier: int) -> tuple[list[dict], dict]:
    this_year = date.today().year
    companies = [c for c in companies if c.get("status") in ("Active", "Inactive", "Acquired", "Public")]
    by_sector = defaultdict(list)
    for c in companies:
        by_sector[yc_sector(c)].append(c)
    merged = defaultdict(list)
    for sec, cs in by_sector.items():
        if len(cs) >= MIN_SECTOR:
            merged[sec].extend(cs)
        else:
            merged[f"{sec.split(':')[0].replace(' (general)', '')} (other)"].extend(cs)
    overall = yc_stats(companies)
    stats, docs = {"_overall": overall}, []

    # overall comparison doc across industries
    ind = defaultdict(list)
    for c in companies:
        ind[c.get("industry") or "Unspecified"].append(c)
    rows = sorted(((k, yc_stats(v)) for k, v in ind.items() if len(v) >= 30),
                  key=lambda kv: -kv[1]["status_pct"].get("Inactive", 0))
    table = "\n".join(f"- {k}: {s['n']} companies, {s['status_pct'].get('Inactive', 0)}% shut down, "
                      f"{round(s['status_pct'].get('Acquired', 0) + s['status_pct'].get('Public', 0), 1)}% acquired or public"
                      for k, s in rows)
    sec_rows = sorted(((k, yc_stats(v)) for k, v in merged.items() if len(v) >= MIN_SECTOR),
                      key=lambda kv: -kv[1]["status_pct"].get("Inactive", 0))
    worst = "; ".join(f"{k} {s['status_pct'].get('Inactive', 0)}%" for k, s in sec_rows[:8])
    best = "; ".join(f"{k} {s['status_pct'].get('Inactive', 0)}%" for k, s in sec_rows[-8:])
    coh = "; ".join(f"{k}: {v['inactive_pct']}% shut down, {v['exit_pct']}% exited (n={v['n']})"
                    for k, v in overall["cohorts"].items())
    docs.append(doc("yc", "Tech startup outcomes by industry (Y Combinator portfolio, all sectors)", f"""
# Tech startup outcomes by industry: Y Combinator portfolio

{overall['n']:,} publicly launched YC companies. Status: {', '.join(f'{k} {v}%' for k, v in overall['status_pct'].items())}.

## By industry (highest shut-down rate first)
{table}

## Sectors with the highest shut-down rate
{worst}.

## Sectors with the lowest shut-down rate
{best}.

## Survival by cohort
{coh}. Shut-down rates climb steadily with company age: in the oldest cohorts close to half of the companies are gone.

Caveat: YC companies are pre-selected and funded, so real-world failure rates are higher. Recent cohorts look safer only because they are young.
""", "https://www.ycombinator.com/companies"))

    for sec in sorted(merged, key=lambda k: -len(merged[k])):
        cs = merged[sec]
        if len(cs) < 15:
            continue
        s = yc_stats(cs)
        stats[sec] = s
        docs.append(doc("yc", f"Startup market evidence: {sec} (YC outcomes)", yc_stats_text(sec, s, overall),
                        f"yc-oss://sector/{slug(sec)}"))
        for tier in TIERS:
            pool = [c for c in cs if yc_tier(c, this_year) == tier and (c.get("long_description") or c.get("one_liner"))]
            pool.sort(key=lambda c: yc_tier_rank(c, tier))
            for c in pool[:per_tier]:
                docs.append(doc("yc", f"Tech case study ({tier}): {c['name']} ({sec})", yc_case_text(c, tier, sec),
                                c.get("url") or f"https://www.ycombinator.com/companies/{c.get('slug')}"))
    return docs, stats


# ----------------------------------------------------------------------------- 2. Crunchbase-derived acquired vs closed

def build_crunchbase(path: Path) -> tuple[list[dict], dict]:
    rows = read_csv(path)
    def f(r, k):
        try:
            return float(r[k])
        except (ValueError, KeyError):
            return None
    def summary(rs):
        acq = [r for r in rs if r["status"] == "acquired"]
        clo = [r for r in rs if r["status"] == "closed"]
        out = {"n": len(rs), "acquired_pct": pct(len(acq), len(rs))}
        for k in ("funding_total_usd", "funding_rounds", "relationships", "milestones", "avg_participants",
                  "age_first_funding_year"):
            a, c = med(f(r, k) for r in acq), med(f(r, k) for r in clo)
            out[k] = {"acquired": round(a, 1) if a is not None else None, "closed": round(c, 1) if c is not None else None}
        for k in ("has_VC", "has_angel", "has_roundA", "has_roundB", "has_roundC", "is_top500"):
            out[k] = {"acquired": pct(sum(r[k] == "1" for r in acq), len(acq)),
                      "closed": pct(sum(r[k] == "1" for r in clo), len(clo))}
        return out

    def text(name, s):
        ff = s["funding_total_usd"]
        return f"""# Acquired vs closed: {name} startups (Crunchbase-derived evidence)

{s['n']} US startups in this group, all of which either were acquired or closed (operating companies are excluded). {s['acquired_pct']}% were acquired and {round(100 - s['acquired_pct'], 1)}% closed.

## What the acquired companies had that the closed ones did not (medians)
- Total funding: {money(ff['acquired'])} acquired vs {money(ff['closed'])} closed.
- Funding rounds: {s['funding_rounds']['acquired']} vs {s['funding_rounds']['closed']}.
- Key relationships (founders, advisors, investors on record): {s['relationships']['acquired']} vs {s['relationships']['closed']}.
- Milestones logged: {s['milestones']['acquired']} vs {s['milestones']['closed']}.
- Years from founding to first funding: {s['age_first_funding_year']['acquired']} vs {s['age_first_funding_year']['closed']}.
- Share with VC backing: {s['has_VC']['acquired']}% vs {s['has_VC']['closed']}%; angel backing: {s['has_angel']['acquired']}% vs {s['has_angel']['closed']}%.
- Share that raised a Series A: {s['has_roundA']['acquired']}% vs {s['has_roundA']['closed']}%; Series B: {s['has_roundB']['acquired']}% vs {s['has_roundB']['closed']}%.

## Reading
Companies that kept raising, built a larger network and hit visible milestones were far more likely to reach an exit. Closing usually followed a failure to raise a follow-on round.

Caveat: about 2000-2013 data from a Crunchbase snapshot, US only, binary outcome (acquired vs closed), and survivor-biased toward startups visible enough to be on Crunchbase.
"""
    docs, stats = [], {}
    s = summary(rows)
    stats["_overall"] = s
    docs.append(doc("crunchbase", "Startup success vs failure factors (Crunchbase-derived, all categories)",
                    text("all", s), "kaggle://startup-success-prediction", published_at="2013-12-31"))
    by = defaultdict(list)
    for r in rows:
        by[r["category_code"]].append(r)
    for cat, rs in sorted(by.items(), key=lambda kv: -len(kv[1])):
        if len(rs) < 19:
            continue
        s = summary(rs)
        stats[cat] = s
        name = cat.replace("_", " ")
        docs.append(doc("crunchbase", f"Startup success vs failure factors: {name} (Crunchbase-derived)", text(name, s),
                        f"kaggle://startup-success-prediction/{cat}", published_at="2013-12-31"))
    return docs, stats


# ----------------------------------------------------------------------------- 3. Indian startup funding

VERTICAL_ALIASES = {"ecommerce": "eCommerce", "e-commerce": "eCommerce", "consumer internet": "Consumer Internet",
                    "technology": "Technology", "healthcare": "Healthcare", "logistics": "Logistics",
                    "education": "Education", "online education platform": "Education",
                    "food & beverage": "Food & Beverage", "online food delivery": "Food & Beverage",
                    "finance": "Finance", "fintech": "Finance"}


def build_funding(path: Path) -> tuple[list[dict], dict]:
    rows = read_csv(path)
    for r in rows:
        r["v"] = VERTICAL_ALIASES.get((r.get("IndustryVertical") or "").strip().lower())
        r["amt"] = parse_money(r.get("AmountInUSD"))
        r["year"] = (r.get("Date") or "")[-4:]

    def text(name, rs):
        amts = [r["amt"] for r in rs if r["amt"]]
        types = Counter((r.get("InvestmentType") or "").strip().title().replace("Seedfunding", "Seed Funding")
                        for r in rs if r.get("InvestmentType"))
        cities = Counter((r.get("CityLocation") or "").split("/")[0].strip() for r in rs if r.get("CityLocation"))
        years = Counter(r["year"] for r in rs)
        subs = [r["SubVertical"].strip() for r in rs if (r.get("SubVertical") or "").strip()][:400]
        seed = [r["amt"] for r in rs if r["amt"] and "seed" in (r.get("InvestmentType") or "").lower()]
        pe = [r["amt"] for r in rs if r["amt"] and "private" in (r.get("InvestmentType") or "").lower()]
        examples = ", ".join(list(dict.fromkeys(subs))[:15])
        return f"""# Startup funding benchmarks: {name} (India, 2015-2017)

{len(rs):,} funding deals. Deals with a disclosed amount: {len(amts):,}. Median disclosed deal {money(med(amts))}; middle 50% from {money(statistics.quantiles(amts, n=4)[0]) if len(amts) >= 4 else 'n/a'} to {money(statistics.quantiles(amts, n=4)[2]) if len(amts) >= 4 else 'n/a'}.
Median seed/angel-stage deal: {money(med(seed))} (n={len(seed)}). Median private-equity/VC deal: {money(med(pe))} (n={len(pe)}).
Deal mix: {', '.join(f'{k} {pct(v, len(rs))}%' for k, v in types.most_common(4))}.
Deals per year: {', '.join(f'{k}: {v}' for k, v in sorted(years.items()))} (2017 covers only part of the year). The fall from 2015 to 2016-17 reflects the Indian funding slowdown after the 2015 boom.
Top cities: {', '.join(c for c, _ in cities.most_common(5))}.
Examples of funded sub-verticals: {examples}.

Caveat: Indian deals scraped from trak.in, 2015 to mid-2017; many amounts undisclosed; vertical labels are inconsistent.
"""
    docs, stats = [], {}
    docs.append(doc("inda", "Startup funding benchmarks: all sectors (India, 2015-2017)", text("all sectors", rows),
                    "kaggle://indian-startup-funding", published_at="2017-08-01"))
    by = defaultdict(list)
    for r in rows:
        if r["v"]:
            by[r["v"]].append(r)
    for v, rs in sorted(by.items(), key=lambda kv: -len(kv[1])):
        if len(rs) < 15:
            continue
        stats[v] = {"n": len(rs), "median": med(r["amt"] for r in rs if r["amt"])}
        docs.append(doc("inda", f"Startup funding benchmarks: {v} (India, 2015-2017)", text(v, rs),
                        f"kaggle://indian-startup-funding/{slug(v)}", published_at="2017-08-01"))
    return docs, stats


# ----------------------------------------------------------------------------- 4. Top 100 SaaS companies

SAAS_GROUPS = {
    "Security & Identity": r"secur|identity|auth|zero trust|endpoint",
    "Data, Analytics & Infrastructure": r"data|analytic|database|warehous|cloud|devops|monitor|observab|infra|storage|developer|api",
    "Sales, Marketing & CRM": r"crm|sales|marketing|customer|engagement|support|service desk|e-?commerce",
    "Collaboration & Productivity": r"collab|productiv|work management|communicat|video|design|creative|document|agreement|team",
    "Finance, HR & Payments": r"financ|payment|hr|payroll|account|spend|expense|billing",
}


def saas_group(industry: str) -> str:
    for g, rx in SAAS_GROUPS.items():
        if re.search(rx, industry, re.I):
            return g
    return "Enterprise & Other"


def build_top100(path: Path) -> tuple[list[dict], dict]:
    rows = read_csv(path)
    for r in rows:
        r["arr"] = parse_money(r.get("ARR"))
        r["val"] = parse_money(r.get("Valuation"))
        r["fund"] = parse_money(r.get("Total Funding"))
        try:
            r["emp"] = float((r.get("Employees") or "").replace(",", ""))
        except ValueError:
            r["emp"] = None
        r["g"] = saas_group(r.get("Industry") or "")

    def ratio(a, b):
        return a / b if a and b else None

    def block(rs):
        mult = [ratio(r["val"], r["arr"]) for r in rs]
        ape = [ratio(r["arr"], r["emp"]) for r in rs]
        fe = [ratio(r["arr"], r["fund"]) for r in rs]
        ages = [2025 - int(r["Founded Year"]) for r in rs if (r.get("Founded Year") or "").isdigit()]
        g2 = [float(r["G2 Rating"]) for r in rs if re.fullmatch(r"\d(\.\d)?", r.get("G2 Rating") or "")]
        return (f"Median ARR {money(med(r['arr'] for r in rs))}; median valuation/ARR multiple "
                f"{(med(mult) or 0):.1f}x; median ARR per employee {money(med(ape))}; median ARR per dollar raised "
                f"{(med(fe) or 0):.1f}x; median age {med(ages)} years; median G2 rating {med(g2)}.")

    def line(r):
        return (f"- {r['Company Name']} ({r['Industry']}, founded {r['Founded Year']}, {r['HQ']}): ARR {r['ARR']}, "
                f"valuation {r['Valuation']}, raised {r['Total Funding']}, {r['Employees']} employees, "
                f"product {r['Product']}, G2 {r['G2 Rating']}")
    docs, stats = [], {}
    docs.append(doc("top100", "SaaS leader benchmarks: top 100 SaaS companies (2025)", f"""
# SaaS leader benchmarks: top 100 SaaS companies (2025)

Across all 100: {block(rows)}
These leaders are typically well over a decade old, so reaching this scale is a long game. ARR per employee is a useful efficiency yardstick for a new SaaS plan, and the valuation/ARR multiple shows how investors price recurring revenue.

## Groups
{chr(10).join(f'- {g}: {len([r for r in rows if r["g"] == g])} companies. ' + block([r for r in rows if r["g"] == g]) for g in sorted({r['g'] for r in rows}))}

Caveat: a compilation of company-reported and press figures for the largest winners only; some values (funding of very old companies, private valuations) are rough or out of date. It shows what success looks like, not the odds of getting there.
""", "dataset://top_100_saas_companies_2025", published_at="2025-01-01"))
    for g in sorted({r["g"] for r in rows}):
        rs = sorted([r for r in rows if r["g"] == g], key=lambda r: -(r["arr"] or 0))
        stats[g] = {"n": len(rs)}
        docs.append(doc("top100", f"SaaS case studies (successful): {g} leaders", f"""
# SaaS case studies (successful, category leaders): {g}

{block(rs)}

## Companies
{chr(10).join(line(r) for r in rs)}

Use: these are the incumbents a new {g.lower()} SaaS idea competes with or must differentiate from.
Caveat: indicative company-reported and press figures; provenance not verified.
""", f"dataset://top_100_saas_companies_2025/{slug(g)}", published_at="2025-01-01"))
    return docs, stats


# ----------------------------------------------------------------------------- 5. Software pricing

def build_pricing(path: Path) -> list[dict]:
    rows = read_csv(path)
    for r in rows:
        r["std"] = parse_money(r.get("Standard_Price_Monthly_USD"))
        r["stu"] = parse_money(r.get("Student_Price_Monthly_USD")) or 0.0
    lines_ = "\n".join(f"- {r['Software_Name']} ({r['Category']}): ${r['std'] or 0:.2f}/month standard, "
                       f"${r['stu']:.2f}/month for students ({r['Discount_Percentage']} off, verified by "
                       f"{r['Verification_Method']})" for r in rows)
    by = defaultdict(list)
    for r in rows:
        by[r["Category"]].append(r["std"])
    cats = "; ".join(f"{c} median ${med(v) or 0:.2f} (n={len(v)})" for c, v in sorted(by.items(), key=lambda kv: -len(kv[1])))
    free = sum(1 for r in rows if not r["stu"])
    return [doc("pricing", "SaaS pricing benchmarks: prosumer and student software prices", f"""
# SaaS pricing benchmarks: individual / prosumer software

{len(rows)} widely used software products. Median standard price ${med(r['std'] for r in rows) or 0:.2f} per user per month. {free} of {len(rows)} ({pct(free, len(rows))}%) are free for verified students, a common land-and-expand tactic to win future professional users.
Median standard price by category: {cats}.

## Products
{lines_}

Caveat: list prices at one point in time, single-user plans; team and enterprise tiers cost more.
""", "dataset://student-software-pricing", category="business")]


# ----------------------------------------------------------------------------- 6. Business ideas (MIT)

def build_ideas(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for i in data.get("ideas", []):
        out.append(doc("ideas", f"Validated idea signal ({i.get('category')}): {i['title']}", f"""
# Idea demand signal ({i.get('category')}): {i['title']}

Pitch: {i.get('pitch')}
Tags: {', '.join(i.get('tags') or [])}. Target keyword "{i.get('keyword')}": {i.get('search_volume')} monthly searches, {i.get('growth_percent')}% growth, {i.get('competition')} competition, build difficulty {i.get('difficulty')}. Estimated revenue range: {i.get('revenue_range')}.
Scores (out of 10): opportunity {i.get('opportunity_score')}, problem severity {i.get('problem_score')}, feasibility {i.get('feasibility_score')}, timing {i.get('timing_score')}.
Existing competitors: {', '.join(i.get('competitor_names') or []) or 'none listed'}.

Caveat: an AI-scored idea mined from Reddit and app-store complaints, not a company outcome; use it as a demand signal only.
""", i.get("url") or "https://businessideasdb.com", published_at=(i.get("created_at") or "")[:10] or None))
    return out


# ----------------------------------------------------------------------------- 7. GitHub AI ecosystem

def build_ghai(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", errors="replace", newline="") as f:
        rows = list(csv.DictReader(f))
    by = defaultdict(list)
    for r in rows:
        by[r.get("ai_category") or "Other"].append(r)

    def num(r, k):
        try:
            return float(r[k])
        except (ValueError, KeyError):
            return 0.0
    docs = []
    flags = ["uses_rag", "uses_agents", "uses_openai", "uses_anthropic", "uses_langchain", "uses_huggingface",
             "uses_ollama", "uses_mcp", "uses_vector_db", "uses_fastapi"]
    for cat, rs in sorted(by.items(), key=lambda kv: -len(kv[1])):
        n = len(rs)
        maint = Counter(r["maintenance_status"] for r in rs)
        tier = Counter(r["popularity_tier"] for r in rs)
        years = Counter(r["created_year"] for r in rs)
        top = sorted(rs, key=lambda r: -num(r, "stars"))[:8]
        dead_big = [r for r in rs if r["maintenance_status"] == "Inactive" and num(r, "stars") >= 1000]
        dead_big.sort(key=lambda r: -num(r, "stars"))
        stack = "; ".join(f"{k.replace('uses_', '')} {pct(sum(r.get(k) == '1' for r in rs), n)}%" for k in flags)
        docs.append(doc("ghai", f"AI developer ecosystem evidence: {cat} open-source projects (GitHub 2026)", f"""
# AI developer ecosystem: {cat} (open-source GitHub projects, 2026)

{n:,} public repositories. Maintenance status: {', '.join(f'{k} {pct(v, n)}%' for k, v in maint.most_common())}. Popularity: {', '.join(f'{k} {pct(v, n)}%' for k, v in tier.most_common())}.
Created per year: {', '.join(f'{k}: {v}' for k, v in sorted(years.items()) if k)}.
Stack usage: {stack}.

## Leading projects (the free / open-source competition for a {cat} product)
{chr(10).join(f"- {r['full_name']} ({int(num(r, 'stars')):,} stars, {r['language']}, {r['license']}): {(r['description'] or '')[:160]}" for r in top)}

## Popular projects that went inactive (abandoned despite traction)
{chr(10).join(f"- {r['full_name']} ({int(num(r, 'stars')):,} stars, last push {int(num(r, 'days_since_last_push'))} days ago): {(r['description'] or '')[:140]}" for r in dead_big[:5]) or '- none'}

Reading: a crowded open-source field with a high inactive share means many tools are being built and abandoned; a commercial product needs a clear edge (hosting, compliance, support, vertical focus) over the free leaders.
Caveat: GitHub metadata compiled in 2026; stars measure attention, not revenue.
""", f"dataset://github_ai_intelligence_2026/{slug(cat)}", category="technology"))
    return docs


# ----------------------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--yc-json", type=Path, help="use a local copy of yc-oss companies/all.json instead of downloading")
    ap.add_argument("--cache-yc", action="store_true", help="keep the YC download in the subset dir (~11 MB)")
    ap.add_argument("--per-tier", type=int, default=4, help="YC case studies per tier per sector")
    ap.add_argument("--samples", type=Path, default=SAMPLES)
    ap.add_argument("--subset-dir", type=Path, default=SUBSET_DIR)
    ap.add_argument("--corpus-file", type=Path, default=CORPUS_FILE)
    args = ap.parse_args()
    started = time.perf_counter()
    s = args.samples
    docs: list[dict] = []
    stats: dict = {}
    counts: Counter = Counter()

    yc = load_yc(args.yc_json, args.subset_dir / "yc_companies.json" if args.cache_yc else None)
    d, stats["yc"] = build_yc(yc, args.per_tier)
    docs += d
    counts["yc"] = len(d)

    steps = [
        ("crunchbase", s / "startup" / "startup data.csv", build_crunchbase),
        ("india_funding", s / "startup funding_sass" / "sf.csv", build_funding),
        ("top100_saas", s / "sass dataset" / "top_100_saas_companies_2025.csv", build_top100),
        ("pricing", s / "student discount and price_sass" / "student-software-pricing.csv", build_pricing),
        ("ideas", s / "business-ideas-dataset-main" / "business-ideas-dataset-main" / "data" / "ideas.json", build_ideas),
        ("github_ai", s / "vague" / "github_ai_intelligence_2026.csv", build_ghai),
    ]
    for name, path, fn in steps:
        if not path.exists():
            print(f"  skip {name}: {path} not found")
            continue
        out = fn(path)
        if isinstance(out, tuple):
            out, stats[name] = out
        docs += out
        counts[name] = len(out)

    args.subset_dir.mkdir(parents=True, exist_ok=True)
    (args.subset_dir / "sector_stats.json").write_text(json.dumps(stats, indent=1, ensure_ascii=False, default=str),
                                                       encoding="utf-8")
    args.corpus_file.parent.mkdir(parents=True, exist_ok=True)
    with args.corpus_file.open("w", encoding="utf-8") as f:
        for x in docs:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    tiers = Counter(re.search(r"\((successful|moderate|failed)\)", x["title"]).group(1)
                    for x in docs if re.search(r"case study \((successful|moderate|failed)\)", x["title"], re.I))
    print(f"documents by source: {dict(counts)}; YC case studies by tier: {dict(tiers)}")
    print(f"wrote {args.corpus_file} ({len(docs)} RAG documents, {args.corpus_file.stat().st_size / 1e6:.2f} MB)")
    print(f"done in {time.perf_counter() - started:.0f}s. Next: scripts/seed_kb/ingest.py --only tech_saas")
    return 0


if __name__ == "__main__":
    sys.exit(main())
