# Known source-data issues

Every problem found in the public sources, what was done about it, and how it is
guarded. The pattern: fix only what can be checked against a second source, document
everything, and keep a test that fails if a *new* problem of the same kind appears.

| # | Source | Issue | Handling | Guard |
|---|---|---|---|---|
| 1 | CDN box score `0022301104` (DET @ ATL, 2024-04-03) | File stuck at "pregame", 0-0 | Rebuilt from play-by-play (`ingest/pbp_repair.py`), a method that reproduces real box scores exactly on test games | `tests/test_pbp_repair.py`; game counts per season |
| 2 | CDN box scores `0022100124`, `0022500093` | One player's minutes wrong (Joe Harris 28.4 vs 33.4; Kevin Durant 28.1 vs 36.8) | Corrected from play-by-play in `ingest/static/corrections.csv` | minutes-sum test |
| 3 | CDN box score `0022400061` (BOS) | Player minutes total 244.3; play-by-play agrees, so the true split is unknown | Left as is, listed in `corrections.csv` with no fix | minutes-sum test accepts only this listed row |
| 4 | CDN box scores 2026-10-20 → 2026-11-11 | Inactive players are not listed at all (normally 4-5 per team) | Analysis does not depend on inactive lists: an injury's "next game" is the **team's** next game, and consecutive-games streaks count against the team schedule | `test_box_scores_list_inactive_players` with the range in `ingest/static/known_gaps.csv` |
| 5 | Injury report 2023-05-02 5 p.m. | `nbainjuries` expects the old layout until 5:30 p.m.; this file already uses the new one | That day falls back to the 4 p.m. report | parse fallback logs a warning |
| 6 | Injury report PDFs | A few dozen rows where the PDF parser merged two lines of reason text | Categorized by keyword; too rare to affect rates | — |
| 7 | Injury report reason format | 2026-27 writes "Left Ankle Sprain" instead of "Left Ankle; Sprain" | Body-part extraction works on both | `tests/test_injury_events.py` |
| 8 | `nbainjuries` downloads | Hard-coded Chrome User-Agent gets intermittent 403s from Akamai | PDFs downloaded once with our own session, parsed in the library's local mode | — |

Issue 4 was caught in Phase 3: the 2026-27 new-injury rate came out at about half that of
other seasons. Tracing the missing events showed that 61% of injured players were absent from
that day's box score.
