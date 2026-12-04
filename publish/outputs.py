"""Build the small JSON files the Per100 site reads (outputs/). Format: docs/json_format.md.

    outputs/meta.json            when and how the data was last updated, warnings
    outputs/tonight.json         tonight's games with both teams' fatigue and injuries
    outputs/teams.json           one line per team: season fatigue summary
    outputs/teams/<TRI>.json     a team's season: every game (played and upcoming) with
                                 its fatigue, result and venue coordinates (travel map)
    outputs/findings.json        headline numbers from the analysis (Phases 3-4)

Only meta.json carries a timestamp, so a run that changes nothing else leaves the other
files byte-identical and git records no change for them.

Usage: python -m publish.outputs [--date 2026-12-04] [--run manual]
"""

from __future__ import annotations

import argparse
import json
import logging
import math
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

from ingest.common import CURRENT_SEASON, REPO_ROOT, STATIC_DIR
from transform.fatigue_index import load_weights, score_teams
from transform.injury_events import normalize_name, reason_category
from transform.upcoming import player_workload, score_upcoming

log = logging.getLogger(__name__)

OUT_DIR = REPO_ROOT / "outputs"
SCHEMA_VERSION = 1
RESULTS = REPO_ROOT / "analysis" / "results"
FACTORS = {  # score_teams column -> label shown on the site
    "pts_b2b": "Back-to-back",
    "pts_three_in_four": "3rd game in 4 nights",
    "pts_tz_abs": "Time zones crossed",
    "pts_altitude_gain_1000ft": "Altitude gain",
}
INJURY_STATUSES = ("Out", "Doubtful", "Questionable")
WORKLOAD_PLAYERS = 5   # top players by minutes per game shown per team


# ---------------------------------------------------------------- helpers ---


def clean(obj):
    """JSON-safe: NaN/NA -> None, numpy/pandas scalars -> Python, floats rounded."""
    if isinstance(obj, dict):
        return {k: clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [clean(v) for v in obj]
    if obj is pd.NA or obj is pd.NaT:
        return None
    if hasattr(obj, "item"):
        obj = obj.item()
    if isinstance(obj, float):
        return None if math.isnan(obj) else round(obj, 2) + 0.0
    if isinstance(obj, datetime):  # includes pd.Timestamp; midnight values are plain dates
        return obj.date().isoformat() if obj.time() == datetime.min.time() else obj.isoformat()
    if isinstance(obj, date):
        return obj.isoformat()
    return obj


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(clean(data), separators=(",", ":"), ensure_ascii=False) + "\n")


def breakdown(row) -> list[dict]:
    return [{"factor": label, "points": row[col]} for col, label in FACTORS.items()
            if col in row and row[col] and row[col] < 0]


def team_names() -> dict[int, str]:
    t = pd.read_csv(STATIC_DIR / "teams.csv")
    return dict(zip(t.team_id, t.team_name))


def _b(v):
    return None if v is None or (isinstance(v, float) and math.isnan(v)) or v is pd.NA else bool(v)


# ---------------------------------------------------------------- tonight ---


def team_block(row, names: dict, injuries: pd.DataFrame, workload: pd.DataFrame) -> dict:
    inj = injuries[injuries.team == names.get(row.team_id)] if not injuries.empty else injuries
    wl = workload[workload.team_id == row.team_id] if not workload.empty else workload
    if not inj.empty and not wl.empty:  # players ruled out tonight are not shown
        out = set(inj[inj.status == "Out"].player_name.map(normalize_name))
        wl = wl[~wl.player_name.map(normalize_name).isin(out)]
    wl = wl.head(WORKLOAD_PLAYERS)
    return {
        "team_id": row.team_id, "team": row.team, "name": names.get(row.team_id),
        "fatigue_index": row.fatigue_index, "fatigue_points": row.fatigue_points,
        "breakdown": breakdown(row),
        "days_rest": None if pd.isna(row.days_rest) else int(row.days_rest),
        "b2b": _b(row.b2b), "b2b_type": row.b2b_type if isinstance(row.b2b_type, str) else None,
        "three_in_four": _b(row.three_in_four),
        "road_streak": None if pd.isna(row.road_streak) else int(row.road_streak),
        "travel_miles": row.travel_miles, "tz_change_h": row.tz_change_h,
        "altitude_change_ft": row.altitude_change_ft,
        "injuries": [{"player": r.player_name, "status": r.status, "category": r.category,
                      "reason": r.reason} for r in inj.itertuples()],
        "workload": [{"player": r.player_name, "min_last_7d": r.min_last_7d,
                      "usual_week_min": r.typical_min_last_7d, "games_last_7d": r.games_last_7d}
                     for r in wl.itertuples() if not pd.isna(r.role_minutes)],
    }


