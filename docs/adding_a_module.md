# Adding a module

Per100 modules all have the same shape. This NBA module is the first; this note shows how
a second one, **NFL short weeks** (Thursday games after a Sunday, using
[nflverse](https://github.com/nflverse/nflverse-data) data), would copy it.

## The pattern

| Stage | NBA module (this repo) | What it guarantees |
|---|---|---|
| **Ingest** | `ingest/`: CDN box scores, schedule, injury PDFs → `data/<table>/<season>.parquet` | Raw facts only, one file per season, source errors fixed in `ingest/static/corrections.csv` |
| **Transform** | `transform/features.py`: rest, travel, time zones, altitude per team-game | Deterministic `ORDER BY`, so past seasons rebuild byte-identical |
| **Analyze** | `analysis/`: one script per question → `analysis/results/*.json` + figures | Fit on early seasons, test on a held-out season; nulls reported |
| **Publish** | `publish/outputs.py` → `outputs/*.json` (documented in `json_format.md`) | A small, versioned JSON contract (`schema_version`) the site reads |
| **Site page** | `site/` page + Pages workflow; Per100 on Vercel reads `outputs/` | The site never touches raw data |
| **Automate** | `pipeline/daily.py` + `daily.yml`; tests gate every commit | Daily commits touch only the current season |

Keep these rules. They are what make a module cheap to run and easy to trust:

1. **Free, keyless sources only.** If a source needs a key or blocks CI runners, it can't
   be used (as `stats.nba.com` couldn't here).
2. **Partition by season and sort deterministically.** Otherwise every daily commit
   rewrites history and the repo grows without limit.
3. **Decide the questions and the held-out season before fitting.**
4. **Every published number traces to a results JSON**, and the JSON format is documented.
5. **Tests gate the data commit**, including data-quality checks (row counts, unique keys,
   no impossible values).

## Example: NFL short weeks

**Questions.** Does a Thursday game after a Sunday cost points of margin, after team
quality? Is the effect larger for the road team? Do short weeks go with more new injury
designations?

| Stage | NFL version |
|---|---|
| Ingest | nflverse release files (schedules, weekly injuries, rosters) → `data/nfl_games/<season>.parquet`, `data/nfl_injuries/<season>.parquet`. They are already tidy, so ingest is a download, a schema check and a corrections file. |
| Transform | Days of rest per team-game (nflverse schedules include rest days already: check against kickoff dates), short week flag (≤ 4 days), travel between stadiums, time zones, bye-week return, international games (London, Munich, etc. — use the game's actual venue, as here). |
| Analyze | The Q2 model unchanged in form: `margin ~ rating_diff + neutral_site + short_week_diff + travel_diff + tz_diff`. ~272 games a season is far fewer than the NBA's 1,230, so pool more seasons and expect wider intervals. |
| Publish | `outputs/nfl/week.json` (this week's games with each team's rest), `outputs/nfl/teams/<TEAM>.json`, `outputs/nfl/findings.json`. Same `meta.json` freshness fields. |
| Site | A "This week" board reusing the NBA board's card layout. |
| Automate | Weekly in season: Tuesday morning for results, Thursday for the injury report. Cron in UTC as here. |

### Things to check first (a short Phase 0, as this repo did)

- **Network:** nflverse files are GitHub release assets, served from `github.com` and
  redirected to `objects.githubusercontent.com`. GitHub Actions reaches both; a cloud
  dev session may need those hosts allowed.
- **Licensing and attribution:** read each nflverse dataset's license and credit it in
  the README, as this repo credits its sources.
- **Injury definitions:** NFL reports use Out / Doubtful / Questionable and practice
  participation. Decide what a "new injury" is before looking at results.
- **Layout choice:** either a new repo built from this one (simplest, one module per repo),
  or `ingest/nfl/`, `transform/nfl/` and so on in this one. A separate repo keeps each
  module's workflows, tests and data size independent.

### Effort estimate

Ingest is the smallest part (the data is already tidy). Most of the work is the
transform, the questions, and the held-out validation, as it was here.
