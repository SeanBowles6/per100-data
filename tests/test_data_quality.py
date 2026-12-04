"""Data-quality checks on the Parquet tables in data/.

These run against the real data, in CI and in every scheduled run (Phase 5),
so a bad ingest fails loudly instead of silently feeding the analysis.
Each test is a SQL query that should return no offending rows.
"""

from __future__ import annotations

import pandas as pd
import pytest

from ingest.common import CURRENT_SEASON, SEASONS, STATIC_DIR
from transform.db import connect, tables

CORRECTIONS = STATIC_DIR / "corrections.csv"
COMPLETED = [s for s in SEASONS if s != CURRENT_SEASON]
NBA_TEAM_IDS = set(range(1610612737, 1610612767))  # the 30 franchise IDs
INJURY_STATUSES = {"Out", "Doubtful", "Questionable", "Probable", "Available"}


@pytest.fixture(scope="module")
def con():
    con = connect()
    if "games" not in tables(con):
        pytest.skip("no data in data/ yet")
    return con


def rows(con, sql):
    return con.sql(sql).fetchall()


def require(con, table):
    if table not in tables(con):
        pytest.fail(f"table {table} is missing from data/")


# ---------------------------------------------------------------- games ---


def test_game_ids_unique(con):
    assert rows(con, "SELECT game_id FROM games GROUP BY 1 HAVING count(*) > 1") == []


def test_game_id_format_and_season(con):
    bad = rows(
        con,
        """SELECT game_id, season FROM games
           WHERE NOT regexp_matches(game_id, '^00[2456][0-9]{7}$')
              OR substr(game_id, 4, 2) <> substr(season, 3, 2)""",
    )
    assert bad == []


@pytest.mark.parametrize("season", COMPLETED)
def test_completed_season_counts(con, season):
    counts = dict(rows(con, f"SELECT season_type, count(*) FROM games WHERE season = '{season}' GROUP BY 1"))
    assert counts.get("regular") == 1230, counts
    assert counts.get("playin") == 6, counts
    # 15 series, 4 to 7 games each.
    assert 60 <= counts.get("playoffs", 0) <= 105, counts
    assert counts.get("cup_final", 0) == (1 if season >= "2023-24" else 0), counts


def test_current_season_matches_schedule(con):
    require(con, "schedule")
    missing = rows(
        con,
        f"""SELECT s.game_id FROM schedule s ANTI JOIN games g USING (game_id)
            WHERE s.season = '{CURRENT_SEASON}' AND s.game_status = 3""",
    )
    assert missing == []


def test_game_dates_in_season(con):
    # Seasons run from October (start year) to June (end year).
    bad = rows(
        con,
        """SELECT game_id, game_date, season FROM games
           WHERE game_date < make_date(CAST(substr(season, 1, 4) AS INT), 10, 1)
              OR game_date > make_date(CAST(substr(season, 1, 4) AS INT) + 1, 6, 30)""",
    )
    assert bad == []


def test_team_ids_valid(con):
    ids = {r[0] for r in rows(con, "SELECT DISTINCT home_team_id FROM games UNION SELECT away_team_id FROM games")}
    assert ids == NBA_TEAM_IDS


def test_no_ties_and_scores_positive(con):
    assert rows(con, "SELECT game_id FROM games WHERE home_pts = away_pts OR least(home_pts, away_pts) <= 0") == []


# ----------------------------------------------------------- team_games ---


def test_two_team_rows_per_game(con):
    bad = rows(
        con,
        """SELECT g.game_id, count(t.game_id) n, sum(t.is_home::INT) homes
           FROM games g LEFT JOIN team_games t USING (game_id)
           GROUP BY 1 HAVING n <> 2 OR homes <> 1""",
    )
    assert bad == []


def test_team_rows_match_game_scores(con):
    bad = rows(
        con,
        """SELECT t.game_id FROM team_games t JOIN games g USING (game_id)
           WHERE t.pts <> CASE WHEN t.is_home THEN g.home_pts ELSE g.away_pts END
              OR t.margin <> t.pts - t.opp_pts""",
    )
    assert bad == []