def tonight(con, day: date, weights: dict, names: dict) -> tuple[dict, pd.DataFrame]:
    feats = score_upcoming(con, day, 1, weights)
    injuries = pd.DataFrame()
    report_ts = None
    if "injury_latest" in {r[0] for r in con.sql("SELECT view_name FROM duckdb_views()").fetchall()}:
        latest = con.sql("SELECT * FROM injury_latest").df()
        if not latest.empty:
            report_ts = latest.report_ts_et.max()
            injuries = latest[(pd.to_datetime(latest.game_date).dt.date == day)
                              & latest.status.isin(INJURY_STATUSES) & latest.player_name.notna()]
            injuries = injuries.assign(category=injuries.reason.map(reason_category))
            injuries = injuries[injuries.category != "g_league"]  # two-way assignments, not absences
    games = []
    if not feats.empty:
        workload = player_workload(con, day, feats.team_id.unique().tolist(), weights)
        for gid, g in feats.groupby("game_id", sort=False):
            home, away = g[g.is_home].iloc[0], g[~g.is_home].iloc[0]
            games.append({
                "game_id": gid, "tipoff_utc": home.tipoff_utc,
                "arena": home.arena_name, "city": home.arena_city,
                "neutral_site": not bool(home.at_home), "venue_assumed": bool(home.venue_assumed),
                "home": team_block(home, names, injuries, workload),
                "away": team_block(away, names, injuries, workload),
                # expected effect of fatigue on the home margin: positive = home has the rest edge
                "rest_edge_points": home.fatigue_points - away.fatigue_points,
            })
    board = {"schema_version": SCHEMA_VERSION, "date": day,
             "injury_report_et": report_ts, "games": games}
    return board, feats


# ------------------------------------------------------------------ teams ---


def season_games(con, weights: dict, today: date) -> pd.DataFrame:
    """Every current-season game per team: played (with result) and upcoming."""
    played = con.sql(f"""
        SELECT f.*, t.pts, t.opp_pts, t.margin, t.win, v.lat, v.lon,
               g.arena_name, g.arena_city, 'final' AS status
        FROM team_game_features f
        JOIN team_games t USING (game_id, team_id)
        JOIN games g USING (game_id)
        JOIN venues v ON v.arena_id = g.arena_id
        WHERE f.season = '{CURRENT_SEASON}'
    """).df()
    played = pd.concat([played, score_teams(played, weights)], axis=1)
    up = score_upcoming(con, today, 400, weights)
    if not up.empty:
        coords = con.sql("SELECT site_id, any_value(lat) AS lat, any_value(lon) AS lon FROM venues GROUP BY 1").df()
        up = up.merge(coords, on="site_id", how="left").assign(status="upcoming")
    df = pd.concat([played, up], ignore_index=True)
    return df.sort_values(["team", "tipoff_utc"]).reset_index(drop=True)


def team_file(team: str, g: pd.DataFrame, names: dict) -> dict:
    tid = int(g.team_id.iloc[0])
    final = g[g.status == "final"]
    b2b = final[final.b2b.fillna(False).astype(bool)]
    games = [{
        "game_id": r.game_id, "date": r.game_date, "tipoff_utc": r.tipoff_utc, "status": r.status,
        "opp": r.opp_team, "home": bool(r.is_home), "at_home": bool(r.at_home),
        "arena": r.arena_name, "city": r.arena_city, "lat": r.lat, "lon": r.lon,
        "venue_assumed": bool(r.venue_assumed) if isinstance(r.venue_assumed, (bool, int)) else False,
        "result": None if r.status != "final" else ("W" if r.win else "L"),
        "pts": None if r.status != "final" else int(r.pts),
        "opp_pts": None if r.status != "final" else int(r.opp_pts),
        "days_rest": None if pd.isna(r.days_rest) else int(r.days_rest), "b2b": _b(r.b2b),
        "three_in_four": _b(r.three_in_four), "travel_miles": r.travel_miles,
        "tz_change_h": r.tz_change_h, "altitude_change_ft": r.altitude_change_ft,
        "fatigue_index": r.fatigue_index, "fatigue_points": r.fatigue_points,
    } for r in g.itertuples()]
    return {
        "schema_version": SCHEMA_VERSION, "season": CURRENT_SEASON,
        "team_id": tid, "team": team, "name": names.get(tid),
        "summary": summary(g),
        "record_on_b2b": f"{int(b2b.win.sum())}-{int((~b2b.win.astype(bool)).sum())}",
        "games": games,
    }


def summary(g: pd.DataFrame) -> dict:
    final, up = g[g.status == "final"], g[g.status == "upcoming"]
    is_b2b = g.b2b.fillna(False).astype(bool)
    return {
        "games_played": len(final), "games_left": len(up),
        "b2b_played": int(is_b2b[g.status == "final"].sum()),
        "b2b_left": int(is_b2b[g.status == "upcoming"].sum()),
        "miles_so_far": round(float(final.travel_miles.fillna(0).sum())),
        "miles_left": round(float(up.travel_miles.fillna(0).sum())),
        "avg_fatigue_index_so_far": float(final.fatigue_index.mean()) if len(final) else None,
        "avg_fatigue_index_left": float(up.fatigue_index.mean()) if len(up) else None,
    }


