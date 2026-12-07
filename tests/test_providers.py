"""Offline tests: each fixture is a trimmed copy of the shape that provider returns."""
import sqlite3

from atsboards import normalize
from atsboards.discover import slug_variants
from atsboards import store


def test_greenhouse():
    p = {"title": "Support Engineer", "location": {"name": "Remote - Canada"},
         "absolute_url": "https://example.com/j/1",
         "content": "&lt;p&gt;Help &amp; fix things&lt;/p&gt;",
         "updated_at": "2026-11-30T10:00:00-05:00"}
    j = normalize("greenhouse", "Acme", "acme", p)
    assert j.title == "Support Engineer"
    assert j.remote is True                      # from the location text
    assert j.posted == "2026-11-30"
    assert j.description == "Help & fix things"  # entities decoded, tags stripped


def test_lever_workplace_type_wins_over_text():
    p = {"text": "Remote Operations Analyst", "categories": {"location": "Toronto"},
         "hostedUrl": "https://jobs.lever.co/acme/1", "workplaceType": "onsite",
         "createdAt": 1764547200000, "descriptionPlain": "Ops"}
    j = normalize("lever", "Acme", "acme", p)
    assert j.remote is False                     # explicit flag beats "Remote" in the title
    assert j.posted == "2025-12-01"


def test_ashby_secondary_locations():
    p = {"title": "CSM", "location": "Toronto",
         "secondaryLocations": [{"location": "Vancouver"}],
         "jobUrl": "https://jobs.ashbyhq.com/acme/1", "isRemote": True,
         "publishedAt": "2026-12-01T00:00:00Z", "descriptionPlain": "x"}
    j = normalize("ashby", "Acme", "acme", p)
    assert j.location == "Toronto, Vancouver"
    assert j.remote is True


def test_workable_builds_url_from_shortcode():
    p = {"title": "Analyst", "shortcode": "ABC123",
         "location": {"city": "Ottawa", "region": "ON", "country": "Canada"},
         "remote": False, "published_on": "2026-12-02"}
    j = normalize("workable", "Acme", "acme", p)
    assert j.url == "https://apply.workable.com/acme/j/ABC123/"
    assert j.location == "Ottawa, ON, Canada"


def test_smartrecruiters_and_bamboohr():
    sr = normalize("smartrecruiters", "Acme", "Acme",
                   {"name": "Ops Lead", "id": "9", "location": {"city": "Ottawa", "remote": True}})
    assert sr.url.endswith("/Acme/9") and sr.remote is True
    bb = normalize("bamboohr", "Acme", "acme",
                   {"jobOpeningName": "Credit Analyst", "id": 14, "isRemote": True,
                    "location": {"city": "Vancouver", "state": "BC"}})
    assert bb.url == "https://acme.bamboohr.com/careers/14" and bb.remote is True


def test_slug_variants_skip_bare_first_word():
    v = slug_variants("Acme Data Systems")
    assert "acmedatasystems" in v and "acme-data-systems" in v
    assert "acmedata" in v                       # generic last word dropped
    assert "acme" not in v                       # too likely to be someone else


def test_store_tracks_new_and_repeat():
    conn = store.connect(":memory:")
    j = normalize("ashby", "Acme", "acme",
                  {"title": "CSM", "jobUrl": "https://x/1", "isRemote": True, "descriptionPlain": "a"})
    assert store.save(conn, [j], today="2026-12-01") == 1
    assert store.save(conn, [j], today="2026-12-02") == 0
    row = conn.execute("SELECT first_seen, last_seen, times_seen FROM jobs").fetchone()
    assert tuple(row) == ("2026-12-01", "2026-12-02", 2)
    assert isinstance(conn, sqlite3.Connection)
