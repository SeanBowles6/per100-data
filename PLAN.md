# per100-data — Module 1: NBA Rest, Travel & Injury

The data pipeline for **Per100**. This module asks: *do rest, travel and schedule
density change injury risk and game results in the NBA?*

**Constraints:** everything free (GitHub, GitHub Actions, GitHub Pages, free public
data). Nothing stored on the owner's computer. Portfolio project: code quality,
documentation and honest methodology matter as much as the results.

**Analysis window:** 2021-22 through the current 2026-27 season (the official NBA
injury reports in `nbainjuries` start in 2021-22).

**Stack:** Python 3.11+, DuckDB, Parquet, pytest, GitHub Actions.

---

## Phase 0 — Feasibility test

- [x] GitHub Actions workflow (`workflow_dispatch`) that tries each source and logs pass/fail
  - [x] cdn.nba.com scoreboard (current day)
  - [x] cdn.nba.com box score, current season
  - [x] cdn.nba.com box score, past season (2021-22)
  - [x] season schedule (static schedule file on the CDN, if available)
  - [x] injury report via `nbainjuries`
  - [x] one stats.nba.com call (expected to fail)
- [x] Run the same probe from the cloud dev session
- [x] Report results and recommend how to get pre-current-season history
- [x] If history needs a residential IP: stop and present options (e.g. one-time local backfill script that pushes to GitHub and deletes local files)

## Phase 1 — Data foundation

Decisions (approved 2026-12-04): venues come from each box score (not one arena per
team); all games played (play-in, playoffs, Cup final) count toward fatigue, but the
analysis uses regular-season games; history keeps one injury snapshot per game day
(report nearest 5 p.m. ET), live runs keep every report they fetch.

- [x] Backfill 2021-22 → 2025-26 by enumerating game IDs on the CDN box-score archive; current season from the CDN schedule
- [x] Folders: `ingest/`, `transform/`, `analysis/`, `outputs/`, `tests/`, `data/` (Parquet)
- [x] Table `games` (6,927 games through 2026-12-03)
- [x] Table `team_games` (one row per team per game)
- [x] Table `player_games` (minutes and basic stats; 236,535 rows incl. DNPs)
- [x] Table `injury_snapshots` (report timestamp, player, team, status, reason; 1,101 daily reports, none missing)
- [x] Table `venues` (48 arena IDs / 41 buildings) — keyed by the arena in each box score so neutral sites get correct travel; checked against OSM + terrain model (docs/venue_verification.md)
- [x] Table `schedule` (current season incl. future games, for Phase 5)
- [x] Data-quality tests: expected row counts, no duplicate games, valid IDs, scores/minutes add up, venue time zones, injury coverage (46 tests)
- [x] Repair path for broken source data: PBP rebuild (1 game) + documented corrections (ingest/static/corrections.csv)
- [x] Workflows: `tests.yml` on every push; `backfill.yml` (manual) rebuilds seasons in Actions and commits data
- [x] docs/data_dictionary.md

Carried to Phase 3: link injury-report names to player IDs (97.9% match on exact
name within a season).

## Phase 2 — Fatigue features (per team game)

- [x] Days of rest, back-to-back (with b2b type), road back-to-back, 3-in-4, 4-in-6
- [x] Travel miles since last game (haversine between arenas; assumes direct travel)
- [x] Time zones crossed and direction (east/west), measured at tip-off so DST switches are not counted as travel
- [x] Altitude change; consecutive road games (home = NBA home team AND within 100 mi of usual arena)
- [x] Per player: minutes and games in the last 7 days, consecutive games played
- [x] Unit tests for every feature (hand-built schedules with known answers; 9 tests)
- [x] Data-quality checks on features (row counts, ranges, plausible b2b counts and travel per team-season)
- [x] `transform/features.py` → `data/team_game_features/`, `data/player_game_features/` (one file per season); added to backfill workflow

## Phase 3 — Analysis (scripts/notebooks with charts)

Decisions (approved 2026-12-04):
- New injury = player played in game G, then on the next injury report is listed Out
  or Doubtful with an injury reason, with no listing for the same body part in the
  previous 14 days. The injury is credited to game G's fatigue.
- "Injury Management" listings **count** as injuries.
- Excluded from injury counts: rest, illness, personal, suspension, G League / two-way,
  COVID "Health and Safety Protocols", "Not With Team".
- High-fatigue groups for rate comparisons: road back-to-back, any back-to-back, 3-in-4,
  and player minutes in the last 7 days in the top 10%. Regressions use continuous features.
- Q2 team quality = season-to-date point differential before the game, blended with last
  season's early in the year (no future information).

- [x] Injury definition: new injury absences only; exclude rest, illness, personal, suspension
- [x] Q1: Is the rate of new injuries higher in high-fatigue games? (player-game level)
- [x] Q2: Does fatigue affect point margin after controlling for team quality?
- [x] Q3: How often does the rested team win in rest-mismatch games?
- [x] Methods: rates with confidence intervals first, then logistic/linear regression
- [x] Frame against the NBA load-management report (no effect found) and Teramoto et al. — both checked against the original (NBA.com article; Teramoto abstract). The "3.5x" figure is not in the Teramoto abstract and is not used.
- [x] Honest limitations: small samples, teams resting players (selection), injury-reporting changes, correlation ≠ causation

## Phase 4 — Fatigue index

