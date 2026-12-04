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
Refreshed by every morning run. Cup knockout games appear with team id 0 until the
teams are known; they are skipped until then.

## injury_latest — the most recent injury report (Phase 5)
`data/injury_latest.parquet`, overwritten by every run (`python -m ingest.daily latest`).
Same columns as `injury_snapshots`. Used only for tonight's board; the history table
keeps one report per game day (nearest 5 p.m. ET).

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

## team_game_features — one row per team per game (Phase 2)
Built by `python -m transform.features` from `games`, `team_games` and `venues`. Every
value describes the team's situation **entering** the game, using only earlier games.
Rest and streak values reset each season. All game types count (play-in, playoffs, Cup final).

| column | meaning |
|---|---|
| days_rest | full days off since the previous game (0 = back-to-back); null for the season opener |
| b2b, road_b2b | second game of a back-to-back; and on the road |
| b2b_type | `home-home`, `home-road`, `road-home`, `road-road` |
| games_in_4, games_in_6 | games in the 4 / 6 calendar days ending today (including today) |
| three_in_four, four_in_six | games_in_4 ≥ 3, games_in_6 ≥ 4 |
| is_home | the NBA's home/away label |
| at_home | NBA home team **and** arena within 100 miles of the team's usual arena. Las Vegas Cup and international games are road games for both teams; Spurs games in Austin stay home games |
| road_streak | consecutive road games including this one (0 at home) |
| site_id | building, from `venues` |
| travel_miles | great-circle miles from the previous game's arena (assumes direct travel) |
| tz_change_h, tz_direction | clock difference, previous → current arena, at this tip-off (positive = east) |
| elevation_ft, altitude_change_ft | arena elevation; change from the previous game |

## player_game_features — one row per player listed in a box score (Phase 2)

| column | meaning |
|---|---|
| min_last_7d, games_last_7d | minutes and games played in the 7 calendar days **before** this game |
| consecutive_games | consecutive games played including this one; 0 if the player did not play; resets each season |

## injury_listings — every injury-report row, categorized (Phase 3)

`data/injury_listings/<season>.parquet`, built by `python -m transform.injury_events`. It has the
same columns as `injury_snapshots`, plus these:

| column | meaning |
|---|---|
| season | season of the report's game day |
| category | `injury`, `illness`, `covid`, `rest`, `personal`, `suspension`, `g_league`, `not_with_team`, `reconditioning`, `other` |
| body_part | e.g. `left_ankle`, `back`, `head`; `unspecified` when the text names none |
| player_id | matched by normalized name + team + season, then by unique name + season (null for about 2% of rows) |

## player_game_injury — the Q1 analysis table (Phase 3)

`data/player_game_injury/<season>.parquet`. One row per regular-season player-game where the
player played and the team has a later game.

| column | meaning |
|---|---|
| game_id, season, game_date, team_id, team, player_id, player_name, minutes | from player_games |
| next_date | date of the team's next game (any season type) |
| new_injury | listed Out/Doubtful with an injury reason on the next game's report, with no listing for the same body part in the prior 14 days |
| new_injury_incl_questionable | same rule, also counting Questionable (sensitivity) |
| new_injury_excl_management | same rule, not counting "Injury Management/Maintenance" (sensitivity) |
| new_injury_body_part | body part of the new listing |
| days_rest … altitude_change_ft | the team's fatigue features for game G (see team_game_features) |
| min_last_7d, games_last_7d, consecutive_games | the player's workload before G (see player_game_features) |