@pytest.mark.parametrize("season", COMPLETED)
def test_82_regular_season_games_per_team(con, season):
    bad = rows(
        con,
        f"""SELECT team, count(*) FROM team_games
            WHERE season = '{season}' AND season_type = 'regular'
            GROUP BY 1 HAVING count(*) <> 82""",
    )
    assert bad == []


# --------------------------------------------------------- player_games ---


def test_player_game_unique(con):
    assert rows(con, "SELECT game_id, player_id FROM player_games GROUP BY 1, 2 HAVING count(*) > 1") == []


def test_one_id_per_player_name(con):
    """A name with two ids on one team in one season is almost always a box-score error
    (e.g. a bogus id on the inactive list); fix it in corrections.csv."""
    assert rows(con, """SELECT season, team, player_name, list(DISTINCT player_id)
                        FROM player_games GROUP BY ALL HAVING count(DISTINCT player_id) > 1""") == []


def test_player_ids_valid(con):
    assert rows(con, "SELECT * FROM player_games WHERE player_id IS NULL OR player_id <= 0 LIMIT 5") == []


def test_player_points_sum_to_team(con):
    bad = rows(
        con,
        """SELECT p.game_id, p.team_id, sum(p.pts), any_value(t.pts)
           FROM player_games p JOIN team_games t USING (game_id, team_id)
           GROUP BY 1, 2 HAVING sum(p.pts) <> any_value(t.pts)""",
    )
    assert bad == []


def test_player_minutes_sum_to_game_length(con):
    # 5 players x 48 regulation minutes, plus 5 x 5 for each overtime. Source errors
    # that cannot be fixed are listed (with a note) in ingest/static/corrections.csv.
    con.sql(f"CREATE OR REPLACE TEMP VIEW accepted AS SELECT * FROM read_csv('{CORRECTIONS}', comment='#', types={{'game_id': 'VARCHAR'}}) WHERE corrected_value IS NULL")
    bad = rows(
        con,
        """SELECT p.game_id, p.team_id, round(sum(p.minutes), 1) mins, any_value(g.periods) periods
           FROM player_games p JOIN games g USING (game_id)
           WHERE (p.game_id, p.team_id) NOT IN (SELECT (game_id, team_id) FROM accepted)
           GROUP BY 1, 2
           HAVING abs(sum(p.minutes) - (240 + 25 * (any_value(g.periods) - 4))) > 1""",
    )
    assert bad == []


def test_players_have_reasonable_rosters(con):
    bad = rows(
        con,
        """SELECT game_id, team_id, count_if(played) n FROM player_games
           GROUP BY 1, 2 HAVING n < 5 OR n > 17""",
    )
    assert bad == []


# --------------------------------------------------------------- venues ---


def test_every_game_has_a_venue(con):
    require(con, "venues")
    assert rows(con, "SELECT DISTINCT arena_id, arena_name FROM games ANTI JOIN venues USING (arena_id)") == []


def test_venue_values_in_range(con):
    require(con, "venues")
    bad = rows(
        con,
        """SELECT arena_id, venue_name FROM venues
           WHERE lat NOT BETWEEN -90 AND 90 OR lon NOT BETWEEN -180 AND 180
              OR elevation_ft NOT BETWEEN -50 AND 8000 OR timezone IS NULL""",
    )
    assert bad == []


def test_venue_timezone_matches_boxscore(con):
    require(con, "venues")
    bad = rows(
        con,
        """SELECT DISTINCT g.arena_id, g.arena_timezone, v.timezone
           FROM games g JOIN venues v USING (arena_id)
           WHERE g.arena_timezone IS NOT NULL AND g.arena_timezone <> v.timezone""",
    )
    assert bad == []


# ----------------------------------------------------- injury_snapshots ---


