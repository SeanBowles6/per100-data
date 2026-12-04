# Data dictionary

All tables are Parquet files in `data/`, one file per season (`data/<table>/<season>.parquet`)
except the static `data/venues.parquet`. `transform/db.py` exposes each one as a DuckDB view:

```python
from transform.db import connect
con = connect()
con.sql("SELECT season, season_type, count(*) FROM games GROUP BY ALL ORDER BY ALL").show()
```

Seasons are written `2021-22`. `season_type` is `regular`, `playin`, `playoffs` or
`cup_final`. The NBA Cup group and knockout games are part of the regular season. Only the Cup
final is separate, and it does not count in the standings. `game_date` is the
calendar date in US Eastern time, which the NBA uses for its schedule.

## games — one row per completed game
Source: cdn.nba.com box score.

| column | type | notes |
|---|---|---|
| game_id | text | 10-digit NBA ID, e.g. `0022100001` (primary key) |
| season, season_type, game_date | | see above |
| tipoff_utc | text | ISO timestamp |
| home_team_id, away_team_id | int | NBA franchise IDs (1610612737–1610612766) |
| home_team, away_team | text | tricodes, e.g. `BOS` |
| home_pts, away_pts | int | final score |
| periods | int | 4 = regulation, 5+ = overtime |
| arena_id | int | joins to `venues` |
| arena_name, arena_city, arena_timezone | text | as reported in the box score |
| attendance | int | |

## team_games — one row per team per game
Primary key `(game_id, team_id)`. `is_home` marks the home team. That holds at neutral sites too (the NBA still names one team home).

| column | notes |
|---|---|
| team_id, team, opp_team_id, opp_team | |
| pts, opp_pts, margin, win | margin = pts − opp_pts |
| fga, fgm, fg3a, fg3m, fta, ftm, oreb, dreb, ast, tov | team box-score totals |
| minutes | total player minutes (240 in regulation) |

## player_games — one row per player listed in a box score
Primary key `(game_id, player_id)`. Includes players who did not play.

| column | notes |
|---|---|
| player_id, player_name | NBA person ID and display name |
| status | `ACTIVE` or `INACTIVE` |
| played, starter | booleans |
| not_playing_reason | e.g. `INACTIVE_INJURY`, `INACTIVE_GLEAGUE_TWOWAY`; null if active |
| not_playing_description | e.g. `Right Ankle; Sprain` |
| minutes | decimal minutes |
| pts, reb, ast, stl, blk, tov, pf, plus_minus | |

## injury_snapshots — official NBA injury report rows
Source: `ak-static.cms.nba.com` PDFs, parsed with `nbainjuries`. History keeps the
report nearest 5:00 p.m. ET on each game day. Scheduled runs (Phase 5) add more reports.

| column | notes |
|---|---|
| report_ts_et | report time, US Eastern (naive datetime) |
| game_date, game_time_et, matchup | the game the row refers to |
| team | full team name, e.g. `Boston Celtics` |
| player_name | `Last, First`; null on `NOT YET SUBMITTED` team rows |
| status | Out / Doubtful / Questionable / Probable / Available |
| reason | free text, e.g. `Injury/Illness - Left Ankle; Sprain`, `Rest`, `G League - Two-Way` |

The report does not carry player IDs. Matching names to `player_games` happens in a later step.

## schedule — current season, including future games
Source: `scheduleLeagueV2.json`. `game_status` 1 = scheduled, 2 = live, 3 = final.
Used for tonight's games (Phase 5) and to check the current season is fully loaded.

## venues — static
Source: `ingest/static/venues.csv` (hand-entered, verified in `docs/venue_verification.md`).

| column | notes |
|---|---|
| arena_id | NBA arena ID (primary key). Renamed buildings get a new ID. |
| site_id | the physical building; use it to compute distances |
| venue_name, city, country | |
| home_team | tricode of the regular tenant; blank for neutral sites |
| lat, lon | decimal degrees |
| elevation_ft | ground elevation |
| timezone | IANA name; checked against the box score's `arenaTimezone` |
