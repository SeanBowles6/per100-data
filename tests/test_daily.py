"""Phase 5 daily logic on hand-built frames: merging, what to fetch, report times,
upcoming-game features (no network, no data/)."""

from datetime import date, datetime

import duckdb
import pandas as pd
import pytest

from ingest.daily import games_to_fetch, latest_report_times, merge_partition
from publish.outputs import breakdown, clean
from transform.upcoming import upcoming_games, upcoming_team_features


def test_merge_partition_replaces_refetched_games():
    old = pd.DataFrame({"game_id": ["a", "b"], "pts": [100, 90]})
    new = pd.DataFrame({"game_id": ["b", "c"], "pts": [91, 80]})
    out = merge_partition(old, new).sort_values("game_id")
    assert out.to_dict("list") == {"game_id": ["a", "b", "c"], "pts": [100, 91, 80]}
    assert merge_partition(None, new).equals(new)
    assert merge_partition(old, new.iloc[:0]).equals(old)


def test_games_to_fetch_new_and_recent():
    sched = pd.DataFrame({
        "game_id": ["g1", "g2", "g3", "g4", "g5"],
        "game_date": pd.to_datetime(["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-03", "2026-12-04"]),
        "game_status": [3, 3, 3, 3, 1],
    })
    stored = pd.DataFrame({"game_id": ["g1", "g2", "g3"],
                           "game_date": pd.to_datetime(["2026-12-01", "2026-12-02", "2026-12-03"])})
    # g4 is new; the last 2 stored days (Dec 2-3) are fetched again; g5 is not final
    assert games_to_fetch(sched, stored, refetch_days=2) == ["g2", "g3", "g4"]
    assert games_to_fetch(sched, None) == ["g1", "g2", "g3", "g4"]


def test_latest_report_times_quarter_hours_newest_first():
    t = latest_report_times(datetime(2026, 12, 4, 14, 7), hours=1)
    assert t[0] == datetime(2026, 12, 4, 14, 0) and t[-1] == datetime(2026, 12, 4, 13, 0) and len(t) == 5


def test_clean_and_breakdown():
    assert clean({"a": float("nan"), "b": pd.Timestamp("2026-12-04"), "c": -0.0, "d": pd.NA}) == \
        {"a": None, "b": "2026-12-04", "c": 0.0, "d": None}
    row = {"pts_b2b": -2.77, "pts_three_in_four": 0.0, "pts_tz_abs": -0.6, "pts_altitude_gain_1000ft": 0.0}
    assert breakdown(row) == [{"factor": "Back-to-back", "points": -2.77},
                              {"factor": "Time zones crossed", "points": -0.6}]


# ------------------------------------------------- upcoming-game features ---

VENUES = pd.DataFrame(
    [(1, "nyc", 40.7505, -73.9934, 50, "America/New_York"),
     (2, "den", 39.7487, -105.0077, 5190, "America/Denver")],
    columns=["arena_id", "site_id", "lat", "lon", "elevation_ft", "timezone"],
)


@pytest.fixture(scope="module")
def con():
    """Team 1 (NY) and team 2 (DEN). Played: Dec 1 in NY. Scheduled: Dec 2 in Denver
    (a known arena), Dec 3 at a new arena, and a TBD Cup game."""
    games = pd.DataFrame([("g1", "2026-27", "regular", date(2026, 12, 1), "2026-12-02T00:00:00Z",
                           1, 2, "NYK", "DEN", 1, "Madison Square Garden", "New York")],
                         columns=["game_id", "season", "season_type", "game_date", "tipoff_utc",
                                  "home_team_id", "away_team_id", "home_team", "away_team", "arena_id",
                                  "arena_name", "arena_city"])
    games_den = games.assign(game_id="g0", game_date=date(2026, 11, 28), tipoff_utc="2026-11-29T02:00:00Z",
                             home_team_id=2, away_team_id=1, home_team="DEN", away_team="NYK", arena_id=2,
                             arena_name="Ball Arena", arena_city="Denver")
    games = pd.concat([games_den, games], ignore_index=True)
    team_games = pd.DataFrame(
        [(r.game_id, r.season, r.season_type, r.game_date, tid, tri, oid, otri, home)
         for r in games.itertuples()
         for tid, tri, oid, otri, home in ((r.home_team_id, r.home_team, r.away_team_id, r.away_team, True),
                                           (r.away_team_id, r.away_team, r.home_team_id, r.home_team, False))],
        columns=["game_id", "season", "season_type", "game_date", "team_id", "team", "opp_team_id",
                 "opp_team", "is_home"])
    schedule = pd.DataFrame(
        [("g2", "2026-27", "regular", date(2026, 12, 2), "2026-12-03T02:00:00Z", 1, 2, 1, "DEN", "NYK",
          "Ball Arena", "Denver"),
         ("g3", "2026-27", "regular", date(2026, 12, 3), "2026-12-04T01:00:00Z", 1, 1, 2, "NYK", "DEN",
          "New Arena", "Somewhere"),
         ("g4", "2026-27", "regular", date(2026, 12, 3), "2026-12-04T01:00:00Z", 1, 0, 0, None, None, "", "")],
        columns=["game_id", "season", "season_type", "game_date", "tipoff_utc", "game_status",
                 "home_team_id", "away_team_id", "home_team", "away_team", "arena_name", "arena_city"])
    c = duckdb.connect()
    for name, df in (("games", games), ("team_games", team_games), ("schedule", schedule), ("venues", VENUES)):
        c.register(name, df)
    return c


def test_upcoming_games_match_venues_and_skip_tbd(con):
    up = upcoming_games(con, date(2026, 12, 2), days=2, season="2026-27")
    assert up.game_id.tolist() == ["g2", "g3"]                     # TBD game g4 skipped
    assert up.set_index("game_id").arena_id.to_dict() == {"g2": 2, "g3": 1}  # g3: NYK home arena
    assert up.set_index("game_id").venue_assumed.to_dict() == {"g2": False, "g3": True}


def test_upcoming_features_continue_from_played_games(con):
    up = upcoming_games(con, date(2026, 12, 2), days=2, season="2026-27")
    f = upcoming_team_features(con, up, season="2026-27").set_index(["game_id", "team"])
    nyk = f.loc[("g2", "NYK")]
    assert nyk.b2b and nyk.days_rest == 0                       # played Dec 1, plays Dec 2
    assert nyk.travel_miles == pytest.approx(1630, rel=0.02)     # NY -> Denver
    assert nyk.altitude_change_ft == 5140 and nyk.tz_change_h == -2
    assert f.loc[("g3", "NYK")].three_in_four                   # Dec 1, 2, 3
    assert len(f) == 4
