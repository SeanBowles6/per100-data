# Automation — Phase 5

Two scheduled GitHub Actions runs keep the data and the site JSON current during the
season. Everything runs on GitHub's free runners; nothing runs on the owner's computer.

| | Morning | Afternoon |
|---|---|---|
| When (Eastern) | 6:23 a.m. EST / 7:23 a.m. EDT | 2:07 p.m. all year |
| When (UTC cron) | `23 11 * 1-6,10-12 *` | `7 18 …` and `7 19 …`, one of which skips itself |
| What | last night's box scores, injury history, features, latest injury report, site JSON | latest injury report, site JSON |
| Typical runtime | ~1.5 min (8 s of work, the rest is setup) | ~1 min |

Workflow: `.github/workflows/daily.yml`. Entry point: `python -m pipeline.daily --run morning|afternoon`.
You can start either run by hand from the Actions tab ("Daily refresh" → "Run workflow").

## Time zones and DST

Cron in GitHub Actions is always UTC. Eastern time is UTC−5 in winter (EST) and UTC−4
from the second Sunday in March to the first Sunday in November (EDT).

- **Morning:** one cron at 11:23 UTC. That is 6:23 a.m. in winter and 7:23 a.m. in
  summer. Both times are hours after the last West Coast game ends (about 1:30 a.m. ET),
  so the hour difference doesn't matter.
- **Afternoon:** two crons, at 18:07 and 19:07 UTC. The first step of the job works out
  which UTC hour is 14:xx Eastern *today* and lets only that run continue: 19:07 in
  winter, 18:07 in summer. The other run ends as "skipped" within seconds. The afternoon
  run is therefore always at about 2 p.m. ET, and nobody has to edit the cron at a DST
  change. The check uses the cron that fired, not the clock, so a delayed start doesn't
  change which run proceeds.
- **Off-peak minutes:** the times are at :23 and :07, not :00. GitHub delays runs most
  at the top of the hour, and runs can start 5–30 minutes late anyway.
- **Season only:** the month field `1-6,10-12` keeps the crons to the NBA season.

## What a morning run does

1. **Schedule and box scores** (`ingest/daily.py games`).
   - Refreshes the season schedule from the CDN.
   - Fetches every game that has gone final since the last run.
   - Re-fetches the last 2 stored days, because the NBA sometimes corrects stats
     overnight.
   - Merges into `data/*/2026-27.parquet` by game_id.
2. **Injury history** (`history`). Adds the 5 p.m. ET report for any game day that
   doesn't have one yet, up to 10 days per run, so a missed day catches up.
3. **Features and injury events.** A full rebuild, which takes about 4 seconds. Past
   seasons' files come out byte-identical, so git stores only the current season's
   changes.
4. **Latest injury report** (`latest`). Takes the newest report in the last 8 hours and
   writes `data/injury_latest.parquet`.
5. **Consistency checks.** These *fail the run*:
   - a game the schedule calls final has no stored box score;
   - the CDN schedule is for a different season than the config.
   These only *warn*, in `outputs/meta.json`:
   - a past game still isn't final (postponed?);
   - no injury report was found for a game day;
   - an upcoming game is at an arena we have never seen.
6. **Site JSON** (`publish/outputs.py`). See [json_format.md](json_format.md).

The workflow then runs the **full pytest suite**: 126 unit tests plus data-quality
checks on the data and on the JSON. It commits `data/` and `outputs/` **only if
everything passed**.

## When a run fails

- **A failed run shows red in the Actions tab** and GitHub emails a failure notice. For
  scheduled workflows, the email goes to the person who last changed the workflow's
  cron lines. It is controlled by GitHub → Settings → Notifications → Actions.
- **Nothing is committed** from a failed run, so the site keeps the last good data.
- **The next run tries again.** Most network errors fix themselves. The CDN client
  retries 4 times and injury downloads 3 times before a run fails.

### Common failures and fixes

| Failure | Cause | Fix |
|---|---|---|
| `test_every_game_has_a_venue` | A game was played at an arena we don't know yet, e.g. the Manchester game on 2027-01-17. `meta.json` warns about these weeks ahead. | Add a row to `ingest/static/venues.csv` with the new `arena_id` (the test output shows it), name, city, lat/lon, elevation and timezone, then run `python -m ingest.verify_venues`. Re-run the workflow. |
| `SeasonMismatch` | The CDN moved to the next season. | At the season rollover, update `CURRENT_SEASON` and `SEASONS` in `ingest/common.py`, run the backfill workflow for the finished season, and re-run. |
| `test_player_minutes_sum_to_game_length`, `test_one_id_per_player_name` | An error in an NBA box score. | Check against play-by-play and add a row with a note to `ingest/static/corrections.csv`. Never fix data silently. |
| `final games have no box score stored` | The CDN failed to serve a box score. | Usually temporary: re-run. If a game's box score is stuck before "final", the play-by-play rebuild in `ingest/backfill_games.py` handles it. |

## Repository growth

The data lives in the repo, so every daily commit adds to its history.

- The raw and derived tables are stored one file per season. A morning commit changes
  only the 2026-27 files, about 0.5 MB of Parquet, plus the JSON. The JSON is text, so
  git compresses its changes well.
- Expect roughly 100–150 MB of history per season. That is well within GitHub's free
  limits (repositories should stay under 1–5 GB).
- An afternoon commit usually changes only `data/injury_latest.parquet` and
  `outputs/tonight.json` / `meta.json`, a few KB.

## Things to know about GitHub's scheduler

- Scheduled workflows run only from the **default branch** (main).
- GitHub **pauses schedules in a repository with no activity for 60 days**. The daily
  commits count as activity during the season. Over the summer the crons are idle, so
  GitHub may disable the workflow. Re-enable it in the Actions tab in October, or run
  it once by hand.
- Runs may start late, and under heavy load GitHub occasionally drops a scheduled run.
  The next run catches up, because each run fetches everything that is missing, not
  just "yesterday".

## The preview site (GitHub Pages)

`.github/workflows/pages.yml` builds the site with `python -m publish.site` (standard
library only, no installs) and deploys `_site/` with `actions/deploy-pages`. It runs:

- on a push to `main` that touches `site/`, `outputs/`, `docs/`, `analysis/figures/` or the builder;
- after each successful **Daily refresh** (`workflow_run`), because pushes made with
  `GITHUB_TOKEN` don't start other workflows. It checks out `main` so it picks up the data
  commit the daily run just made;
- by hand (`workflow_dispatch`).

One-time setup: in the repository go to **Settings → Pages → Build and deployment → Source:
GitHub Actions**. To preview locally: `python -m publish.site && python -m http.server -d _site 8000`.

## Running it yourself

```bash
python -m pipeline.daily --run morning
```

```bash
python -m pytest -q
```

Requires Java for the injury PDFs (tabula-py). Each step also runs alone:

```bash
python -m ingest.daily games
```

```bash
python -m publish.outputs --date 2026-12-04
```
