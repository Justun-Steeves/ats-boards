"""Command line entry point.

    python -m atsboards fetch greenhouse <slug> [--remote] [--keyword sql] [--json]
    python -m atsboards fetch-all boards.yaml [--db jobs.db]
    python -m atsboards discover "Company Name" ["Another"]
    python -m atsboards summary --db jobs.db
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import re
import sys
import urllib.error
from datetime import date

from . import discover as disc
from . import store
from .providers import PROVIDERS, fetch_jobs


def _filter(jobs, remote: bool, keyword: str | None):
    if remote:
        jobs = [j for j in jobs if j.remote]
    if keyword:
        pat = re.compile(keyword, re.I)
        jobs = [j for j in jobs if pat.search(j.title) or pat.search(j.description)]
    return jobs


def _print(jobs, as_json: bool):
    if as_json:
        json.dump([j.to_dict() for j in jobs], sys.stdout, indent=2)
        print()
        return
    for j in jobs:
        tag = "remote" if j.remote else ""
        print(f"{j.title[:60]:<60}  {j.location[:30]:<30}  {tag:<6}  {j.url}")
    print(f"\n{len(jobs)} posting(s)")


def cmd_fetch(a):
    jobs = _filter(fetch_jobs(a.provider, a.slug, a.company, details=not a.fast), a.remote, a.keyword)
    _print(jobs, a.json)
    if a.db:
        new = store.save(store.connect(a.db), jobs)
        print(f"{new} new posting(s) saved to {a.db}", file=sys.stderr)


def _load_boards(path: str) -> list[dict]:
    import yaml  # only needed for this command
    with open(path, encoding="utf-8") as f:
        return [b for b in (yaml.safe_load(f) or {}).get("boards", []) if not b.get("disabled")]


def cmd_fetch_all(a):
    boards = _load_boards(a.boards)
    conn = store.connect(a.db) if a.db else None
    today = date.today().isoformat()

    def run(b):
        try:
            return b, fetch_jobs(b["provider"], b["slug"], b.get("company")), None
        except urllib.error.HTTPError as e:
            return b, [], f"HTTP {e.code}"
        except Exception as e:  # report and carry on with the other boards
            return b, [], type(e).__name__

    failures = []
    with cf.ThreadPoolExecutor(max_workers=8) as ex:
        for b, jobs, err in ex.map(run, boards):
            name = b.get("company") or b["slug"]
            if err:
                failures.append((name, err))
                print(f"  {name:<28} FAILED: {err}")
                continue
            jobs = _filter(jobs, a.remote, a.keyword)
            note = ""
            if conn:
                note = f"{store.save(conn, jobs, today)} new"
            print(f"  {name:<28} {len(jobs):>4} postings  {note}")
    if failures:
        print("\nHTTP 404 usually means the company moved ATS or renamed its board. "
              "Run `discover` on it again.")


def cmd_discover(a):
    hits = disc.discover(a.names)
    print(f"{'COMPANY':<24} {'PROVIDER':<15} {'SLUG':<22} {'JOBS':>5}  {'BOARD NAME':<28} SAMPLE TITLE")
    for name in a.names:
        for h in sorted(hits.get(name, []), key=lambda x: -x["count"]):
            print(f"{name[:23]:<24} {h['provider']:<15} {h['slug'][:21]:<22} {h['count']:>5}  "
                  f"{h['board'][:27]:<28} {h['sample'][:40]}")
    missing = [n for n in a.names if n not in hits]
    if missing:
        print("\nNo public board found for: " + ", ".join(missing))
    print("\nCheck the board name and sample title before trusting a hit.")


def cmd_summary(a):
    rows = store.summary(store.connect(a.db))
    print(f"{'COMPANY':<28} {'OPEN':>5} {'REMOTE':>7} {'%':>4}  TRACKED SINCE")
    for r in rows:
        print(f"{r['company'][:27]:<28} {r['open_roles']:>5} {r['remote_roles']:>7} "
              f"{int(r['pct_remote']):>3}%  {r['tracked_since']}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="atsboards", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def filters(p):
        p.add_argument("--remote", action="store_true", help="remote postings only")
        p.add_argument("--keyword", help="regex matched against title and description")
        p.add_argument("--db", help="SQLite file to save results into")

    f = sub.add_parser("fetch", help="list one company's postings")
    f.add_argument("provider", choices=PROVIDERS)
    f.add_argument("slug")
    f.add_argument("--company", help="display name (defaults to the slug)")
    f.add_argument("--json", action="store_true")
    f.add_argument("--fast", action="store_true", help="skip per-posting detail requests")
    filters(f)
    f.set_defaults(func=cmd_fetch)

    fa = sub.add_parser("fetch-all", help="poll every board in a YAML file")
    fa.add_argument("boards")
    filters(fa)
    fa.set_defaults(func=cmd_fetch_all)

    d = sub.add_parser("discover", help="find which ATS hosts a company's board")
    d.add_argument("names", nargs="+")
    d.set_defaults(func=cmd_discover)

    s = sub.add_parser("summary", help="open and remote roles per company from a saved DB")
    s.add_argument("--db", required=True)
    s.set_defaults(func=cmd_summary)

    a = ap.parse_args(argv)
    a.func(a)


if __name__ == "__main__":
    main()