@pytest.mark.parametrize("season", SEASONS)
def test_injury_snapshot_per_game_day(con, season):
    require(con, "injury_snapshots")
    game_days, covered = rows(
        con,
        f"""SELECT count(DISTINCT g.game_date), count(DISTINCT i.game_date)
            FROM games g LEFT JOIN injury_snapshots i
              ON i.game_date = g.game_date AND i.report_ts_et::DATE = g.game_date
            WHERE g.season = '{season}'""",
    )[0]
    assert game_days > 0
    assert covered / game_days >= 0.95, f"{season}: {covered}/{game_days} game days have a report"


def test_injury_statuses_valid(con):
    require(con, "injury_snapshots")
    statuses = {r[0] for r in rows(con, "SELECT DISTINCT status FROM injury_snapshots WHERE player_name IS NOT NULL")}
    assert statuses <= INJURY_STATUSES, statuses - INJURY_STATUSES


def test_injury_teams_are_nba_teams(con):
    require(con, "injury_snapshots")
    n = rows(con, "SELECT count(DISTINCT team) FROM injury_snapshots WHERE player_name IS NOT NULL")[0][0]
    assert n == 30


# ------------------------------------------------------- fatigue features ---


def test_features_match_source_tables(con):
    # Fails if features were not rebuilt after new games were ingested.
    require(con, "team_game_features")
    require(con, "player_game_features")
    n = rows(con, """SELECT (SELECT count(*) FROM team_games), (SELECT count(*) FROM team_game_features),
                            (SELECT count(*) FROM player_games), (SELECT count(*) FROM player_game_features)""")[0]
    assert n[0] == n[1] and n[2] == n[3], n
    assert rows(con, "SELECT game_id, team_id FROM team_game_features GROUP BY 1, 2 HAVING count(*) > 1") == []


def test_one_season_opener_per_team(con):
    require(con, "team_game_features")
    bad = rows(con, """SELECT season, team, count_if(days_rest IS NULL) n FROM team_game_features
                       GROUP BY 1, 2 HAVING n <> 1""")
    assert bad == []


@pytest.mark.parametrize("season", COMPLETED)
def test_back_to_backs_and_travel_plausible(con, season):
    # Published figures: ~12-18 back-to-backs and ~35-55k travel miles per team-season.
    require(con, "team_game_features")
    bad = rows(
        con,
        f"""SELECT team, count_if(b2b) b2b, round(sum(travel_miles)) miles
            FROM team_game_features WHERE season = '{season}' AND season_type = 'regular'
            GROUP BY 1 HAVING b2b NOT BETWEEN 8 AND 22 OR miles NOT BETWEEN 30000 AND 60000""",
    )
    assert bad == []


def test_feature_ranges(con):
    require(con, "team_game_features")
    bad = rows(
        con,
        """SELECT game_id, team FROM team_game_features
           WHERE travel_miles NOT BETWEEN 0 AND 6000 OR abs(tz_change_h) > 9
              OR days_rest < 0 OR road_streak < 0 OR games_in_4 > 4 OR games_in_6 > 6
              OR (b2b AND days_rest <> 0)""",
    )
    assert bad == []
    share = rows(con, "SELECT avg(at_home::INT) FROM team_game_features")[0][0]
    assert 0.48 <= share <= 0.51


def test_player_load_ranges(con):
    require(con, "player_game_features")
    bad = rows(
        con,
        """SELECT game_id, player_id FROM player_game_features
           WHERE min_last_7d NOT BETWEEN 0 AND 260 OR games_last_7d NOT BETWEEN 0 AND 5
              OR consecutive_games < 0 OR (played AND consecutive_games = 0)""",
    )
    assert bad == []


def test_box_scores_list_inactive_players(con):
    # Every regular-season date should list some inactive players (4-5 per team-game is
    # normal). Known source gaps are documented in ingest/static/known_gaps.csv.
    con.register("gaps", pd.read_csv(STATIC_DIR / "known_gaps.csv", comment="#", parse_dates=["start_date", "end_date"]))
    bad = rows(
        con,
        """SELECT game_date, count_if(status = 'INACTIVE') n FROM player_games
            WHERE season_type = 'regular'
              AND NOT EXISTS (SELECT 1 FROM gaps WHERE game_date BETWEEN start_date AND end_date)
            GROUP BY 1 HAVING n = 0""",
    )
    assert bad == []
