"""Phase 0 feasibility probe: which free NBA data sources can this machine reach?

Runs a fixed list of checks, prints a pass/fail table, and writes the results to
JSON (and to the GitHub Actions step summary when running in CI). It never
stores the fetched data; it only records whether each call worked and a short
detail string (row counts, HTTP status, error type).

Usage:
    python -m ingest.probe_sources --out probe_results.json

The script always exits 0: a failed source is a finding, not a crash. The
workflow decides what to do with the results.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import socket
import time
import traceback
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable
from zoneinfo import ZoneInfo

import requests

TIMEOUT = 30  # seconds per HTTP call
EASTERN = ZoneInfo("America/New_York")

# Browser-like headers. cdn.nba.com and the injury PDF host reject some default
# python User-Agents; these are the same headers nba_api sends.
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nba.com/",
    "Origin": "https://www.nba.com",
}

CDN = "https://cdn.nba.com/static/json"
# Opening night 2021-22: Nets at Bucks, 2021-10-19.
PAST_GAME_ID = "0022100001"
# One regular-season game from each completed season in the window, to check
# that the CDN box-score archive covers the full history (not just 2021-22).
ARCHIVE_SAMPLE_IDS = {
    "2022-23": "0022200500",
    "2023-24": "0022300500",
    "2024-25": "0022400500",
    "2025-26": "0022500500",
}


@dataclass
class Result:
    name: str
    group: str  # "required" checks answer the plan; "extra" checks inform the recommendation
    ok: bool
    detail: str
    seconds: float
    expected_fail: bool = False


@dataclass
class Context:
    """Values discovered by earlier checks and reused by later ones."""

    schedule: dict | None = None
    current_game_id: str | None = None
    extras: dict = field(default_factory=dict)


def get_json(url: str) -> dict:
    resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
    resp.raise_for_status()
    return resp.json()


# ---------------------------------------------------------------- checks ---


def check_scoreboard(ctx: Context) -> str:
    """Today's scoreboard through nba_api.live (cdn.nba.com)."""
    from nba_api.live.nba.endpoints import scoreboard

    data = scoreboard.ScoreBoard(timeout=TIMEOUT).get_dict()["scoreboard"]
    games = data["games"]
    return f"gameDate={data['gameDate']}, games={len(games)}"


def check_schedule(ctx: Context) -> str:
    """Static full-season schedule file on the CDN."""
    data = get_json(f"{CDN}/staticData/scheduleLeagueV2.json")
    league = data["leagueSchedule"]
    games = [g for d in league["gameDates"] for g in d["games"]]
    ctx.schedule = data
    return f"season={league['seasonYear']}, games={len(games)}"


def _latest_final_game_id(ctx: Context) -> str:
    """Most recent completed regular-season game in the current schedule."""
    if ctx.schedule is None:
        raise RuntimeError("schedule check failed, no game id to test")
    finals = [
        g
        for d in ctx.schedule["leagueSchedule"]["gameDates"]
        for g in d["games"]
        if g.get("gameStatus") == 3 and g["gameId"].startswith("002")
    ]
    if not finals:
        raise RuntimeError("no completed regular-season games in schedule yet")
    return max(finals, key=lambda g: g["gameDateTimeUTC"])["gameId"]


def _boxscore_summary(game_id: str) -> str:
    from nba_api.live.nba.endpoints import boxscore

    game = boxscore.BoxScore(game_id, timeout=TIMEOUT).get_dict()["game"]
    players = len(game["homeTeam"]["players"]) + len(game["awayTeam"]["players"])
    return (
        f"{game['awayTeam']['teamTricode']}@{game['homeTeam']['teamTricode']} "
        f"{game['gameTimeUTC'][:10]} "
        f"{game['awayTeam']['score']}-{game['homeTeam']['score']}, players={players}, "
        f"arena={game.get('arena', {}).get('arenaName')}"
    )


def check_boxscore_current(ctx: Context) -> str:
    """Box score of the latest completed game this season."""
    ctx.current_game_id = _latest_final_game_id(ctx)
    return f"{ctx.current_game_id}: {_boxscore_summary(ctx.current_game_id)}"


def check_boxscore_past(ctx: Context) -> str:
    """Box score from 2021-22 (opening night)."""
    return f"{PAST_GAME_ID}: {_boxscore_summary(PAST_GAME_ID)}"


