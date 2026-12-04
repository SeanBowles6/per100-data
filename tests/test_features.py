"""Fatigue features on a hand-built schedule with known answers (no network, no data/)."""

from datetime import date

import duckdb
import pandas as pd
import pytest

from ingest.verify_venues import haversine_km
from transform.features import add_timezone_change, player_features, team_features

KM_TO_MILES = 0.621371

VENUES = pd.DataFrame(
    [
        # arena_id, site_id, lat, lon, elevation_ft, timezone
        (1, "nyc", 40.7505, -73.9934, 50, "America/New_York"),
        (2, "la", 34.0430, -118.2673, 270, "America/Los_Angeles"),
        (3, "den", 39.7487, -105.0077, 5190, "America/Denver"),
        (4, "vegas", 36.1029, -115.1784, 2140, "America/Los_Angeles"),
    ],
    columns=["arena_id", "site_id", "lat", "lon", "elevation_ft", "timezone"],
)

# Team 1 (home: nyc) goes on a road trip: NY -> LA -> Denver -> neutral Vegas -> home.
# (game_id, date, tipoff_utc, arena_id, home_team_id, away_team_id)
GAMES = [
    ("g1", date(2024, 11, 1), "2024-11-01T23:30:00Z", 1, 1, 2),
    ("g2", date(2024, 11, 2), "2024-11-03T03:30:00Z", 2, 2, 1),
    ("g3", date(2024, 11, 3), "2024-11-04T02:00:00Z", 3, 3, 1),
    ("g4", date(2024, 11, 5), "2024-11-06T03:00:00Z", 4, 1, 2),  # team 1 is the NBA "home" team in Vegas
    ("g5", date(2024, 11, 9), "2024-11-10T00:30:00Z", 1, 1, 3),
]


@pytest.fixture(scope="module")
def con():
    games = pd.DataFrame(
        [(g, a, t) for g, _, t, a, _, _ in GAMES], columns=["game_id", "arena_id", "tipoff_utc"]
    )
    rows = []
    for gid, d, _, _, home, away in GAMES:
        for team, opp, is_home in ((home, away, True), (away, home, False)):
            rows.append((gid, "2024-25", "regular", d, team, f"T{team}", opp, f"T{opp}", is_home))
    team_games = pd.DataFrame(
        rows,
        columns=["game_id", "season", "season_type", "game_date", "team_id", "team",
                 "opp_team_id", "opp_team", "is_home"],
    )
    # One team-1 player: played, played, DNP, played, played.
    mins = {"g1": 30.0, "g2": 32.0, "g3": 0.0, "g4": 20.0, "g5": 25.0}
    player_games = pd.DataFrame(
        [(gid, "2024-25", "regular", d, 1, "T1", 99, "Test Player", mins[gid] > 0, mins[gid])
         for gid, d, *_ in GAMES],
        columns=["game_id", "season", "season_type", "game_date", "team_id", "team",
                 "player_id", "player_name", "played", "minutes"],
    )
    con = duckdb.connect()
    for name, df in (("games", games), ("team_games", team_games), ("player_games", player_games),
                     ("venues", VENUES)):
        con.register(name, df)
    return con


@pytest.fixture(scope="module")
def t1(con):
    df = team_features(con)
    return df[df.team_id == 1].set_index("game_id")


def miles(a: str, b: str) -> float:
    va, vb = VENUES.set_index("site_id").loc[a], VENUES.set_index("site_id").loc[b]
    return haversine_km(va.lat, va.lon, vb.lat, vb.lon) * KM_TO_MILES


def test_rest_and_back_to_backs(t1):
    assert pd.isna(t1.loc["g1", "days_rest"])  # first game of the season
    assert list(t1.loc[["g2", "g3", "g4", "g5"], "days_rest"]) == [0, 0, 1, 3]
    assert list(t1.b2b.fillna(False)) == [False, True, True, False, False]
    assert t1.loc["g2", "b2b_type"] == "home-road"
    assert t1.loc["g3", "b2b_type"] == "road-road"
    assert list(t1.road_b2b.fillna(False)) == [False, True, True, False, False]


def test_schedule_density(t1):
    assert list(t1.games_in_4) == [1, 2, 3, 3, 1]
    assert list(t1.games_in_6) == [1, 2, 3, 4, 2]
    assert list(t1.three_in_four) == [False, False, True, True, False]
    assert list(t1.four_in_six) == [False, False, False, True, False]


def test_neutral_site_is_a_road_game(t1):
    assert bool(t1.loc["g4", "is_home"]) and not bool(t1.loc["g4", "at_home"])
    assert list(t1.road_streak) == [0, 1, 2, 3, 0]


