"""Unit tests for box-score parsing and game-ID enumeration (no network)."""

import json
from datetime import date
from pathlib import Path

import pytest

from ingest.boxscores import parse_boxscore, parse_minutes
from ingest.common import season_from_game_id
from ingest.game_ids import candidate_ids, cup_final_ids, playin_ids, regular_season_ids

FIXTURE = Path(__file__).parent / "fixtures" / "boxscore_0022401230.json"


@pytest.mark.parametrize(
    "value, expected",
    [("PT31M16.00S", 31 + 16 / 60), ("PT00M00.00S", 0.0), ("PT48M", 48.0), ("", 0.0), (None, 0.0)],
)
def test_parse_minutes(value, expected):
    assert parse_minutes(value) == pytest.approx(expected)


def test_parse_minutes_rejects_garbage():
    with pytest.raises(ValueError):
        parse_minutes("31:16")


def test_season_from_game_id():
    assert season_from_game_id("0022100001") == "2021-22"
    assert season_from_game_id("0042500407") == "2025-26"


def test_game_id_enumeration():
    reg = regular_season_ids("2021-22")
    assert len(reg) == 1230 and reg[0] == "0022100001" and reg[-1] == "0022101230"
    assert playin_ids("2021-22")[0] == "0052100101"  # confirmed to exist in Phase 0
    assert cup_final_ids("2022-23") == [] and cup_final_ids("2023-24") == ["0062300001"]
    ids = candidate_ids("2024-25")
    assert len(ids) == len(set(ids))


def test_parse_boxscore_fixture():
    # 2024 NBA Cup semifinal, HOU @ OKC, played in Las Vegas (neutral site).
    game = json.loads(FIXTURE.read_text())["game"]
    g, teams, players = parse_boxscore(game)

    assert g["game_id"] == "0022401230"
    assert g["season"] == "2024-25" and g["season_type"] == "regular"
    assert g["game_date"] == date(2024, 12, 14)  # 8:30 pm ET on the 14th, 01:30 UTC on the 15th
    assert g["arena_city"] == "Las Vegas" and g["arena_id"] == 606
    assert (g["away_team"], g["home_team"]) == ("HOU", "OKC")

    assert len(teams) == 2
    home = next(t for t in teams if t["is_home"])
    away = next(t for t in teams if not t["is_home"])
    assert home["margin"] == -away["margin"]
    assert home["win"] != away["win"]

    for t in teams:
        team_players = [p for p in players if p["team_id"] == t["team_id"]]
        assert sum(p["pts"] for p in team_players) == t["pts"]
        # 5 players on court for 48 regulation minutes (no overtime in this game).
        assert sum(p["minutes"] for p in team_players) == pytest.approx(240, abs=0.1)

    inactive = [p for p in players if p["status"] == "INACTIVE"]
    assert inactive and all(not p["played"] for p in inactive)
    assert any(p["not_playing_reason"] == "INACTIVE_INJURY" for p in inactive)
