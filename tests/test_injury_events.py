"""Injury categorization, body parts, name linking and the new-injury rule (no data/ needed)."""

from datetime import date

import duckdb
import pandas as pd
import pytest

from transform.features import player_features, team_features
from transform.injury_events import EXPOSURE_SQL, body_part, link_players, normalize_name, reason_category


@pytest.mark.parametrize(
    "reason, category",
    [
        ("Injury/Illness - Left Ankle; Sprain", "injury"),
        ("Injury/Illness - Left Ankle Sprain", "injury"),  # 2026-27 format
        ("Injury/Illness - Left Knee; Injury Management", "injury"),  # owner's decision
        ("Injury/Illness - Right Knee; Injury Maintenance", "injury"),
        ("Concussion Protocol", "injury"),
        ("Injury/Illness - N/A; Illness", "illness"),
        ("Injury/Illness - N/a; Non-Covid Illness", "illness"),
        ("Injury/Illness - General; Illness", "illness"),
        ("Health and Safety Protocols", "covid"),
        ("G League - Two-Way", "g_league"),
        ("G League - On Assignment", "g_league"),
        ("Not With Team", "not_with_team"),
        ("Not with Team - Return to Competition Reconditioning", "not_with_team"),
        ("Rest", "rest"),
        ("Rest - Left Knee Injury Management", "rest"),  # the NBA labelled it rest
        ("Personal Reasons", "personal"),
        ("League Suspension", "suspension"),
        ("Team Suspension", "suspension"),
        ("Return to Competition Reconditioning", "reconditioning"),
        ("Trade Pending", "other"),
        ("-", "other"),
        (None, "other"),
    ],
)
def test_reason_category(reason, category):
    assert reason_category(reason) == category


@pytest.mark.parametrize(
    "reason, part",
    [
        ("Injury/Illness - Left Ankle; Sprain", "left_ankle"),
        ("Injury/Illness - Left Ankle Sprain", "left_ankle"),
        ("Injury/Illness - Right ACL Repair / Surgery", "right_knee"),
        ("Injury/Illness - Low Back; Spasms", "back"),
        ("Injury/Illness - Left Achilles Tendon; Rupture", "left_achilles"),
        ("Injury/Illness - Right Hamstring Strain", "right_hamstring"),
        ("Injury/Illness - Nasal; Fracture", "face"),
        ("Concussion Protocol", "head"),
        ("Injury/Illness - N/a; Surgical Recovery", "unspecified"),
    ],
)
def test_body_part(reason, part):
    assert body_part(reason) == part


@pytest.mark.parametrize(
    "a, b",
    [
        ("Dončić, Luka", "Luka Doncic"),
        ("Udeh, Jr., Ernest", "Ernest Udeh Jr."),
        ("Porter Jr., Michael", "Michael Porter Jr."),
        ("Gilgeous-Alexander, Shai", "Shai Gilgeous-Alexander"),
        ("O'Neale, Royce", "Royce O'Neale"),
    ],
)
def test_normalize_name(a, b):
    assert normalize_name(a) == normalize_name(b)


def test_link_players_uses_team_for_duplicate_names():
    roster = pd.DataFrame(
        [("2022-23", 1, "Jalen Williams", "Oklahoma City Thunder"),
         ("2022-23", 2, "Jalen Williams", "Phoenix Suns"),
         ("2022-23", 3, "Luka Doncic", "Dallas Mavericks")],
        columns=["season", "player_id", "player_name", "team_name"],
    )
    listings = pd.DataFrame(
        [("2022-23", "Williams, Jalen", "Phoenix Suns"),
         ("2022-23", "Doncic, Luka", "Some Other Team"),  # traded: unique name still links
         ("2022-23", "Nobody, Real", "Phoenix Suns")],
        columns=["season", "player_name", "team"],
    )
    assert list(link_players(listings, roster).player_id.fillna(-1)) == [2, 3, -1]


# ------------------------------------------------------ the new-injury rule ---


@pytest.fixture(scope="module")
def outcomes():
    """Team 1 plays on Nov 1-5, all at home. Player 7 and player 8 are on team 1."""
    days = [date(2024, 11, d) for d in range(1, 6)]
    gids = [f"g{d.day}" for d in days]
    venues = pd.DataFrame([(1, "home", 40.0, -74.0, 50, "America/New_York"),
                           (2, "away", 42.0, -71.0, 20, "America/New_York")],
                          columns=["arena_id", "site_id", "lat", "lon", "elevation_ft", "timezone"])
    games = pd.DataFrame([(g, 1, f"{d}T23:00:00Z") for g, d in zip(gids, days)],
                         columns=["game_id", "arena_id", "tipoff_utc"])
    team_games = pd.DataFrame(
        [(g, "2024-25", "regular", d, team, f"T{team}", 3 - team, f"T{3 - team}", team == 1)
         for g, d in zip(gids, days) for team in (1, 2)],
        columns=["game_id", "season", "season_type", "game_date", "team_id", "team",
                 "opp_team_id", "opp_team", "is_home"],
    )
    played = {7: [True, False, True, True, True], 8: [True, True, True, True, True]}
    player_games = pd.DataFrame(
        [(g, "2024-25", "regular", d, 1, "T1", pid, f"P{pid}", p[i], 30.0 if p[i] else 0.0)
         for pid, p in played.items() for i, (g, d) in enumerate(zip(gids, days))],
        columns=["game_id", "season", "season_type", "game_date", "team_id", "team",
                 "player_id", "player_name", "played", "minutes"],
    )
    L = [  # (report date, player, status, reason)
        (2, 7, "Out", "Injury/Illness - Left Ankle; Sprain"),           # new -> credited to g1
        (4, 7, "Questionable", "Injury/Illness - Right Knee; Soreness"),  # new, but Questionable
        (5, 7, "Out", "Injury/Illness - Right Knee; Soreness"),         # knee listed on day 4 -> not new
        (2, 8, "Out", "Rest"),                                          # not an injury
        (4, 8, "Out", "Injury/Illness - Left Knee; Injury Management"),  # counts (owner's decision)
    ]
    listings = pd.DataFrame(
        [(date(2024, 11, d), pid, s, r) for d, pid, s, r in L],
        columns=["game_date", "player_id", "status", "reason"],
    )
    listings["category"] = listings.reason.map(reason_category)
    listings["body_part"] = listings.reason.map(body_part)

    con = duckdb.connect()
    for name, df in (("games", games), ("team_games", team_games), ("player_games", player_games),
                     ("venues", venues), ("listings", listings)):
        con.register(name, df)
    con.register("team_game_features", team_features(con))
    con.register("player_game_features", player_features(con))
    out = con.sql(EXPOSURE_SQL).df()
    return out.set_index(["player_id", "game_id"])


def test_exposures_are_games_played_with_a_next_game(outcomes):
    # g5 is the team's last game (no next report); player 7 did not play g2.
    assert sorted(outcomes.loc[7].index) == ["g1", "g3", "g4"]
    assert sorted(outcomes.loc[8].index) == ["g1", "g2", "g3", "g4"]


def test_new_injury_rule(outcomes):
    p7, p8 = outcomes.loc[7], outcomes.loc[8]
    assert p7.loc["g1", "new_injury"] and p7.loc["g1", "new_injury_body_part"] == "left_ankle"
    assert not p7.loc["g3", "new_injury"] and p7.loc["g3", "new_injury_incl_questionable"]
    assert not p7.loc["g4", "new_injury"]  # same body part listed the day before
    assert not p8.loc["g1", "new_injury"]  # rest
    assert p8.loc["g3", "new_injury"] and not p8.loc["g3", "new_injury_excl_management"]