def test_away_game_in_own_city_is_a_road_game(con):
    # Team 2 (home arena: la) plays team 1's "home" game g4 in Vegas -> road for both.
    t2 = team_features(con).query("team_id == 2").set_index("game_id")
    assert not bool(t2.loc["g4", "at_home"])
    assert bool(t2.loc["g2", "at_home"])


def test_designated_home_game_near_home_stays_home():
    # Spurs-style: a designated home game in a nearby city (Austin, ~75 mi) is a home game.
    venues = pd.DataFrame(
        [(1, "sa", 29.4270, -98.4375, 650, "America/Chicago"),
         (2, "austin", 30.2818, -97.7323, 550, "America/Chicago")],
        columns=VENUES.columns,
    )
    games = pd.DataFrame([("a", 1, "2025-02-01T01:00:00Z"), ("b", 2, "2025-02-03T01:00:00Z")],
                         columns=["game_id", "arena_id", "tipoff_utc"])
    tg = pd.DataFrame(
        [(g, "2024-25", "regular", d, 1, "SAS", 2, "X", True)
         for g, d in (("a", date(2025, 1, 31)), ("b", date(2025, 2, 2)))],
        columns=["game_id", "season", "season_type", "game_date", "team_id", "team",
                 "opp_team_id", "opp_team", "is_home"],
    )
    c = duckdb.connect()
    for name, df in (("games", games), ("team_games", tg), ("venues", venues)):
        c.register(name, df)
    f = team_features(c).set_index("game_id")
    assert bool(f.loc["b", "at_home"]) and f.loc["b", "road_streak"] == 0
    assert f.loc["b", "travel_miles"] == pytest.approx(73, abs=5)


def test_travel_miles(t1):
    assert pd.isna(t1.loc["g1", "travel_miles"])
    assert t1.loc["g2", "travel_miles"] == pytest.approx(miles("nyc", "la"), abs=0.5)
    assert t1.loc["g2", "travel_miles"] == pytest.approx(2450, abs=15)  # sanity: NY-LA is ~2,450 mi
    assert t1.loc["g4", "travel_miles"] == pytest.approx(miles("den", "vegas"), abs=0.5)
    assert t1.loc["g5", "travel_miles"] == pytest.approx(miles("vegas", "nyc"), abs=0.5)


def test_time_zones_and_altitude(t1):
    assert list(t1.tz_change_h.iloc[1:]) == [-3, 1, -1, 3]
    assert list(t1.tz_direction.iloc[1:]) == ["west", "east", "west", "east"]
    assert t1.loc["g3", "altitude_change_ft"] == 5190 - 270
    assert t1.loc["g4", "altitude_change_ft"] == 2140 - 5190


def test_dst_switch_is_not_travel():
    # Same arena either side of the 2024-11-03 switch from EDT (-4) to EST (-5).
    df = pd.DataFrame(
        {"timezone": ["America/New_York"], "prev_timezone": ["America/New_York"],
         "tipoff_utc": ["2024-11-04T00:00:00Z"]}
    )
    assert add_timezone_change(df).tz_change_h.iloc[0] == 0
    # Phoenix has no DST: 2 h behind New York in winter, 3 h in summer.
    df["prev_timezone"] = "America/Phoenix"
    assert add_timezone_change(df).tz_change_h.iloc[0] == 2
    df["tipoff_utc"] = "2025-04-01T00:00:00Z"
    assert add_timezone_change(df).tz_change_h.iloc[0] == 3


def test_player_load(con):
    p = player_features(con).set_index("game_id")
    assert list(p.min_last_7d) == [0, 30, 62, 62, 52]
    assert list(p.games_last_7d) == [0, 1, 2, 2, 2]
    assert list(p.consecutive_games) == [1, 2, 0, 1, 2]


def test_streak_breaks_when_player_missing_from_box_score():
    # Team plays 3 games; the player plays games 1 and 3 and is absent from game 2's box
    # score entirely (the CDN omitted inactive players for part of 2026-27).
    games = pd.DataFrame([(g, 1, f"2026-11-0{i}T00:00:00Z") for i, g in enumerate("abc", 1)],
                         columns=["game_id", "arena_id", "tipoff_utc"])
    tg = pd.DataFrame([(g, "2026-27", date(2026, 11, i)) for i, g in enumerate("abc", 1)],
                      columns=["game_id", "season", "game_date"]).assign(team_id=1)
    pg = pd.DataFrame(
        [(g, "2026-27", "regular", date(2026, 11, i), 1, "T1", 7, "P", True, 30.0)
         for i, g in ((1, "a"), (3, "c"))],
        columns=["game_id", "season", "season_type", "game_date", "team_id", "team",
                 "player_id", "player_name", "played", "minutes"],
    )
    c = duckdb.connect()
    for name, df in (("games", games), ("team_games", tg), ("player_games", pg)):
        c.register(name, df)
    assert list(player_features(c).consecutive_games) == [1, 1]
