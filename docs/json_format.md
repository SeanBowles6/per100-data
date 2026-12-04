# Site JSON format (`outputs/`)

The files the Per100 site reads. They are built by `python -m publish.outputs` on every
scheduled run (see [automation.md](automation.md)) and checked by `tests/test_outputs.py`
before each commit.

| File | Size | Changes | Use |
|---|---|---|---|
| `meta.json` | < 1 KB | every run | freshness, warnings |
| `tonight.json` | 2–15 KB | every run | tonight's fatigue board |
| `teams.json` | ~8 KB | morning | team list / league table |
| `teams/<TRI>.json` | ~35 KB (4 KB gzipped) | morning | team page: fatigue timeline, travel map |
| `findings.json` | ~1 KB | when the analysis is re-run | findings page headline numbers |

## Conventions

- **Versioning.** Every file has `schema_version` (currently 1). A breaking change
  increases it.
- **Times.**
  - Dates are `YYYY-MM-DD`, using the NBA's game date, which is the Eastern date.
  - `tipoff_utc` is ISO 8601 in UTC (`2026-12-05T00:00:00Z`).
  - `*_et` fields are naive Eastern times, e.g. `2026-12-04T15:30:00` is 3:30 p.m. ET.
- **Numbers** are rounded to 2 decimals. Missing values are `null`. For example, a
  team's season opener has no `days_rest` or `travel_miles`.
- **Fatigue fields.**
  - `fatigue_points` (≤ 0) is the expected effect of the schedule on the team's final
    margin, in points.
  - `fatigue_index` (0–100) rescales that: 100 = 4.06 points, a back-to-back plus a 3rd
    game in 4 nights plus 3 time zones. A plain back-to-back is 68.
  - Weights and validation are in [fatigue_index.md](fatigue_index.md).
- **Team codes** are NBA tricodes (`ATL`, `BOS`, …). `team_id` is the NBA team id.

## meta.json

```json
{"schema_version":1,"generated_at_utc":"2026-12-04T20:40:01+00:00","run":"morning",
 "season":"2026-27","board_date":"2026-12-04","games_through":"2026-12-03",
 "injury_report_et":"2026-12-04T15:30:00","games_tonight":2,"warnings":["..."]}
```

| field | meaning |
|---|---|
| `run` | `morning`, `afternoon`, `manual` or `backfill` |
| `board_date` | the date `tonight.json` describes (Eastern) |
| `games_through` | date of the latest final game in the data |
| `injury_report_et` | timestamp of the injury report used, or null |
| `warnings` | human-readable notes, e.g. an unknown arena or a postponed game. Show them on an admin view, not to readers. |

To check freshness, compare `generated_at_utc` with now. The morning run should have
updated it by about 8 a.m. ET on game days.

## tonight.json

```json
{"schema_version":1,"date":"2026-12-04","injury_report_et":"2026-12-04T15:30:00",
 "games":[{
   "game_id":"0022601202","tipoff_utc":"2026-12-05T00:00:00Z",
   "arena":"State Farm Arena","city":"Atlanta","neutral_site":false,"venue_assumed":false,
   "rest_edge_points":0.35,
   "home":{TEAM}, "away":{TEAM}}]}
```

`rest_edge_points` = home `fatigue_points` − away `fatigue_points`. A positive value
means the home team is the more rested side, by that many expected points.

`TEAM`:

| field | meaning |
|---|---|
| `team_id`, `team`, `name` | ids and display name ("Atlanta Hawks") |
| `fatigue_index`, `fatigue_points` | see Conventions |
| `breakdown` | list of `{factor, points}` for each cost that applies, e.g. `{"factor":"Back-to-back","points":-2.77}`. The points add up to `fatigue_points`. |
| `days_rest` | full days off before tonight (0 = back-to-back) |
| `b2b`, `b2b_type` | back-to-back flag; type `home-home`, `home-road`, `road-home`, `road-road` |
| `three_in_four` | tonight is the 3rd game in 4 nights |
| `road_streak` | consecutive road games including tonight (0 at home) |
| `travel_miles` | straight-line miles from the previous game's arena |
| `tz_change_h` | time zones crossed since the last game (+ east, − west) |
| `altitude_change_ft` | arena elevation change since the last game |
| `injuries` | `{player, status, category, reason}` for Out / Doubtful / Questionable on the latest report. `player` is "Last, First" as printed by the NBA. `category`: `injury`, `illness`, `rest`, `personal`, `suspension`, `reconditioning`, `not_with_team`, `covid`, `other`. Two-way G League assignments are left out. |
| `workload` | the team's top 5 players by minutes per game who aren't ruled Out: `{player, min_last_7d, usual_week_min, games_last_7d}`. `usual_week_min` = season minutes per game × 3. **Descriptive only:** it did not predict injuries out of sample (see fatigue_index.md), so it must not be labelled as injury risk. |

