"""Find which ATS, if any, hosts a company's public job board.

Given a company name, try the slug forms providers actually use against every
provider, keep the ones that return real postings, and report the board's own
name so a human can confirm it is the right company.
"""
from __future__ import annotations

import concurrent.futures as cf
import json
import re
import urllib.error
import urllib.request

from .providers import UA, fetch_postings

TIMEOUT = 10

# How to ask each provider "does this slug exist, and how many postings?"
PROBES = {
    "greenhouse": ("https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=false",
                   "GET", None, lambda d: len(d.get("jobs", []))),
    "lever": ("https://api.lever.co/v0/postings/{slug}?mode=json",
              "GET", None, lambda d: len(d) if isinstance(d, list) else 0),
    "ashby": ("https://api.ashbyhq.com/posting-api/job-board/{slug}",
              "GET", None, lambda d: len(d.get("jobs", []))),
    "workable": ("https://apply.workable.com/api/v3/accounts/{slug}/jobs",
                 "POST", b"{}", lambda d: d.get("total", len(d.get("results", [])))),
    "smartrecruiters": ("https://api.smartrecruiters.com/v1/companies/{slug}/postings",
                        "GET", None, lambda d: d.get("totalFound", len(d.get("content", [])))),
    "recruitee": ("https://{slug}.recruitee.com/api/offers/",
                  "GET", None, lambda d: len(d.get("offers", []))),
    "rippling": ("https://api.rippling.com/platform/api/ats/v1/board/{slug}/jobs",
                 "GET", None, lambda d: len(d) if isinstance(d, list) else 0),
    "bamboohr": ("https://{slug}.bamboohr.com/careers/list",
                 "GET", None, lambda d: len(d.get("result", [])) if isinstance(d, dict) else 0),
}


def slug_variants(name: str) -> list[str]:
    """Company name to the slug forms ATS providers use.

    The bare first word is deliberately not tried. In testing it produced
    mostly false positives: a short generic slug almost always belongs to some
    other company.
    """
    cleaned = re.sub(r"[^a-z0-9 ]", "", name.lower().strip())
    words = cleaned.split()
    variants = ["".join(words), "-".join(words)]
    if len(words) > 2:
        # Many boards drop a generic last word ("Acme Data Systems" -> "acmedata").
        variants += ["".join(words[:-1]), "-".join(words[:-1])]
    variants.append("".join(w.capitalize() for w in words))  # SmartRecruiters style
    out: list[str] = []
    for v in variants:
        if len(v) > 3 and v not in out:
            out.append(v)
    return out


def probe(provider: str, slug: str) -> dict | None:
    """A hit dict if this provider has a non-empty board at this slug, else None."""
    url_t, method, body, count = PROBES[provider]
    url = url_t.format(slug=slug)
    headers = {"User-Agent": UA, "Accept": "application/json"}
    if body:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            data = json.loads(r.read())
        n = count(data)
    except (urllib.error.URLError, TimeoutError, OSError,
            json.JSONDecodeError, UnicodeDecodeError, AttributeError, TypeError):
        return None
    if not isinstance(n, int) or n <= 0:
        return None  # a board with nothing open is not useful
    return {"provider": provider, "slug": slug, "count": n}


def identify(provider: str, slug: str) -> tuple[str, str]:
    """The board's declared company name (Greenhouse only) and one sample title.

    A 200 proves a board exists, not that it belongs to the company you meant.
    """
    name, sample = "?", ""
    try:
        if provider == "greenhouse":
            req = urllib.request.Request(f"https://boards-api.greenhouse.io/v1/boards/{slug}",
                                         headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                name = json.load(r).get("name") or "?"
        jobs = fetch_postings(provider, slug)
        if jobs:
            j = jobs[0]
            sample = j.get("title") or j.get("text") or j.get("name") or j.get("jobOpeningName") or ""
    except Exception:
        pass
    return name, sample


def discover(names: list[str], workers: int = 16) -> dict[str, list[dict]]:
    """Probe every name x slug variant x provider. Returns hits keyed by name."""
    tasks = [(n, p, s) for n in names for s in slug_variants(n) for p in PROBES]
    hits: dict[str, list[dict]] = {}
    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(probe, p, s): n for (n, p, s) in tasks}
        for fut in cf.as_completed(futs):
            res = fut.result()
            if res:
                hits.setdefault(futs[fut], []).append(res)
    with cf.ThreadPoolExecutor(max_workers=12) as ex:
        flat = [h for hs in hits.values() for h in hs]
        for h, (board, sample) in zip(flat, ex.map(lambda h: identify(h["provider"], h["slug"]), flat)):
            h["board"], h["sample"] = board, sample
    return hits