# --------------------------------------------------------------- findings ---


def findings() -> dict:
    q1 = json.loads((RESULTS / "q1_injuries.json").read_text())
    q2 = json.loads((RESULTS / "q2_margin.json").read_text())
    q3 = json.loads((RESULTS / "q3_rest_mismatch.json").read_text())
    fi = json.loads((RESULTS / "fatigue_index.json").read_text())
    rates = {r["group"]: r for r in q1["rates"]}
    c2 = q2["model"]["coefficients"]
    edge = q3["groups"]["All rest-mismatch games"]
    return {
        "schema_version": SCHEMA_VERSION,
        "sample": "NBA regular seasons 2021-22 to 2025-26",
        "headlines": [
            {"id": "b2b_margin", "value": c2["b2b_diff"]["points"], "lo": c2["b2b_diff"]["lo"],
             "hi": c2["b2b_diff"]["hi"], "unit": "points of margin",
             "text": "A back-to-back costs a team about this many points, after team quality."},
            {"id": "rest_edge", "value": 100 * edge["edge"], "lo": 100 * edge["edge_lo"],
             "hi": 100 * edge["edge_hi"], "unit": "percentage points",
             "text": "In rest-mismatch games the rested team wins this much more often than expected."},
            {"id": "b2b_injury_rr", "value": rates["road_b2b"]["risk_ratio_adjusted"]["ratio"],
             "lo": rates["road_b2b"]["risk_ratio_adjusted"]["lo"],
             "hi": rates["road_b2b"]["risk_ratio_adjusted"]["hi"], "unit": "risk ratio",
             "text": "New injuries after road back-to-backs vs other games (1 = no difference)."},
        ],
        "index": {"weights_points": fi["team"]["weights"], "cap_points": fi["team"]["cap_points"],
                  "fit_seasons": fi["fit_seasons"], "test_season": fi["test_season"],
                  "test_calibration_slope": fi["validation"]["team"]["calibration_slope"],
                  "test_calibration_slope_ci": fi["validation"]["team"]["calibration_slope_ci"]},
        "counts": {"games": q2["n_games"], "player_games": q1["n_player_games"],
                   "new_injuries": q1["new_injuries"], "rest_mismatch_games": q3["n_mismatch"]},
    }


# -------------------------------------------------------------------- run ---


def build(day: date, run: str = "manual", warnings: list[str] | None = None) -> dict:
    from transform.db import connect

    con = connect()
    weights = load_weights()
    names = team_names()
    board, _ = tonight(con, day, weights, names)
    write_json(OUT_DIR / "tonight.json", board)

    games = season_games(con, weights, day)
    assumed = games[games.get("venue_assumed", pd.Series(False, index=games.index)).fillna(False).astype(bool)]
    warnings = (warnings or []) + sorted({
        f"{r.game_date:%Y-%m-%d} {r.game_id}: arena '{r.arena_name}, {r.arena_city}' is not in venues.csv yet "
        "(home arena assumed until the game is played; then add it, see docs/automation.md)"
        for r in assumed.itertuples()})
    index = []
    for team, g in games.groupby("team"):
        data = team_file(team, g, names)
        write_json(OUT_DIR / "teams" / f"{team}.json", data)
        index.append({"team_id": data["team_id"], "team": team, "name": data["name"], **data["summary"],
                      "record_on_b2b": data["record_on_b2b"]})
    write_json(OUT_DIR / "teams.json", {"schema_version": SCHEMA_VERSION, "season": CURRENT_SEASON,
                                        "teams": sorted(index, key=lambda t: t["team"])})
    write_json(OUT_DIR / "findings.json", findings())

    last = con.sql(f"SELECT max(game_date) FROM games WHERE season = '{CURRENT_SEASON}'").fetchall()[0][0]
    meta = {
        "schema_version": SCHEMA_VERSION,
        "generated_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "run": run, "season": CURRENT_SEASON, "board_date": day,
        "games_through": last, "injury_report_et": board["injury_report_et"],
        "games_tonight": len(board["games"]),
        "warnings": warnings,
    }
    write_json(OUT_DIR / "meta.json", meta)
    log.info("outputs: %d games tonight, %d team files", len(board["games"]), len(index))
    return meta


def main() -> None:
    from zoneinfo import ZoneInfo

    parser = argparse.ArgumentParser(description="Build outputs/*.json for the site.")
    parser.add_argument("--date", type=date.fromisoformat, help="board date (default: today in ET)")
    parser.add_argument("--run", default="manual")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    build(args.date or datetime.now(ZoneInfo("America/New_York")).date(), args.run)


if __name__ == "__main__":
    main()