## teams.json

```json
{"schema_version":1,"season":"2026-27","teams":[
 {"team_id":1610612737,"team":"ATL","name":"Atlanta Hawks","games_played":21,"games_left":60,
  "b2b_played":4,"b2b_left":11,"miles_so_far":9245,"miles_left":26890,
  "avg_fatigue_index_so_far":20.36,"avg_fatigue_index_left":19.96,"record_on_b2b":"2-2"}]}
```

`record_on_b2b` is the team's win-loss record in games played on 0 days' rest.

## teams/<TRI>.json

```json
{"schema_version":1,"season":"2026-27","team_id":1610612737,"team":"ATL","name":"Atlanta Hawks",
 "summary":{...same fields as teams.json...},"record_on_b2b":"2-2",
 "games":[{"game_id":"0022600085","date":"2026-10-21","tipoff_utc":"2026-10-21T23:00:00Z",
           "status":"final","opp":"ORL","home":false,"at_home":false,
           "arena":"Kia Center","city":"Orlando","lat":28.54,"lon":-81.38,"venue_assumed":false,
           "result":"W","pts":132,"opp_pts":125,
           "days_rest":null,"b2b":null,"three_in_four":false,"travel_miles":null,
           "tz_change_h":null,"altitude_change_ft":null,"fatigue_index":0.0,"fatigue_points":0.0}]}
```

- `games` lists every regular-season and Cup game this season in tip-off order: played
  games (`status: "final"`, with result) first, then upcoming games (`"upcoming"`, with
  result fields null and fatigue *projected* from the schedule).
- `home` is the NBA's listed home team. `at_home` additionally requires the arena to be
  within 100 miles of the team's usual arena, so it is false at neutral sites.
- **Travel map:** draw a line through `lat`/`lon` in order.
- **`venue_assumed: true`:** the NBA scheduled an arena we have never seen, so the home
  team's arena coordinates are used until the game is played.

## findings.json

The headline numbers from the analysis, with 95% confidence intervals. Ids:

- `b2b_margin` (points)
- `rest_edge` (percentage points)
- `b2b_injury_rr` (risk ratio)

It also includes the index weights, the out-of-sample calibration slope and the sample
counts. The values come from `analysis/results/*.json`.

## Fetching from the site

The files are plain static JSON, published in two places:

| Source | URL pattern | Notes |
|---|---|---|
| raw.githubusercontent | `https://raw.githubusercontent.com/SeanBowles6/per100-data/main/outputs/<file>` | Sends `Access-Control-Allow-Origin: *`; cached for 5 minutes (`max-age=300`). |
| GitHub Pages | `https://seanbowles6.github.io/per100-data/data/<file>` | Redeployed after every daily run (`.github/workflows/pages.yml`). |

Either works from a browser on another domain, so the Per100 site on Vercel can fetch them
client-side, or fetch them server-side at build or request time and cache them
(e.g. `fetch(url, { next: { revalidate: 300 } })` in Next.js). Read `meta.json` first:
check `schema_version`, and use `generated_at_utc` to show how fresh the data is.

### Claude artifacts (Phase 6 test)

A Claude artifact **cannot** load this data live. The artifact sandbox allows scripts only
from a short list of CDNs and silently blocks `fetch` to any other host, including
raw.githubusercontent.com and github.io. A test artifact that tries raw.githubusercontent,
GitHub Pages and jsDelivr reports what the browser returns for each.

While Per100 is still an artifact, the options are:

1. **Embed a snapshot.** Paste the current `tonight.json` / `findings.json` into the artifact.
   It is simple and always works, but goes stale until it is republished.
2. **Move to Vercel** (the plan). It fetches from raw.githubusercontent or Pages, as above.
