"""The play-by-play rebuild must reproduce a real box score (no network)."""

import gzip
import json
from pathlib import Path

import pytest

from ingest.boxscores import parse_boxscore
from ingest.pbp_repair import boxscore_from_pbp, on_court_seconds

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def real_and_rebuilt():
    real = json.loads((FIX / "boxscore_0022401230.json").read_text())["game"]
    actions = json.loads(gzip.decompress((FIX / "playbyplay_0022401230.json.gz").read_bytes()))["game"]["actions"]
    return parse_boxscore(real), parse_boxscore(boxscore_from_pbp(real, actions)), actions


def test_score_and_periods_match(real_and_rebuilt):
    (g_real, t_real, _), (g_reb, t_reb, _), _ = real_and_rebuilt
    assert (g_real["home_pts"], g_real["away_pts"], g_real["periods"]) == (
        g_reb["home_pts"], g_reb["away_pts"], g_reb["periods"],
    )
    for a, b in zip(t_real, t_reb):
        for col in ("fga", "fgm", "fg3a", "fg3m", "fta", "ftm", "ast"):
            assert a[col] == b[col], col


def test_player_minutes_and_counting_stats_match(real_and_rebuilt):
    (_, _, p_real), (_, _, p_reb), _ = real_and_rebuilt
    real = {p["player_id"]: p for p in p_real}
    for p in p_reb:
        r = real[p["player_id"]]
        assert p["minutes"] == pytest.approx(r["minutes"], abs=0.05), p["player_name"]
        for col in ("pts", "reb", "ast", "stl", "blk", "tov", "played"):
            assert p[col] == r[col], (p["player_name"], col)


def test_on_court_totals_five_players(real_and_rebuilt):
    *_, actions = real_and_rebuilt
    assert sum(on_court_seconds(actions).values()) == pytest.approx(2 * 5 * 48 * 60, abs=60)
