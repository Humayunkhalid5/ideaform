"""Measure how an analysis fills the project pages while it runs.

Creates a project for a probe account, starts the full analysis and polls the same endpoints
the pages read, every few seconds. It records when each page first has something to show
(Understanding, Research, Evaluation, Blueprint, Documents) and, at the end, each step's time.

    backend\\.venv\\Scripts\\python scripts\\probe_live_run.py [--expertise technical|non_technical]
        [--api http://localhost:8000] [--idea "..."] [--out file.json]

The probe account's password is generated on the first run and kept in
scripts/.probe_account.json (git-ignored), so later runs reuse it.
"""

from __future__ import annotations

import argparse
import json
import secrets
import sys
import time
from pathlib import Path

import httpx

ACCOUNT = Path(__file__).with_name(".probe_account.json")
IDEA = (
    "A mobile app for barber shops in Lahore: customers book a time slot, see the queue and pay "
    "online; the shop owner manages barbers, services, prices and a loyalty card. Revenue from a "
    "monthly subscription per shop."
)


def account(api: httpx.Client) -> dict:
    if ACCOUNT.exists():
        data = json.loads(ACCOUNT.read_text())
    else:
        data = {"email": f"probe-{secrets.token_hex(4)}@example.com", "password": secrets.token_urlsafe(18)}
        ACCOUNT.write_text(json.dumps(data))
        api.post("/auth/register", json={**data, "full_name": "Live run probe"}).raise_for_status()
    token = api.post("/auth/login", json=data)
    token.raise_for_status()
    return {"Authorization": f"Bearer {token.json()['access_token']}"}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--expertise", default="technical", choices=["technical", "non_technical"])
    ap.add_argument("--idea", default=IDEA)
    ap.add_argument("--every", type=float, default=3.0)
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    api = httpx.Client(base_url=args.api, timeout=60)
    api.headers.update(account(api))
    body = {"idea_text": args.idea, "expertise": args.expertise, "help_level": "everything"}
    if args.expertise == "technical":
        body["title"] = "Barber booking probe"
    project = api.post("/projects", json=body).json()
    pid = project["id"]
    run = api.post(f"/projects/{pid}/analyse", json={}).json()
    rid = run["run_id"]
    print(f"project {pid} run {rid}")

    started = time.monotonic()
    first: dict[str, float] = {}
    timeline: list[dict] = []

    def seen(page: str, has: bool) -> None:
        if has and page not in first:
            first[page] = round(time.monotonic() - started, 1)
            print(f"  {first[page]:7.1f}s  {page} has content")

    status = "running"
    while status in ("queued", "running"):
        time.sleep(args.every)
        detail = api.get(f"/projects/{pid}").json()
        reqs = api.get(f"/projects/{pid}/requirements").json()
        sources = api.get(f"/projects/{pid}/sources").json()
        evals = api.get(f"/projects/{pid}/evaluations").json()
        arts = api.get(f"/projects/{pid}/artifacts").json()
        reports = api.get(f"/projects/{pid}/reports").json()
        live = api.get(f"/runs/{rid}").json()
        status = live.get("status", "failed")
        version = detail.get("version") or {}
        n_sections = len(arts.get("artifacts") or []) if isinstance(arts, dict) else 0
        kc = [s for s in sources if s.get("kb") == "C"] if isinstance(sources, list) else []
        seen("understanding", bool(version.get("structured_idea")) or bool(reqs))
        seen("research", bool(kc))
        seen("evaluation", bool(evals))
        seen("evaluation (full)", any(not e.get("preliminary") for e in evals or []))
        seen("blueprint", n_sections > 0)
        seen("documents", bool(reports.get("reports")) if isinstance(reports, dict) else False)
        timeline.append({"t": round(time.monotonic() - started, 1), "requirements": len(reqs or []),
                         "sources": len(kc), "evaluations": len(evals or []), "sections": n_sections,
                         "reports": len(reports.get("reports") or []) if isinstance(reports, dict) else 0,
                         "status": status})

    total = round(time.monotonic() - started, 1)
    live = api.get(f"/runs/{rid}").json()
    steps = (live.get("output") or {}).get("steps") or []
    print(f"\nrun {status} in {total}s")
    for s in steps:
        print(f"  {str(s.get('step')):22s} {str(s.get('status')):10s} {s.get('seconds')}")
    result = {"project_id": pid, "run_id": rid, "expertise": args.expertise, "total_seconds": total,
              "first_content_seconds": first, "steps": steps, "timeline": timeline}
    if args.out:
        Path(args.out).write_text(json.dumps(result, indent=2, default=str))
    return 0 if status == "succeeded" else 1


if __name__ == "__main__":
    raise SystemExit(main())
