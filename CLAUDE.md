# CLAUDE.md — per100-data

**Read `PLAN.md` first.** It holds the phases, checkboxes and progress log. When you
finish a step, tick its checkbox and add a one-line entry to the progress log (newest first).

## Working rules
- One phase at a time. At the end of a phase: summarize what was built, what was found,
  and any decision needed, then **wait for the owner's approval** before the next phase.
- Commit after each meaningful step with a clear message.
- If something in the plan is impossible or wrong, stop and explain it with options.
  Do not quietly work around it.

## Constraints
- Everything free: GitHub, GitHub Actions, GitHub Pages, free public data only.
- Nothing stored on the owner's computer. Data lives in the repo (`data/*.parquet`).
- No API keys in code (none should be needed).
- Python 3.11+, DuckDB, Parquet, pytest.
- Portfolio project: clean code, clear docs, honest methodology.

## Key facts
- History comes from the cdn.nba.com box-score archive by enumerating game IDs
  (see docs/phase0_feasibility.md). CDN requests must use nba_api's headers
  (`NBALiveHTTP.headers`); Akamai 403s a Chrome UA from python-requests.
- Use the venue in each box score for travel (Cup games in Las Vegas, international games).
- The cloud session uses the `per100-data` environment (allows cdn.nba.com,
  stats.nba.com, ak-static.cms.nba.com).
- `stats.nba.com` (nba_api stats endpoints) blocks cloud/CI IPs, including GitHub
  Actions and cloud dev sessions. Some stats endpoints are no longer served at all
  (e.g. PlayByPlay, BoxScore*V2). Do not depend on them.
- `cdn.nba.com` live endpoints (scoreboard, boxscore, playbyplay, odds) work from anywhere.
- Official injury reports (`nbainjuries`) start in 2021-22 → analysis window is
  2021-22 through the current season (2026-27).
- Injury counts exclude rest, illness, personal and suspension absences.
- Cron schedules are UTC; the owner is in US Eastern time.
- Per100 palette: `#ecc8af`, `#e7ad99`, `#ce796b`.

## Layout
`ingest/` → `transform/` → `analysis/` → `publish/` → `outputs/` (JSON for the site), `data/` (Parquet), `tests/`.
- Preview site: `site/` (static HTML/JS), built by `publish/site.py` into `_site/`, deployed by `.github/workflows/pages.yml`.
- Daily runs: `pipeline/daily.py` via `.github/workflows/daily.yml` (docs/automation.md). JSON format: docs/json_format.md.
- Every table is one Parquet file per season; rebuilds must be byte-identical for past seasons
  (deterministic ORDER BY), so daily commits only touch the current season.
- Tables: see docs/data_dictionary.md. Query them with `transform.db.connect()` (DuckDB views).
- `python -m pytest -q` runs unit tests and data-quality checks; keep it green.
- Source-data errors go in `ingest/static/corrections.csv` with a note, never silent fixes.
- Injury PDFs: download with our session (no `Host` header), parse with nbainjuries local mode.
