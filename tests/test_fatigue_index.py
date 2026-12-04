"""The Phase 4 scoring functions, on hand-built rows with known answers (no data/ needed)."""

import math

import pandas as pd
import pytest

from transform.fatigue_index import WEIGHTS_PATH, load_weights, score_players, score_teams

W = {
    "team": {"weights": {"b2b": -2.0, "three_in_four": -0.5, "tz_abs": -0.5, "altitude_gain_1000ft": -0.25},
             "cap_points": 4.0},
    "player": {"beta_per_minute": 0.005, "typical_games_7d": 3, "flag_ratio": 1.25},
}


def team_rows(*rows):
    return pd.DataFrame(rows, columns=["b2b", "three_in_four", "tz_change_h", "travel_miles", "altitude_change_ft"])


def test_rested_team_scores_zero():
    s = score_teams(team_rows((False, False, 0, 0, 0), (None, False, None, None, None)), W)
    assert list(s.fatigue_points) == [0, 0] and list(s.fatigue_index) == [0, 0]


def test_points_add_up_and_scale_to_the_cap():
    # b2b (-2) + 3-in-4 (-0.5) + 2 zones west (-1) + 4,000 ft climb (-1) = -4.5 -> capped at 100
    s = score_teams(team_rows((True, True, -2, 1500, 4000), (True, False, 0, 300, 0)), W)
    assert s.fatigue_points.tolist() == pytest.approx([-4.5, -2.0])
    assert s.fatigue_index.tolist() == [100.0, 50.0]
    assert s.pts_tz_abs.iloc[0] == pytest.approx(-1.0)  # direction does not matter


def test_altitude_loss_is_not_a_cost_and_travel_is_ignored_without_a_weight():
    s = score_teams(team_rows((False, False, 0, 2500, -5000)), W)
    assert s.fatigue_points.iloc[0] == 0


def test_player_workload_ratio_and_flag():
    f = pd.DataFrame({"min_last_7d": [90.0, 150.0, 50.0, 40.0], "role_minutes": [30.0, 30.0, 30.0, None]})
    s = score_players(f, W)
    assert s.typical_min_last_7d.iloc[0] == 90
    assert s.injury_odds_ratio.tolist() == pytest.approx([1.0, round(math.exp(0.3), 3), round(math.exp(-0.2), 3), 1.0])
    assert s.workload_flag.tolist() == ["", "high", "", ""]  # exp(0.3) = 1.35 >= 1.25


def test_committed_weights_are_costs():
    w = load_weights(WEIGHTS_PATH)
    assert w["team"]["weights"] and all(v < 0 for v in w["team"]["weights"].values())
    assert w["team"]["cap_points"] > 0
    assert w["fit_seasons"] == ["2021-22", "2022-23", "2023-24", "2024-25"]
