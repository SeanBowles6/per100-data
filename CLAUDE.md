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
- `stats.nba.com` (nba_api stats endpoints) blocks cloud/CI IPs, including GitHub
  Actions and cloud dev sessions. Some stats endpoints are no longer served at all
  (e.g. PlayByPlay, BoxScore*V2). Do not depend on them.
- `cdn.nba.com` live endpoints (scoreboard, boxscore, playbyplay, odds) work from anywhere.
- Official injury reports (`nbainjuries`) start in 2021-22 → analysis window is
  2021-22 through the current season (2026-27).
- Injury counts exclude rest, illness, personal and suspension absences.
- Cron schedules are UTC; the owner is in US Eastern time.
- Per100 palette: `#ecc8af`, `#e7ad99`, `#ce796b`.

## Layout (from Phase 1)
`ingest/` → `transform/` → `analysis/` → `outputs/` (JSON for the site), `data/` (Parquet), `tests/`.
