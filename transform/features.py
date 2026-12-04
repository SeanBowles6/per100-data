"""Phase 2: schedule-fatigue features, one row per team-game and per player-game.

Every feature describes a team's (or player's) situation *entering* a game, using
only earlier games. Nothing looks ahead.

Team-game features (data/team_game_features.parquet)
    days_rest          full days off since the team's previous game (0 = back-to-back);
                       null for the team's first game of the season
    b2b                second game of a back-to-back (days_rest = 0)
    b2b_type           'home-home', 'home-road', 'road-home', 'road-road' for b2b games
    road_b2b           b2b and this game is on the road
    games_in_4 / games_in_6  games played in the 4 / 6 calendar days ending today
    three_in_four      games_in_4 >= 3
    four_in_six        games_in_6 >= 4
    at_home            the NBA lists the team as home AND the arena is within 100 miles of
                       the team's usual arena. So NBA Cup games in Las Vegas and
                       international games are road games for both teams, while the Spurs'
                       designated home games in Austin and the Alamodome stay home games.
                       Same-city away games (e.g. LAC at LAL) are road games with ~0 miles.
    road_streak        consecutive road games including this one (0 at home)
    travel_miles       great-circle miles from the previous game's arena to this one
    tz_change_h        hours between the previous and current arena's clocks, measured at
                       this game's tip-off (positive = travelled east, e.g. LA -> NY = +3)
    tz_direction       'east', 'west' or 'none'
    elevation_ft       this arena's elevation
    altitude_change_ft elevation now minus elevation at the previous game

Player-game features (data/player_game_features.parquet)
    min_last_7d        minutes played in the 7 calendar days before this game
    games_last_7d      games played in the 7 calendar days before this game
    consecutive_games  consecutive team games played including this one (0 if the player did
                       not play); counted against the team schedule; resets each season

Assumption: a team travels directly from one arena to the next. Teams sometimes
fly home between road games when the schedule allows; that is not modelled
(see docs/methodology.md, written in Phase 3).

Usage:
    python -m transform.features
"""

from __future__ import annotations

import logging
from datetime import datetime
from functools import lru_cache
from zoneinfo import ZoneInfo

import duckdb
import pandas as pd

from ingest.common import DATA_DIR

log = logging.getLogger(__name__)

EARTH_RADIUS_MILES = 3958.8
HOME_RADIUS_MILES = 100


def haversine(lat1: str, lon1: str, lat2: str, lon2: str) -> str:
    """SQL expression for great-circle miles between two coordinate columns."""
    return (
        f"2 * {EARTH_RADIUS_MILES} * asin(sqrt("
        f"pow(sin(radians({lat2} - {lat1}) / 2), 2) + "
        f"cos(radians({lat1})) * cos(radians({lat2})) * pow(sin(radians({lon2} - {lon1}) / 2), 2)))"
    )


TEAM_FEATURES_SQL = f"""
WITH tg AS (
    SELECT t.game_id, t.season, t.season_type, t.game_date, t.team_id, t.team,
           t.opp_team_id, t.opp_team, t.is_home, g.tipoff_utc,
           v.site_id, v.lat, v.lon, v.elevation_ft, v.timezone
    FROM team_games t
    JOIN games g USING (game_id)
    JOIN venues v ON v.arena_id = g.arena_id
),
home_site AS (  -- each team's usual arena that season (handles moves, e.g. LAC 2024-25)
    SELECT season, team_id, mode(site_id) AS home_site_id,
           mode(lat) AS home_lat, mode(lon) AS home_lon
    FROM tg WHERE is_home GROUP BY ALL
),
located AS (
    SELECT tg.*, tg.is_home AND {haversine('home_lat', 'home_lon', 'lat', 'lon')} <= {HOME_RADIUS_MILES} AS at_home
    FROM tg JOIN home_site USING (season, team_id)
),
seq AS (
    SELECT located.*,
           lag(game_date)    OVER w AS prev_date,
           lag(lat)          OVER w AS prev_lat,
           lag(lon)          OVER w AS prev_lon,
           lag(elevation_ft) OVER w AS prev_elevation_ft,
           lag(timezone)     OVER w AS prev_timezone,
           lag(at_home)      OVER w AS prev_at_home,
           count(*) OVER (PARTITION BY team_id, season ORDER BY game_date
                          RANGE BETWEEN INTERVAL 3 DAYS PRECEDING AND CURRENT ROW) AS games_in_4,
           count(*) OVER (PARTITION BY team_id, season ORDER BY game_date
                          RANGE BETWEEN INTERVAL 5 DAYS PRECEDING AND CURRENT ROW) AS games_in_6
    FROM located
    WINDOW w AS (PARTITION BY team_id, season ORDER BY tipoff_utc)
),
streaks AS (  -- gaps-and-islands: each home game starts a new group
    SELECT *, sum(at_home::INT) OVER (PARTITION BY team_id, season ORDER BY tipoff_utc
                                      ROWS UNBOUNDED PRECEDING) AS home_grp
    FROM seq
)
SELECT
    game_id, season, season_type, game_date, tipoff_utc, team_id, team, opp_team_id, opp_team,
    is_home, at_home, site_id, timezone, prev_timezone,
    date_diff('day', prev_date, game_date) - 1                       AS days_rest,
    date_diff('day', prev_date, game_date) = 1                       AS b2b,
    CASE WHEN date_diff('day', prev_date, game_date) = 1 THEN
        CASE WHEN prev_at_home THEN 'home' ELSE 'road' END || '-' ||
        CASE WHEN at_home THEN 'home' ELSE 'road' END END             AS b2b_type,
    date_diff('day', prev_date, game_date) = 1 AND NOT at_home       AS road_b2b,
    games_in_4, games_in_6,
    games_in_4 >= 3                                                  AS three_in_four,
    games_in_6 >= 4                                                  AS four_in_six,
    CASE WHEN at_home THEN 0 ELSE
        sum((NOT at_home)::INT) OVER (PARTITION BY team_id, season, home_grp
                                      ORDER BY tipoff_utc ROWS UNBOUNDED PRECEDING) END AS road_streak,
    {haversine('prev_lat', 'prev_lon', 'lat', 'lon')}  AS travel_miles,
    elevation_ft,
    elevation_ft - prev_elevation_ft                                 AS altitude_change_ft
FROM streaks
ORDER BY season, team_id, tipoff_utc
"""

