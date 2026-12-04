# Phase 0 — Source feasibility results

Run on 2026-12-04 with `ingest/probe_sources.py`, from two places:

1. **GitHub Actions** (`ubuntu-latest`, workflow run 47234243600)
2. **The cloud dev session** (after allowing `cdn.nba.com`, `stats.nba.com` and
   `ak-static.cms.nba.com` in its network policy)

The results were the same in both places.

| Check | Result | Detail |
|---|---|---|
| cdn.nba.com scoreboard (today) | PASS | 2026-12-03, 3 games |
| cdn.nba.com season schedule (`scheduleLeagueV2.json`) | PASS | 2026-27, 1,296 entries (incl. preseason) |
| cdn.nba.com box score, current season | PASS | `0022600335` MIN@LAC 2026-12-03, 35 players |
| cdn.nba.com box score, 2021-22 | PASS | `0022100001` BKN@MIL 2021-10-19, 33 players |
| Injury report, latest (`nbainjuries`) | PASS | 2026-12-03 7:00 PM ET report, 48 rows |
| stats.nba.com (`LeagueGameLog`) | **FAIL (expected)** | read timeout after 30 s |
| Extra: injury report, 2021-22 | PASS | 2022-01-10 5 PM ET report, 105 rows |
| Extra: CDN play-by-play, 2021-22 | PASS | 603 actions |
| Extra: CDN box score, one game per season 2022-23 → 2025-26 | PASS | all four found |

## Findings

1. **No residential IP is needed.** Every past-season source the plan needs is on
   `cdn.nba.com` or `ak-static.cms.nba.com`, and both answer GitHub Actions.
   The full backfill can run in a GitHub Actions job; nothing touches the owner's computer.

2. **Getting past game lists without stats.nba.com.** The CDN only serves the
   *current* season's schedule file. For past seasons, game IDs follow a fixed
   pattern and can be enumerated; a missing ID returns HTTP 403.
   - Regular season: `002YY0NNNN`, `NNNN` = 0001–1230 (checked: `0022101230` exists, `0022101231` does not)
   - Play-in: `005YY001GG`; playoffs: `004YY00RSG` (round, series, game)
   - NBA Cup final: `006YY00001` (does not count in the standings, but players play in it)
   Each box score contains the game time (UTC and ET), both teams, the arena name
   and city, and per-player minutes and stats, so the box score alone can rebuild `games`,
   `team_games` and `player_games`. Volume is about 1,230 regular-season + ~90 postseason
   requests per season, roughly 7,000 for the whole window. That is a short, polite job.

3. **Game ID order is not date order, and some games are at neutral sites.**
   `0022401230` is the Dec 2024 Cup semifinal in **Las Vegas**. Regular-season games
   also happen in Mexico City, Paris, Berlin and London. Travel must use the
   **venue in each box score**, not the home team's arena (see decision below).

4. **Akamai filters by request headers.** A Chrome User-Agent sent from
   `python-requests` gets `403 Access Denied`, while nba_api's header set (Firefox UA)
   works. All CDN calls reuse `nba_api.live...NBALiveHTTP.headers`. If NBA changes
   this filtering, this is the most likely thing to break, and the data checks will catch it.

5. **Injury reports.** Archive back to 2021-22 confirmed. `nbainjuries` needs Java
   (tabula-py); the workflow installs Temurin 17. The package has no layout settings
   for 2026-27 and falls back to the 2025-26 layout. Today's report parsed correctly,
   but Phase 1 tests must guard against a silent layout change. The report cadence changed in
   Dec 2025 from hourly to every 15 minutes.

6. **Box scores list inactive players** (`status: INACTIVE`, with a not-playing reason).
   That gives a second source to cross-check the injury report.

## Recommendation for history

Backfill 2021-22 → 2025-26 from the CDN box-score archive by enumerating game IDs,
inside a manually triggered GitHub Actions workflow that commits Parquet to `data/`.
The 2026-27 season comes from the live schedule file plus box scores. stats.nba.com
is not used anywhere.
