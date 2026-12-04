"""Checks on the published JSON in outputs/ (run on every scheduled run before commit).
Skipped when outputs/ has not been built. Format: docs/json_format.md."""

import json
from datetime import date

import pytest

from publish.outputs import OUT_DIR, SCHEMA_VERSION

MAX_BYTES = {"tonight.json": 60_000, "teams.json": 20_000, "findings.json": 10_000,
             "meta.json": 10_000, "team": 60_000}

pytestmark = pytest.mark.skipif(not (OUT_DIR / "meta.json").exists(), reason="outputs/ not built")


def load(name):
    return json.loads((OUT_DIR / name).read_text())


def test_files_small_and_versioned():
    for name in ("meta.json", "tonight.json", "teams.json", "findings.json"):
        assert (OUT_DIR / name).stat().st_size < MAX_BYTES[name], name
        assert load(name)["schema_version"] == SCHEMA_VERSION
    team_files = list((OUT_DIR / "teams").glob("*.json"))
    assert len(team_files) == 30
    assert all(f.stat().st_size < MAX_BYTES["team"] for f in team_files)


def test_meta_consistent_with_board():
    meta, board = load("meta.json"), load("tonight.json")
    assert meta["board_date"] == board["date"]
    assert meta["games_tonight"] == len(board["games"])
    assert date.fromisoformat(meta["games_through"]) < date.fromisoformat(meta["board_date"])


def test_board_teams_and_values():
    for g in load("tonight.json")["games"]:
        assert g["home"]["team"] != g["away"]["team"]
        for side in ("home", "away"):
            t = g[side]
            assert 0 <= t["fatigue_index"] <= 100
            assert t["fatigue_points"] <= 0
            assert sum(b["points"] for b in t["breakdown"]) == pytest.approx(t["fatigue_points"], abs=0.02)
            assert all(i["status"] in ("Out", "Doubtful", "Questionable") for i in t["injuries"])
        assert g["rest_edge_points"] == pytest.approx(g["home"]["fatigue_points"] - g["away"]["fatigue_points"],
                                                      abs=0.02)


def test_team_files():
    teams = load("teams.json")["teams"]
    assert len(teams) == 30
    for t in teams:
        data = load(f"teams/{t['team']}.json")
        games = data["games"]
        assert len(games) == t["games_played"] + t["games_left"]
        assert 80 <= len(games) <= 84  # 82 + possible Cup knockout games
        dates = [g["date"] for g in games]
        assert dates == sorted(dates)
        finals = [g for g in games if g["status"] == "final"]
        assert all(g["result"] in ("W", "L") for g in finals)
        assert all(g["status"] == "upcoming" for g in games[len(finals):])  # finals come first
        assert all(-90 <= g["lat"] <= 90 and -180 <= g["lon"] <= 180 for g in games)
        assert all(0 <= g["fatigue_index"] <= 100 for g in games)
