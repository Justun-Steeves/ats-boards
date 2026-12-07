"""Fetch and normalize public job postings from applicant tracking systems.

Most companies host their careers page on one of a handful of ATS products, and
each of those exposes an unauthenticated JSON endpoint behind the page. The
shapes all differ. This module fetches from each one and maps every posting onto
the same Job record.
"""
from __future__ import annotations

import html
import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

UA = "Mozilla/5.0 (compatible; ats-boards/0.1)"
TIMEOUT = 25

PROVIDERS = (
    "greenhouse", "lever", "ashby", "workable",
    "smartrecruiters", "recruitee", "rippling", "bamboohr",
)

# These list endpoints return titles only. A second request per posting is
# needed to get the description.
DETAIL_PROVIDERS = {"smartrecruiters", "rippling", "workable"}


@dataclass
class Job:
    provider: str
    company: str
    title: str
    location: str
    remote: bool
    posted: str          # YYYY-MM-DD, or "" when the provider does not say
    url: str
    description: str

    def to_dict(self) -> dict:
        return asdict(self)


def get_json(url: str, method: str = "GET", body: bytes | None = None, attempts: int = 4):
    """GET or POST a URL and parse JSON, retrying the statuses these APIs throttle with.

    A single 429 would otherwise look exactly like "this company has no board",
    so throttling gets retried with backoff (honouring Retry-After) before giving up.
    """
    headers = {"User-Agent": UA, "Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    last: Exception | None = None
    for i in range(attempts):
        req = urllib.request.Request(url, data=body, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            last = e
            if e.code not in (429, 500, 502, 503, 504):
                raise
            wait = float(e.headers.get("Retry-After") or 0) or (2 ** i) * 1.5
            if i < attempts - 1:
                time.sleep(min(wait, 30))
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last = e
            if i < attempts - 1:
                time.sleep(2 ** i)
    raise last if last else RuntimeError(f"failed: {url}")


def strip_html(s: str | None) -> str:
    if not s:
        return ""
    s = html.unescape(s)  # Greenhouse escapes its HTML, so decode before stripping tags
    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def fetch_postings(provider: str, slug: str) -> list[dict]:
    """Raw posting dicts from one company's board, in the provider's own shape."""
    if provider == "greenhouse":
        d = get_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true")
        return d.get("jobs", [])
    if provider == "lever":
        d = get_json(f"https://api.lever.co/v0/postings/{slug}?mode=json")
        return d if isinstance(d, list) else []
    if provider == "ashby":
        d = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true")
        return d.get("jobs", [])
    if provider == "workable":
        # POST only. A GET returns 404, which reads as "no board".
        d = get_json(f"https://apply.workable.com/api/v3/accounts/{slug}/jobs",
                     method="POST", body=b"{}")
        return d.get("results", [])
    if provider == "smartrecruiters":
        d = get_json(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100")
        return d.get("content", [])
    if provider == "recruitee":
        d = get_json(f"https://{slug}.recruitee.com/api/offers/")
        return d.get("offers", [])
    if provider == "rippling":
        d = get_json(f"https://api.rippling.com/platform/api/ats/v1/board/{slug}/jobs")
        return d if isinstance(d, list) else []
    if provider == "bamboohr":
        # Unknown slugs get BambooHR's marketing page with HTTP 200, so the status
        # code proves nothing. The JSON parse failing is the real "not found".
        d = get_json(f"https://{slug}.bamboohr.com/careers/list")
        return d.get("result", []) if isinstance(d, dict) else []
    raise ValueError(f"unknown provider: {provider}")


def fetch_detail(provider: str, slug: str, p: dict) -> str:
    """Full description for one posting from a titles-only provider, or ""."""
    try:
        if provider == "smartrecruiters" and p.get("id"):
            d = get_json(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings/{p['id']}")
            sec = (d.get("jobAd") or {}).get("sections") or {}
            parts = [(sec.get(k) or {}).get("text") for k in
                     ("jobDescription", "qualifications", "additionalInformation")]
            return strip_html(" ".join(x for x in parts if x))
        if provider == "rippling" and (p.get("uuid") or p.get("id")):
            d = get_json(f"https://api.rippling.com/platform/api/ats/v1/board/{slug}/jobs/"
                         f"{p.get('uuid') or p.get('id')}")
            desc = d.get("description")
            if isinstance(desc, dict):  # nested {company, role} blocks
                desc = " ".join(str(v) for v in desc.values() if v)
            return strip_html(desc)
        if provider == "workable" and p.get("shortcode"):
            d = get_json(f"https://apply.workable.com/api/v2/accounts/{slug}/jobs/{p['shortcode']}")
            return strip_html(" ".join(d.get(k) or "" for k in
                                       ("description", "requirements", "benefits")))
    except Exception:
        return ""
    return ""


def normalize(provider: str, company: str, slug: str, p: dict) -> Job:
    """Map one raw posting onto a Job."""
    title = loc = url = desc = posted = ""
    remote: bool | None = None

    if provider == "greenhouse":
        title = p.get("title") or ""
        loc = (p.get("location") or {}).get("name") or ""
        url = p.get("absolute_url") or ""
        desc = strip_html(p.get("content"))
        posted = (p.get("updated_at") or p.get("first_published") or "")[:10]

    elif provider == "lever":
        title = p.get("text") or ""
        loc = (p.get("categories") or {}).get("location") or ""
        url = p.get("hostedUrl") or ""
        desc = f"{p.get('descriptionPlain') or ''} {p.get('additionalPlain') or ''}".strip()
        wt = (p.get("workplaceType") or "").lower()
        if wt:
            remote = wt == "remote"
        ms = p.get("createdAt")
        if isinstance(ms, (int, float)):
            posted = datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d")

    elif provider == "ashby":
        title = p.get("title") or ""
        loc = p.get("location") or ""
        extra = [s.get("location") for s in (p.get("secondaryLocations") or [])
                 if isinstance(s, dict) and s.get("location")]
        if extra:
            loc = ", ".join([loc, *extra]) if loc else ", ".join(extra)
        url = p.get("jobUrl") or p.get("applyUrl") or ""
        desc = p.get("descriptionPlain") or strip_html(p.get("descriptionHtml"))
        remote = p.get("isRemote")
        posted = (p.get("publishedAt") or "")[:10]

    elif provider == "workable":
        title = p.get("title") or ""
        L = p.get("location") or {}
        loc = ", ".join(x for x in (L.get("city"), L.get("region"), L.get("country")) if x)
        loc = loc or ("Remote" if p.get("remote") else "")
        code = p.get("shortcode") or ""
        url = f"https://apply.workable.com/{slug}/j/{code}/" if code else ""
        desc = strip_html(p.get("description"))
        remote = p.get("remote")
        posted = (p.get("published_on") or p.get("created_at") or "")[:10]

    elif provider == "smartrecruiters":
        title = p.get("name") or ""
        L = p.get("location") or {}
        loc = ", ".join(x for x in (L.get("city"), L.get("region"), L.get("country")) if x)
        remote = L.get("remote")
        url = f"https://jobs.smartrecruiters.com/{slug}/{p.get('id') or ''}"
        posted = (p.get("releasedDate") or "")[:10]

    elif provider == "recruitee":
        title = p.get("title") or ""
        loc = p.get("location") or ""
        url = p.get("careers_url") or p.get("url") or ""
        desc = strip_html(p.get("description"))
        posted = (p.get("published_at") or "")[:10]

    elif provider == "rippling":
        title = p.get("name") or ""
        loc = (p.get("workLocation") or {}).get("label") or ""
        url = p.get("url") or ""

    elif provider == "bamboohr":
        title = p.get("jobOpeningName") or p.get("name") or ""
        L = p.get("location") or {}
        loc = ", ".join(x for x in (L.get("city"), L.get("state"), L.get("country")) if x)
        if p.get("isRemote") or p.get("locationType") == "remote":
            remote = True
        url = f"https://{slug}.bamboohr.com/careers/{p['id']}" if p.get("id") else ""
        posted = (p.get("datePosted") or "")[:10]

    else:
        raise ValueError(f"unknown provider: {provider}")

    if remote is None:
        # Fall back to the text when the provider has no explicit flag.
        remote = bool(re.search(r"\bremote\b|\banywhere\b", f"{loc} {title}", re.I))

    return Job(provider=provider, company=company, title=title.strip(),
               location=loc.strip(), remote=bool(remote), posted=posted,
               url=url, description=desc[:20000])


def fetch_jobs(provider: str, slug: str, company: str | None = None,
               details: bool = True) -> list[Job]:
    """Every posting on one board as Job records."""
    company = company or slug
    jobs = []
    for p in fetch_postings(provider, slug):
        job = normalize(provider, company, slug, p)
        if details and provider in DETAIL_PROVIDERS and len(job.description) < 200:
            job.description = fetch_detail(provider, slug, p)[:20000]
            time.sleep(0.4)  # one request per posting, so keep it polite
        if job.title:
            jobs.append(job)
    return jobs