def check_injury_report(ctx: Context) -> str:
    """Latest official injury report PDF via nbainjuries (needs Java for tabula)."""
    from nbainjuries import injury

    # Reports are published on a schedule in US Eastern time. Walk back from
    # now in 15-minute steps (the post-Dec-2025 cadence) until one exists.
    now_et = datetime.now(EASTERN).replace(tzinfo=None, second=0, microsecond=0)
    ts = now_et.replace(minute=(now_et.minute // 15) * 15)
    for _ in range(4 * 36):  # up to 36 hours back
        if injury.check_reportvalid(ts):
            df = injury.get_reportdata(ts, return_df=True)
            return (
                f"report={ts:%Y-%m-%d %I:%M%p} ET, rows={len(df)}, "
                f"columns={list(df.columns)}"
            )
        ts -= timedelta(minutes=15)
    raise RuntimeError("no injury report found in the last 36 hours")


def check_injury_report_past(ctx: Context) -> str:
    """A 2021-22 injury report, to confirm the archive is reachable."""
    from nbainjuries import injury

    ts = datetime(2022, 1, 10, 17, 0)  # 5 p.m. ET report on a regular game day
    df = injury.get_reportdata(ts, return_df=True)
    return f"report={ts:%Y-%m-%d %I%p} ET, rows={len(df)}"


def check_stats_api(ctx: Context) -> str:
    """One stats.nba.com call. Expected to fail from cloud/CI IP ranges."""
    from nba_api.stats.endpoints import leaguegamelog

    df = leaguegamelog.LeagueGameLog(
        season="2021-22", player_or_team_abbreviation="T", timeout=TIMEOUT
    ).get_data_frames()[0]
    return f"team game log 2021-22 rows={len(df)}"


def check_pbp_past(ctx: Context) -> str:
    """Extra: 2021-22 play-by-play on the CDN (useful for in-game injury timing)."""
    data = get_json(f"{CDN}/liveData/playbyplay/playbyplay_{PAST_GAME_ID}.json")
    return f"actions={len(data['game']['actions'])}"


def check_archive_coverage(ctx: Context) -> str:
    """Extra: one box score from each completed season 2022-23 to 2025-26."""
    found = {}
    for season, gid in ARCHIVE_SAMPLE_IDS.items():
        try:
            game = get_json(f"{CDN}/liveData/boxscore/boxscore_{gid}.json")["game"]
            found[season] = game["gameTimeUTC"][:10]
        except Exception as exc:  # noqa: BLE001 - record and continue
            found[season] = f"FAIL {type(exc).__name__}"
    if any(v.startswith("FAIL") for v in found.values()):
        raise RuntimeError(json.dumps(found))
    return json.dumps(found)


CHECKS: list[tuple[str, str, Callable[[Context], str], bool]] = [
    # (name, group, function, expected_fail)
    ("cdn scoreboard (today)", "required", check_scoreboard, False),
    ("cdn season schedule", "required", check_schedule, False),
    ("cdn box score (current season)", "required", check_boxscore_current, False),
    ("cdn box score (2021-22)", "required", check_boxscore_past, False),
    ("injury report (latest)", "required", check_injury_report, False),
    ("stats.nba.com leaguegamelog", "required", check_stats_api, True),
    ("injury report (2021-22)", "extra", check_injury_report_past, False),
    ("cdn play-by-play (2021-22)", "extra", check_pbp_past, False),
    ("cdn box score archive 2022-26", "extra", check_archive_coverage, False),
]


def run() -> tuple[list[Result], dict]:
    ctx = Context()
    results = []
    for name, group, fn, expected_fail in CHECKS:
        start = time.monotonic()
        try:
            detail, ok = fn(ctx), True
        except Exception as exc:  # noqa: BLE001 - every failure is a finding
            last = traceback.format_exception_only(type(exc), exc)[-1].strip()
            detail, ok = last[:300], False
        results.append(
            Result(name, group, ok, detail, round(time.monotonic() - start, 1), expected_fail)
        )
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}", flush=True)
    meta = {
        "run_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "runner": "github-actions" if os.getenv("GITHUB_ACTIONS") else "other",
        "hostname": socket.gethostname(),
        "python": platform.python_version(),
    }
    return results, meta


def to_markdown(results: list[Result], meta: dict) -> str:
    lines = [
        f"### Source feasibility probe ({meta['runner']}, {meta['run_at_utc']})",
        "",
        "| Result | Check | Group | Seconds | Detail |",
        "|---|---|---|---|---|",
    ]
    for r in results:
        mark = "PASS" if r.ok else ("FAIL (expected)" if r.expected_fail else "FAIL")
        detail = r.detail.replace("|", "\\|")
        lines.append(f"| {mark} | {r.name} | {r.group} | {r.seconds} | {detail} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default="probe_results.json", help="JSON results path")
    args = parser.parse_args()

    results, meta = run()
    with open(args.out, "w") as fh:
        json.dump({"meta": meta, "results": [asdict(r) for r in results]}, fh, indent=2)

    summary = os.getenv("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as fh:
            fh.write(to_markdown(results, meta))
    print()
    print(to_markdown(results, meta))


if __name__ == "__main__":
    main()
