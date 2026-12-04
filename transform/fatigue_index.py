"""Score team-games and player-games with the Phase 4 fatigue index.

The weights are fit in analysis/fatigue_index.py and stored in
analysis/results/fatigue_index.json, so the daily pipeline (Phase 5) only has to read
them. Both functions are pure and unit-tested; they never refit anything.

Team fatigue index (0-100)
    points = sum of weight_k * feature_k over the schedule terms, where each weight is
             the expected change in the team's final margin per unit of that term (a
             back-to-back is about -2.4 points). Only terms that cost points are kept.
    index  = 100 * min(-points / cap, 1). cap is the fatigue cost that maps to 100: a
             back-to-back that is also a 3rd game in 4 nights, after crossing 3 time
             zones (see analysis/fatigue_index.py). A fully rested team scores 0.

Player workload flag
    Relative odds of a new injury vs a player in the same role with a typical week,
    from the minutes-in-last-7-days term of the Q1 model:
        odds_ratio = exp(beta * (min_last_7d - typical_7d))
    typical_7d is the player's season-to-date minutes per game times the usual number of
    team games in a 7-day window (from training). A dense schedule therefore raises the
    ratio, as it does in the Q1 model. 'high' when the ratio is at least flag_ratio.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd

from ingest.common import REPO_ROOT

WEIGHTS_PATH = REPO_ROOT / "analysis" / "results" / "fatigue_index.json"


def team_terms(f: pd.DataFrame) -> pd.DataFrame:
    """Schedule terms from team_game_features columns, in model units."""
    return pd.DataFrame({
        "b2b": f["b2b"].astype("boolean").fillna(False).astype(int),  # None/NaN (season opener) -> 0
        "three_in_four": f["three_in_four"].astype("boolean").fillna(False).astype(int),
        "tz_abs": f["tz_change_h"].fillna(0).abs(),
        "travel_1000mi": f["travel_miles"].fillna(0) / 1000,
        "altitude_gain_1000ft": f["altitude_change_ft"].fillna(0).clip(lower=0) / 1000,
    }, index=f.index)


def load_weights(path: Path = WEIGHTS_PATH) -> dict:
    return json.loads(Path(path).read_text())


def score_teams(features: pd.DataFrame, weights: dict) -> pd.DataFrame:
    """features: rows shaped like team_game_features. Returns fatigue_points (expected
    margin change, <= 0), fatigue_index (0-100) and each term's contribution."""
    team = weights["team"]
    terms = team_terms(features)
    out = pd.DataFrame(index=features.index)
    out["fatigue_points"] = 0.0
    for name, w in team["weights"].items():
        out[f"pts_{name}"] = terms[name] * w
        out["fatigue_points"] += out[f"pts_{name}"]
    out["fatigue_index"] = (100 * (-out.fatigue_points / team["cap_points"]).clip(0, 1)).round(1) + 0.0  # no -0.0
    return out


def score_players(features: pd.DataFrame, weights: dict) -> pd.DataFrame:
    """features: min_last_7d (minutes in the 7 days before tonight) and role_minutes
    (season-to-date minutes per game). A player without a role yet gets ratio 1."""
    p = weights["player"]
    typical = features["role_minutes"] * p["typical_games_7d"]
    excess = (features["min_last_7d"] - typical).fillna(0)
    ratio = (p["beta_per_minute"] * excess).map(math.exp)
    return pd.DataFrame({
        "typical_min_last_7d": typical,
        "excess_min_last_7d": excess,
        "injury_odds_ratio": ratio.round(3),
        "workload_flag": ratio.ge(p["flag_ratio"]).map({True: "high", False: ""}),
    }, index=features.index)
