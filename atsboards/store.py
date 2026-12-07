"""Keep postings in SQLite so repeat runs show what is new and what has closed."""
from __future__ import annotations

import sqlite3
from datetime import date

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    url          TEXT PRIMARY KEY,
    provider     TEXT NOT NULL,
    company      TEXT NOT NULL,
    title        TEXT NOT NULL,
    location     TEXT,
    remote       INTEGER NOT NULL DEFAULT 0,
    posted       TEXT,
    description  TEXT,
    first_seen   TEXT NOT NULL,
    last_seen    TEXT NOT NULL,
    times_seen   INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS jobs_company ON jobs(company);
CREATE INDEX IF NOT EXISTS jobs_last_seen ON jobs(last_seen);
"""

UPSERT = """
INSERT INTO jobs (url, provider, company, title, location, remote, posted,
                  description, first_seen, last_seen)
VALUES (:url, :provider, :company, :title, :location, :remote, :posted,
        :description, :today, :today)
ON CONFLICT(url) DO UPDATE SET
    title       = excluded.title,
    location    = excluded.location,
    remote      = excluded.remote,
    description = CASE WHEN length(excluded.description) > length(jobs.description)
                       THEN excluded.description ELSE jobs.description END,
    last_seen   = excluded.last_seen,
    times_seen  = jobs.times_seen + 1
"""


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def save(conn: sqlite3.Connection, jobs, today: str | None = None) -> int:
    """Upsert jobs. Returns how many were new."""
    today = today or date.today().isoformat()
    before = conn.execute("SELECT count(*) FROM jobs").fetchone()[0]
    rows = [{**j.to_dict(), "remote": int(j.remote), "today": today} for j in jobs if j.url]
    conn.executemany(UPSERT, rows)
    conn.commit()
    return conn.execute("SELECT count(*) FROM jobs").fetchone()[0] - before


def closed_since(conn: sqlite3.Connection, company: str, today: str) -> list[sqlite3.Row]:
    """Postings for a company that did not appear in today's run."""
    return conn.execute(
        "SELECT title, url, last_seen FROM jobs WHERE company = ? AND last_seen < ? "
        "ORDER BY last_seen DESC", (company, today)).fetchall()


# Example report: open roles per company, with how many are remote.
SUMMARY_SQL = """
SELECT company,
       count(*)                                   AS open_roles,
       sum(remote)                                AS remote_roles,
       round(100.0 * sum(remote) / count(*), 0)   AS pct_remote,
       min(first_seen)                            AS tracked_since
FROM jobs
WHERE last_seen = (SELECT max(last_seen) FROM jobs)
GROUP BY company
ORDER BY open_roles DESC
"""


def summary(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(SUMMARY_SQL).fetchall()
