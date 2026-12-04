"""Shared pieces for the Phase 3 analysis: sample window, game table, chart style, output."""

from __future__ import annotations

import json
import math
from pathlib import Path

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from ingest.common import DATA_DIR, REPO_ROOT  # noqa: E402

# Completed seasons only, so results are fixed and reproducible. 2026-27 is in progress.
ANALYSIS_SEASONS = ("2021-22", "2022-23", "2023-24", "2024-25", "2025-26")
SEASON_SQL = "(" + ", ".join(f"'{s}'" for s in ANALYSIS_SEASONS) + ")"

RESULTS_DIR = REPO_ROOT / "analysis" / "results"
FIGURES_DIR = REPO_ROOT / "analysis" / "figures"

# Per100 palette. Only the darkest shade is strong enough for a data mark on white
# (validated: #ce796b vs neutral #6b6b6b passes CVD and contrast checks); the light
# shades are used for confidence bands and backgrounds, never as the only identity cue.
ACCENT = "#ce796b"   # the fatigued / highlighted group
ACCENT_LIGHT = "#e7ad99"
ACCENT_PALE = "#ecc8af"
BASE = "#6b6b6b"     # the comparison group
INK = "#191919"
INK_2 = "#666666"
GRID = "#e6e6e6"

# Pre-game team rating: season-to-date average margin, blended with a shrunk version of
# last season's average while the current-season sample is small.
PRIOR_GAMES = 10          # weight of last season, in games
PRIOR_CARRYOVER = 0.6     # last season's margin is regressed 40% toward 0


def connect() -> duckdb.DuckDBPyConnection:
    from transform.db import connect as db_connect

    con = db_connect()
    con.sql(f"CREATE OR REPLACE VIEW player_game_injury AS SELECT * FROM '{DATA_DIR / 'player_game_injury.parquet'}'")
    return con


RATINGS_SQL = f"""
WITH tg AS (
    SELECT t.*, g.tipoff_utc FROM team_games t JOIN games g USING (game_id)
    WHERE t.season_type = 'regular'
),
sdt AS (   -- season-to-date, strictly before this game
    SELECT game_id, team_id, season,
           avg(margin) OVER w AS sdt_margin,
           count(*)    OVER w AS sdt_games
    FROM tg
    WINDOW w AS (PARTITION BY team_id, season ORDER BY tipoff_utc
                 ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING)
),
prior AS (
    SELECT team_id, season AS prev_season, avg(margin) AS prev_margin FROM tg GROUP BY ALL
)
SELECT s.game_id, s.team_id,
       ({PRIOR_GAMES} * {PRIOR_CARRYOVER} * coalesce(p.prev_margin, 0)
        + coalesce(s.sdt_games, 0) * coalesce(s.sdt_margin, 0))
       / ({PRIOR_GAMES} + coalesce(s.sdt_games, 0)) AS rating
FROM sdt s
LEFT JOIN prior p ON p.team_id = s.team_id
     AND p.prev_season = (CAST(substr(s.season, 1, 4) AS INT) - 1) || '-' || substr(s.season, 3, 2)
"""


def game_table(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """One row per regular-season game in the window: NBA home team vs away team,
    final margin (home minus away), pre-game ratings and both teams' fatigue features."""
    con.sql(f"CREATE OR REPLACE TEMP VIEW ratings AS {RATINGS_SQL}")
    cols = ["team_id", "rating", "days_rest", "b2b", "road_b2b", "three_in_four", "four_in_six",
            "at_home", "road_streak", "travel_miles", "tz_change_h", "altitude_change_ft", "elevation_ft"]
    sel = ",\n".join(f"h.{c} AS home_{c}, a.{c} AS away_{c}" for c in cols)
    return con.sql(
        f"""
        WITH f AS (SELECT f.*, r.rating FROM team_game_features f JOIN ratings r USING (game_id, team_id))
        SELECT g.game_id, g.season, g.game_date, g.home_team, g.away_team,
               g.home_pts - g.away_pts AS margin, g.home_pts > g.away_pts AS home_win,
               {sel}
        FROM games g
        JOIN f h ON h.game_id = g.game_id AND h.team_id = g.home_team_id
        JOIN f a ON a.game_id = g.game_id AND a.team_id = g.away_team_id
        WHERE g.season_type = 'regular' AND g.season IN {SEASON_SQL}
        ORDER BY g.game_date, g.game_id
        """
    ).df()


# ----------------------------------------------------------------- output ---


def _clean(obj):
    """Make results JSON-safe: NaN -> None, numpy -> Python."""
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if hasattr(obj, "item"):
        obj = obj.item()
    if isinstance(obj, float):
        return None if math.isnan(obj) else round(obj, 6)
    return obj


def save_results(name: str, results: dict) -> Path:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path = RESULTS_DIR / f"{name}.json"
    path.write_text(json.dumps(_clean(results), indent=2) + "\n")
    return path


def style() -> None:
    plt.rcParams.update({
        "figure.dpi": 100, "savefig.dpi": 200, "font.size": 10,
        "font.family": "DejaVu Sans",
        "axes.edgecolor": GRID, "axes.labelcolor": INK_2, "axes.titlecolor": INK,
        "axes.titlesize": 12, "axes.titleweight": "bold", "axes.titlelocation": "left",
        "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
        "axes.grid": True, "axes.grid.axis": "x", "grid.color": GRID, "grid.linewidth": 0.8,
        "xtick.color": INK_2, "ytick.color": INK, "ytick.left": False,
        "legend.frameon": False,
    })


def save_figure(fig, name: str, source_note: str) -> Path:
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    from matplotlib.ticker import NullFormatter

    for ax in fig.axes:  # log axes otherwise label minor ticks as 8x10^-1
        ax.xaxis.set_minor_formatter(NullFormatter())
    # Put the note just below everything drawn (tick labels, axis labels), not at a fixed y.
    renderer = fig.canvas.get_renderer()
    bottom = min(ax.get_tightbbox(renderer).transformed(fig.transFigure.inverted()).y0 for ax in fig.axes)
    fig.text(0.01, min(bottom - 0.02, -0.02), source_note, fontsize=7.5, color=INK_2, ha="left", va="top")
    path = FIGURES_DIR / f"{name}.png"
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return path


SOURCE_NOTE = ("Per100 · NBA regular seasons 2021-22 to 2025-26 · data: cdn.nba.com box scores, "
               "official NBA injury reports · 95% confidence intervals")