Decisions (approved 2026-12-04): the 0–100 index targets game margin; injury risk is a
separate player workload flag (minutes in the last 7 days relative to role).

- [x] 0–100 score with weights taken from Phase 3 models (explainable) — `analysis/fatigue_index.py`, `transform/fatigue_index.py`, docs/fatigue_index.md
- [x] Out-of-sample validation: fit on 2021-22 → 2024-25, test on 2025-26 (plus leave-one-season-out stability check)

## Phase 5 — Automation (cron is UTC; owner is US Eastern)

Decisions (approved 2026-12-04): show the team index with its points breakdown as context;
show player workload as plain minutes vs the usual week, with no injury-risk label.

- [x] Morning run: last night's results → update features → tonight's fatigue board (`pipeline/daily.py`, `.github/workflows/daily.yml`)
- [x] Afternoon run (~2 p.m. ET): injury report refresh
- [x] Data checks on every run; failures fail the run (GitHub emails the owner)
- [x] Small JSON files in `outputs/` for the site (docs/json_format.md)
- [x] Document DST handling (ET = UTC-5 in winter, UTC-4 in summer) (docs/automation.md)

## Phase 6 — Display

- [x] GitHub Pages preview: tonight's fatigue board, team page (fatigue timeline + travel map), findings, methodology
- [x] Per100 palette: `#ecc8af`, `#e7ad99`, `#ce796b`
- [x] Test whether a Claude artifact can fetch JSON from raw.githubusercontent / Pages URLs; report back
- [x] Document the JSON format for Per100 on Vercel

## Phase 7 — Portfolio packaging

- [x] README: question, architecture diagram, key findings, how to run, data sources & attribution
- [x] 2–3 resume bullets with real numbers
- [x] Note on how future modules (e.g. NFL short weeks via nflverse) copy the pattern: ingest → transform → analyze → JSON outputs → site page

---

## Progress log

_Newest first. One or two lines per finished step._

- 2026-12-04 — Phase 7 done (awaiting approval). README with architecture diagram, findings, run guide and attribution; docs/adding_a_module.md (NFL short weeks via nflverse); resume bullets given in chat. findings.md now states that the minutes→injury signal failed out of sample.
- 2026-12-04 — Phase 6 approved, PR #4 merged, Pages deployed. Starting Phase 7.
- 2026-12-04 — Phase 6 done (awaiting approval). Static Pages site (board, team pages with fatigue strip and Leaflet travel map, findings and methodology rendered from docs/), Pages workflow chained to the daily run. Artifacts can't fetch the JSON (sandbox blocks other hosts); Vercel can (raw.githubusercontent sends CORS *). Documented in docs/json_format.md.
- 2026-12-04 — Phase 5 approved, PR #3 merged. Starting Phase 6.
- 2026-12-04 — Phase 5 done (awaiting approval). Daily morning/afternoon workflow, tested on GitHub Actions (32 s run; past-season files byte-identical on the runner). Site JSON in outputs/. Found and fixed a bogus player id in a 2025-26 box score (corrections.csv) and two sources of non-deterministic output. 126 tests pass.
- 2026-12-04 — Phase 4 approved, PR #2 merged. Starting Phase 5.
- 2026-12-04 — Phase 4 done (awaiting approval). Team index: back-to-back −2.77, 3-in-4 −0.38, tz −0.30/zone, altitude −0.35/1,000 ft; 2025-26 calibration slope 0.63 (0.07–1.19), 0.87–1.16 in other held-out seasons. Player workload flag did not validate on 2025-26 (OR 1.00/10 min, AUC 0.50). 115 tests pass.
- 2026-12-04 — Phase 3 approved. Citations verified: the NBA report matches; Teramoto's abstract finds back-to-backs alone not significant and has no 3.5x figure. findings.md updated. Starting Phase 4.
- 2026-12-04 — Phase 3 done (awaiting approval). Q1: no schedule effect on new injuries once report timing and role are controlled; +4.8% odds per extra 10 min in the last 7 days. Q2: back-to-back costs 2.47 points. Q3: rested team +7.1 pts above expected win %. Citations not yet verified (PubMed not reachable). Docs: findings.md, methodology.md.
- 2026-12-04 — Phase 2 approved, PR #1 merged. Starting Phase 3.
- 2026-12-04 — Phase 2 done (awaiting approval). 13,854 team-game and 236,535 player-game feature rows; ~14.5 back-to-backs and ~43k miles per team-season, matching published figures. 64/64 tests pass.
- 2026-12-04 — Phase 1 approved. Phase 3 injury definitions decided (see Phase 3). Starting Phase 2.
- 2026-12-04 — Phase 1 done (awaiting approval). Backfill run from the cloud session (same CDN access as Actions). Found and fixed: 1 stale box score (rebuilt from PBP), 2 wrong player-minute values, nbainjuries layout switch on 2023-05-02, Akamai 403s on nbainjuries' Chrome UA, Mexico City arena coordinates. 46/46 tests pass.
- 2026-12-04 — Phase 0 approved with all four recommendations (venue table, all games count for fatigue, one injury snapshot per game day for history, PR to main). Starting Phase 1.
- 2026-12-04 — Phase 0 done (awaiting approval). All sources pass from GitHub Actions and the cloud session except stats.nba.com (expected). History = enumerate game IDs on the CDN box-score archive; no residential IP needed. See docs/phase0_feasibility.md.
- 2026-12-04 — Wrote PLAN.md and CLAUDE.md. Starting Phase 0.
