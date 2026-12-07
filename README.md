# ats-boards

Pull job postings straight from company careers pages, in one consistent format.

Most companies don't build their own careers page. They use an applicant tracking system (ATS) such as Greenhouse, Lever or Ashby, and each one serves the page from a public JSON API. Job boards like Indeed and LinkedIn miss a lot of these postings, or show them days late. This tool goes to the source.

Each provider returns a different shape, with different field names, date formats and ways of saying "remote". `ats-boards` maps all of them onto one record:

```
provider, company, title, location, remote, posted, url, description
```

## Supported providers

| Provider | Endpoint | Notes |
|---|---|---|
| Greenhouse | `boards-api.greenhouse.io/v1/boards/{slug}/jobs` | Descriptions arrive HTML-escaped, so they are decoded before tags are stripped |
| Lever | `api.lever.co/v0/postings/{slug}` | Dates are epoch milliseconds. `workplaceType` is trusted over the title text |
| Ashby | `api.ashbyhq.com/posting-api/job-board/{slug}` | Secondary locations are merged into one location string |
| Workable | `apply.workable.com/api/v3/accounts/{slug}/jobs` | **POST only.** A GET returns 404, which looks exactly like "no board" |
| SmartRecruiters | `api.smartrecruiters.com/v1/companies/{slug}/postings` | List has titles only, so descriptions need one request per posting |
| Recruitee | `{slug}.recruitee.com/api/offers/` | |
| Rippling | `api.rippling.com/platform/api/ats/v1/board/{slug}/jobs` | Titles only in the list, details per posting |
| BambooHR | `{slug}.bamboohr.com/careers/list` | Unknown slugs return the BambooHR marketing page **with HTTP 200**, so the status code proves nothing. A failed JSON parse is the real "not found" |

## Usage

```
pip install -e .

# One company's postings, remote only, matching a keyword
python -m atsboards fetch greenhouse stripe --remote --keyword "support|success"

# Same, as JSON
python -m atsboards fetch ashby notion --json > notion.json

# Which ATS does a company use?
python -m atsboards discover "Notion" "Palantir"

# Poll a list of boards and keep history in SQLite
python -m atsboards fetch-all boards.example.yaml --db jobs.db
python -m atsboards summary --db jobs.db
```

Example `summary` output:

```
COMPANY                       OPEN  REMOTE    %  TRACKED SINCE
Stripe                         745     116  16%  2026-12-07
Palantir                       302       1   0%  2026-12-07
Notion                         173     106  61%  2026-12-07
```

## Things that went wrong, and what the code does about them

**Throttling looks like a missing board.** Workable in particular answers 429 quickly. A single 429 is indistinguishable from "this company has no board" unless you retry, so requests back off and honour `Retry-After` before giving up.

**A 200 does not mean you found the right company.** `discover` tries the slug forms providers actually use (`acmedata`, `acme-data`, `AcmeData`) across every provider. Short generic slugs nearly always belong to someone else. In testing, a bare first word matched a physio clinic, a medical research firm and a jet fuel plant, so that variant is never tried. Every hit is printed with the board's own name and a sample title so a person can confirm it. In the example above, `Palantir` on SmartRecruiters has 10 postings that may well be a different company.

**History matters more than a snapshot.** Saved postings keep `first_seen`, `last_seen` and `times_seen`. That shows what is new since the last run and which roles have quietly closed, and the description is only replaced when a longer one arrives, so a titles-only run never wipes out a full description.

## Tests

```
pip install pytest
pytest
```

The tests run offline against trimmed copies of each provider's response shape.

## Not supported, and why

- **Workday:** the public endpoint needs the tenant and the site path, not just a slug.
- **Teamtailor, JazzHR:** the public API needs a key.
- **Personio:** XML, not JSON.
- **iCIMS, Jobvite:** no stable unauthenticated JSON endpoint found.

## License

MIT
