"""Rebuild a box score from play-by-play when the CDN box score is broken.

In the 2021-22 → 2025-26 backfill, exactly one completed game had a box-score
file stuck at 'pregame' with a 0-0 score: 0022301104 (DET @ ATL, 2024-04-03).
The game's play-by-play is complete, so we rebuild the stats the project needs
from it:

- final score and number of periods
- per-player minutes (from who is on court between substitutions)
- per-player points, rebounds, assists, steals, blocks, turnovers, fouls
- team shooting totals

Plus-minus is not rebuilt (set to 0). The output has the same shape as a
cdn.nba.com box score, so `parse_boxscore` handles it unchanged. The method is
checked against real box scores in tests/test_pbp_repair.py.
"""

from __future__ import annotations

import copy
import re
from collections import defaultdict

_CLOCK = re.compile(r"PT(\d+)M([\d.]+)S")


def _seconds_left(clock: str) -> float:
    m, s = _CLOCK.fullmatch(clock).groups()
    return int(m) * 60 + float(s)


def _period_seconds(period: int) -> int:
    return 12 * 60 if period <= 4 else 5 * 60


def _iso_minutes(seconds: float) -> str:
    return f"PT{int(seconds // 60):02d}M{seconds % 60:05.2f}S"


def on_court_seconds(actions: list[dict]) -> dict[int, float]:
    """Seconds on court per player.

    A player is on court at the start of a period if their first event in the
    period is anything other than being subbed in (i.e. they are subbed out
    first, or record a stat first). Substitutions then switch them on and off.
    """
    by_period: dict[int, list[dict]] = defaultdict(list)
    for a in actions:
        by_period[a["period"]].append(a)

    total: dict[int, float] = defaultdict(float)
    for period, acts in by_period.items():
        length = _period_seconds(period)
        first_event: dict[int, str] = {}
        for a in acts:
            pid = a.get("personId") or 0
            if pid and a.get("teamId") and pid not in first_event:
                first_event[pid] = "in" if a["actionType"] == "substitution" and a["subType"] == "in" else "other"
        on_since = {pid: float(length) for pid, kind in first_event.items() if kind == "other"}
        for a in acts:
            if a["actionType"] != "substitution":
                continue
            pid, left = a["personId"], _seconds_left(a["clock"])
            if a["subType"] == "out" and pid in on_since:
                total[pid] += on_since.pop(pid) - left
            elif a["subType"] == "in":
                on_since[pid] = left
        for pid, since in on_since.items():
            total[pid] += since  # on court until the period ended (clock 0)
    return dict(total)


def boxscore_from_pbp(shell: dict, actions: list[dict]) -> dict:
    """Fill a 'pregame' box-score shell with stats rebuilt from play-by-play."""
    game = copy.deepcopy(shell)
    last = actions[-1]
    game["gameStatus"] = 3
    game["gameStatusText"] = "Final (rebuilt from play-by-play)"
    game["period"] = max(a["period"] for a in actions)
    game["homeTeam"]["score"] = int(last["scoreHome"])
    game["awayTeam"]["score"] = int(last["scoreAway"])

    secs = on_court_seconds(actions)
    pstats: dict[int, dict] = defaultdict(lambda: defaultdict(float))
    tstats: dict[int, dict] = defaultdict(lambda: defaultdict(float))
    for a in actions:
        pid, tid, kind = a.get("personId"), a.get("teamId"), a["actionType"]
        if not tid:
            continue
        p, t = pstats[pid], tstats[tid]
        made = a.get("shotResult") == "Made"
        if kind in ("2pt", "3pt"):
            t["fieldGoalsAttempted"] += 1
            t["fieldGoalsMade"] += made
            if kind == "3pt":
                t["threePointersAttempted"] += 1
                t["threePointersMade"] += made
            p["points"] += made * (3 if kind == "3pt" else 2)
            if made and a.get("assistPersonId"):
                pstats[a["assistPersonId"]]["assists"] += 1
                t["assists"] += 1
            if a.get("blockPersonId"):
                pstats[a["blockPersonId"]]["blocks"] += 1
        elif kind == "freethrow":
            t["freeThrowsAttempted"] += 1
            t["freeThrowsMade"] += made
            p["points"] += made
        elif kind == "rebound" and pid:
            p["reboundsTotal"] += 1
            key = "reboundsOffensive" if a.get("subType") == "offensive" else "reboundsDefensive"
            t[key] += 1
        elif kind == "steal":
            p["steals"] += 1
        elif kind == "turnover":
            t["turnoversTotal"] += 1
            if pid:
                p["turnovers"] += 1
        elif kind == "foul" and pid:
            p["foulsPersonal"] += 1

    for side in ("homeTeam", "awayTeam"):
        team = game[side]
        ts = tstats[team["teamId"]]
        team["statistics"] = {
            k: int(ts[k])
            for k in (
                "fieldGoalsAttempted", "fieldGoalsMade", "threePointersAttempted", "threePointersMade",
                "freeThrowsAttempted", "freeThrowsMade", "reboundsOffensive", "reboundsDefensive",
                "assists", "turnoversTotal",
            )
        }
        team_secs = 0.0
        for player in team["players"]:
            pid = player["personId"]
            s = secs.get(pid, 0.0)
            team_secs += s
            player["played"] = "1" if s > 0 or pid in pstats else "0"
            st = pstats.get(pid, {})
            player["statistics"] = {
                "minutes": _iso_minutes(s),
                "points": int(st.get("points", 0)),
                "reboundsTotal": int(st.get("reboundsTotal", 0)),
                "assists": int(st.get("assists", 0)),
                "steals": int(st.get("steals", 0)),
                "blocks": int(st.get("blocks", 0)),
                "turnovers": int(st.get("turnovers", 0)),
                "foulsPersonal": int(st.get("foulsPersonal", 0)),
                "plusMinusPoints": 0.0,
            }
        team["statistics"]["minutes"] = _iso_minutes(team_secs)
    return game