PLAYER_FEATURES_SQL = """
WITH team_seq AS (  -- the team's game number within the season
    SELECT t.game_id, t.team_id, g.tipoff_utc,
           row_number() OVER (PARTITION BY t.team_id, t.season ORDER BY g.tipoff_utc) AS team_game_no
    FROM team_games t JOIN games g USING (game_id)
),
p AS (
    SELECT pg.game_id, pg.season, pg.season_type, pg.game_date, pg.team_id, pg.team,
           pg.player_id, pg.player_name, pg.played, pg.minutes, ts.tipoff_utc, ts.team_game_no
    FROM player_games pg JOIN team_seq ts USING (game_id, team_id)
),
breaks AS (
    -- A run of consecutive games breaks when the player's previous game played was not the
    -- team's previous game (counting by team schedule, so games where a box score omits an
    -- inactive player still break the run) or the player changed teams.
    SELECT game_id, player_id, season, tipoff_utc,
           CASE WHEN lag(team_game_no) OVER w = team_game_no - 1
                 AND lag(team_id) OVER w = team_id THEN 0 ELSE 1 END AS new_run
    FROM p WHERE played
    WINDOW w AS (PARTITION BY player_id, season ORDER BY tipoff_utc)
),
played_runs AS (
    SELECT game_id, player_id,
           sum(new_run) OVER (PARTITION BY player_id, season ORDER BY tipoff_utc
                              ROWS UNBOUNDED PRECEDING) AS run_id
    FROM breaks
)
SELECT
    p.game_id, season, season_type, game_date, team_id, team, p.player_id, player_name, played, minutes,
    coalesce(sum(minutes) OVER last7, 0)          AS min_last_7d,
    coalesce(sum(played::INT) OVER last7, 0)      AS games_last_7d,
    CASE WHEN played THEN row_number() OVER (PARTITION BY p.player_id, season, played, r.run_id
                                             ORDER BY tipoff_utc)
         ELSE 0 END                               AS consecutive_games
FROM p LEFT JOIN played_runs r USING (game_id, player_id)
WINDOW last7 AS (PARTITION BY p.player_id ORDER BY game_date
                 RANGE BETWEEN INTERVAL 7 DAYS PRECEDING AND INTERVAL 1 DAY PRECEDING)
ORDER BY season, p.player_id, tipoff_utc
"""


@lru_cache(maxsize=None)
def _utc_offset_hours(tz: str, instant: str) -> float:
    ts = datetime.fromisoformat(instant.replace("Z", "+00:00"))
    return ts.astimezone(ZoneInfo(tz)).utcoffset().total_seconds() / 3600


def add_timezone_change(df: pd.DataFrame) -> pd.DataFrame:
    """Clock difference between the previous and current arena at this game's tip-off.

    Both offsets are taken at the same instant, so a daylight-saving switch between
    two games in the same city is not counted as travel.
    """
    def change(row) -> float | None:
        if pd.isna(row.prev_timezone):
            return None
        return _utc_offset_hours(row.timezone, row.tipoff_utc) - _utc_offset_hours(
            row.prev_timezone, row.tipoff_utc
        )

    df = df.copy()
    df["tz_change_h"] = df.apply(change, axis=1)
    df["tz_direction"] = pd.cut(
        df["tz_change_h"], [-24, -0.01, 0.01, 24], labels=["west", "none", "east"]
    ).astype("string")
    return df.drop(columns=["timezone", "prev_timezone"])


def team_features(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Needs views/tables `games`, `team_games`, `venues` on `con`."""
    return add_timezone_change(con.sql(TEAM_FEATURES_SQL).df())


def player_features(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Needs views/tables `games`, `player_games` on `con`."""
    return con.sql(PLAYER_FEATURES_SQL).df()


def main() -> None:
    from transform.db import connect

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    con = connect()
    for name, fn in (("team_game_features", team_features), ("player_game_features", player_features)):
        df = fn(con)
        path = DATA_DIR / f"{name}.parquet"
        df.to_parquet(path, index=False)
        log.info("wrote %d rows to %s", len(df), path)


if __name__ == "__main__":
    main()
