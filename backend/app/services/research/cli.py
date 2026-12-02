"""Run IdeaForm's web-discovery scraper by hand, without the API or the database.

    cd backend
    .venv\\Scripts\\python -m app.services.research.cli "coffee pickup app for students"
    .venv\\Scripts\\python -m app.services.research.cli "clinic booking" --sources wikipedia,github --fetch 3
    .venv\\Scripts\\python -m app.services.research.cli --website "Shopify"
    .venv\\Scripts\\python -m app.services.research.cli --json "tutor marketplace" > hits.json

``--fetch N`` reads the first N result pages exactly as a research run does: robots.txt
is checked with the crawler's User-Agent, requests to one site are spaced out, the
page goes through the same adapter and quality check, and nothing is stored.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import asdict

from app.config import get_settings
from app.services.research import sources


def _fetch(urls: list[str]) -> None:
    from app.services.scrapers import adapters
    from app.services.scrapers.fetcher import fetch
    from app.services.scrapers.guard import DomainRateLimiter, RobotsCache, domain_of
    from app.services.scrapers.quality import check_quality

    settings = get_settings()
    robots = RobotsCache(settings.crawler_user_agent)
    limiter = DomainRateLimiter(settings.scraper_min_delay_seconds)
    for url in urls:
        print(f"\n--- {url}")
        decision = robots.check(url)
        if not decision.allowed:
            print(f"    skipped: robots.txt does not allow it ({decision.reason})")
            continue
        adapter = adapters.select(url)
        limiter.wait(domain_of(url), decision.crawl_delay)
        result = fetch(adapter.fetch_url(url))
        if not result.ok:
            print(f"    not fetched: {result.error or result.status}")
            continue
        page = adapter.extract(url, result.body, result.content_type)
        if page is None:
            print("    no readable text")
            continue
        reason = check_quality(page.text, raw_size=len(result.body), min_words=settings.scraper_min_words)
        words = len(page.text.split())
        print(f"    {adapter.name} adapter, {words} words, quality: {reason or 'ok'}")
        print("    " + " ".join(page.text.split()[:80]) + (" ..." if words > 80 else ""))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.services.research.cli",
                                     description="Search official open APIs the way a research run does.")
    parser.add_argument("query", nargs="?", help="what to research, e.g. 'coffee pickup app'")
    parser.add_argument("-n", "--max", type=int, default=get_settings().search_max_results,
                        help="number of results (default %(default)s)")
    parser.add_argument("--sources", help=f"comma-separated subset of {','.join(sources.ALL_SOURCES)} "
                                          f"(default: SEARCH_SOURCES = {get_settings().search_sources})")
    parser.add_argument("--fetch", type=int, default=0, metavar="N",
                        help="also read the first N pages through the robots.txt guard")
    parser.add_argument("--website", metavar="NAME", help="look up an organisation's official website (Wikidata)")
    parser.add_argument("--json", action="store_true", help="print results as JSON")
    parser.add_argument("-v", "--verbose", action="store_true", help="log each API call")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(message)s")

    with sources.make_client() as client:
        if args.website:
            site = sources.official_website(client, args.website)
            print(json.dumps({"name": args.website, "website": site[0] if site else None,
                              "source": site[1] if site else None}, indent=2) if args.json
                  else (f"{args.website}: {site[0]}  (from {site[1]})" if site
                        else f"{args.website}: no official website on Wikidata"))
            if not args.query:
                return 0
        if not args.query:
            parser.error("give a query, or --website NAME")
        names = [s.strip() for s in args.sources.split(",")] if args.sources else None
        unknown = [n for n in names or [] if n not in sources.SOURCES]
        if unknown:
            parser.error(f"unknown source(s): {', '.join(unknown)}")
        found, counts, answered = sources.search_all(client, args.query, args.max, names)

    if args.json:
        print(json.dumps({"query": args.query, "keywords": sources.keywords(args.query), "per_source": counts,
                          "results": [asdict(f) for f in found]}, indent=2, ensure_ascii=False))
    else:
        print(f"Query: {args.query}\nKeywords: {' '.join(sources.keywords(args.query))}")
        print("Per source: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
        if not found:
            print("No on-topic results." if answered else "No source answered (offline or rate-limited).")
        for i, f in enumerate(found, 1):
            print(f"\n{i:2}. [{f.origin}] {f.title}\n    {f.url}")
            if f.snippet:
                print("    " + f.snippet[:240] + ("..." if len(f.snippet) > 240 else ""))
    if args.fetch and found:
        _fetch([f.url for f in found[: args.fetch]])
    return 0 if (found or answered) else 1


if __name__ == "__main__":
    sys.exit(main())
