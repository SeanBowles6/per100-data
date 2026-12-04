"""Fatigue features and scores for games not played yet (tonight's board, next games).

Upcoming games come from the CDN schedule. They are appended to the current season's
played games and run through the same TEAM_FEATURES_SQL, so "tonight" is measured exactly
like history: rest, back-to-back, travel from the last arena, time zones, altitude.

Venue: the schedule names the arena but has no arena_id. It is matched by
(arena_name, arena_city) to an arena seen in a box score. An arena never seen before
(e.g. a first international game in a new city) falls back to the home team's usual
arena and is flagged venue_assumed=True. When that game is played, the box score's new
arena_id fails the venue data check until a row is added to ingest/static/venues.csv.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta

import duckdb
import pandas as pd

from ingest.common import CURRENT_SEASON
from transform.fatigue_index import score_players, score_teams
from transform.features import team_features

log = logging.getLogger(__name__)

GAME_COLS = ["game_id", "season", "season_type", "game_date", "tipoff_utc", "home_team_id",
             "away_team_id", "home_team", "away_team", "arena_id"]
TEAM_COLS = ["game_id", "season", "season_type", "game_date", "team_id", "team", "opp_team_id",
             "opp_team", "is_home"]


def upcoming_games(con: duckdb.DuckDBPyConnection, start: date, days: int,
                   season: str = CURRENT_SEASON) -> pd.DataFrame:
    """Scheduled, not-final games from `start` for `days` days, with an arena_id."""
    df = con.sql(f"""
        WITH known AS (SELECT arena_name, arena_city, mode(arena_id) AS arena_id
                       FROM games GROUP BY ALL),
        home_arena AS (SELECT home_team_id, mode(arena_id) AS home_arena_id
                       FROM games WHERE season = '{season}' GROUP BY ALL)
        SELECT s.*, coalesce(k.arena_id, h.home_arena_id) AS arena_id,
               k.arena_id IS NULL AS venue_assumed
        FROM schedule s
        LEFT JOIN known k USING (arena_name, arena_city)
        LEFT JOIN home_arena h USING (home_team_id)
        WHERE s.season = '{season}' AND s.game_status <> 3
          AND coalesce(s.home_team_id, 0) <> 0 AND coalesce(s.away_team_id, 0) <> 0  -- skip TBD Cup games
          AND s.game_date BETWEEN DATE '{start}' AND DATE '{start + timedelta(days=days - 1)}'
        ORDER BY s.tipoff_utc, s.game_id
    """).df()
    for r in df[df.venue_assumed].itertuples():
        log.warning("%s %s@%s: arena '%s, %s' not seen before; assuming the home arena",
                    r.game_id, r.away_team, r.home_team, r.arena_name or "TBD", r.arena_city or "")
    return df


def upcoming_team_features(con: duckdb.DuckDBPyConnection, upcoming: pd.DataFrame,
                           season: str = CURRENT_SEASON) -> pd.DataFrame:
    """team_game_features rows for the upcoming games (two per game)."""
    if upcoming.empty:
        return pd.DataFrame()
    played_g = con.sql(f"SELECT {', '.join(GAME_COLS)} FROM games WHERE season = '{season}'").df()
    played_t = con.sql(f"SELECT {', '.join(TEAM_COLS)} FROM team_games WHERE season = '{season}'").df()
    up_g = upcoming[GAME_COLS]
    up_t = pd.concat([
        upcoming.assign(team_id=upcoming.home_team_id, team=upcoming.home_team,
                        opp_team_id=upcoming.away_team_id, opp_team=upcoming.away_team, is_home=True),
        upcoming.assign(team_id=upcoming.away_team_id, team=upcoming.away_team,
                        opp_team_id=upcoming.home_team_id, opp_team=upcoming.home_team, is_home=False),
    ])[TEAM_COLS]

    tmp = duckdb.connect()
    tmp.register("games", pd.concat([played_g, up_g], ignore_index=True))
    tmp.register("team_games", pd.concat([played_t, up_t], ignore_index=True))
    tmp.register("venues", con.sql("SELECT * FROM venues").df())
    feats = team_features(tmp)
    feats = feats[feats.game_id.isin(set(upcoming.game_id))].reset_index(drop=True)
    return feats.merge(upcoming[["game_id", "venue_assumed", "arena_name", "arena_city"]], on="game_id")


def score_upcoming(con: duckdb.DuckDBPyConnection, start: date, days: int, weights: dict) -> pd.DataFrame:
    up = upcoming_games(con, start, days)
    feats = upcoming_team_features(con, up)
    if feats.empty:
        return feats
    return pd.concat([feats, score_teams(feats, weights)], axis=1)


def player_workload(con: duckdb.DuckDBPyConnection, day: date, team_ids: list[int], weights: dict,
                    season: str = CURRENT_SEASON) -> pd.DataFrame:
    """Each listed player's minutes in the 7 days before `day` vs his usual week.

    Roster = players in the team's most recent box score (active or inactive)."""
    if not team_ids:
        return pd.DataFrame()
    ids = ", ".join(str(int(t)) for t in team_ids)
    df = con.sql(f"""
        WITH last_game AS (
            SELECT team_id, max(game_date) AS d FROM player_games
            WHERE season = '{season}' AND team_id IN ({ids}) AND game_date < DATE '{day}' GROUP BY ALL),
        roster AS (
            SELECT p.team_id, p.team, p.player_id, p.player_name
            FROM player_games p JOIN last_game l ON l.team_id = p.team_id AND l.d = p.game_date),
        season_pg AS (
            SELECT player_id, avg(minutes) FILTER (WHERE played) AS role_minutes,
                   count(*) FILTER (WHERE played) AS games_played
            FROM player_games WHERE season = '{season}' AND game_date < DATE '{day}' GROUP BY ALL),
        last7 AS (
            SELECT player_id, sum(minutes) AS min_last_7d, count(*) FILTER (WHERE played) AS games_last_7d
            FROM player_games
            WHERE game_date BETWEEN DATE '{day - timedelta(days=7)}' AND DATE '{day - timedelta(days=1)}'
            GROUP BY ALL)
        SELECT r.*, s.role_minutes, s.games_played,
               coalesce(l.min_last_7d, 0) AS min_last_7d, coalesce(l.games_last_7d, 0) AS games_last_7d
        FROM roster r LEFT JOIN season_pg s USING (player_id) LEFT JOIN last7 l USING (player_id)
        ORDER BY r.team_id, s.role_minutes DESC NULLS LAST
    """).df()
    return pd.concat([df, score_players(df, weights)], axis=1)
