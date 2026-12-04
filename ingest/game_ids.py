"""Enumerate candidate NBA game IDs for a season.

stats.nba.com (which lists past games) is blocked from cloud IPs and the CDN
only publishes the *current* season's schedule, so past games are found by
trying every ID that the NBA's numbering scheme allows. IDs that do not exist
return 403 from the CDN and are skipped.

Format: ``00TYYxxxxx`` where T is the season type and YY the season's start year.
- Regular season ``002YY0NNNN``: NNNN = 0001..1230 (includes NBA Cup group and
  knockout games, which count in the standings)
- Play-in ``005YY00RS1``: round 1 (series 0-3) and round 2 (series 0-1), one game
- Playoffs ``004YY00RSG``: round R 1-4, series S, game G 1-7
- NBA Cup final ``006YY00001``: from 2023-24; does not count in the standings
"""

from __future__ import annotations

from .common import season_code

REGULAR_SEASON_GAMES = 1230
PLAYOFF_SERIES_PER_ROUND = {1: 8, 2: 4, 3: 2, 4: 1}


def regular_season_ids(season: str) -> list[str]:
    yy = season_code(season)
    return [f"002{yy}0{n:04d}" for n in range(1, REGULAR_SEASON_GAMES + 1)]


def playin_ids(season: str) -> list[str]:
    yy = season_code(season)
    return [f"005{yy}001{s}1" for s in range(4)] + [f"005{yy}002{s}1" for s in range(2)]


def playoff_ids(season: str) -> list[str]:
    yy = season_code(season)
    return [
        f"004{yy}00{r}{s}{g}"
        for r, n_series in PLAYOFF_SERIES_PER_ROUND.items()
        for s in range(n_series)
        for g in range(1, 8)
    ]


def cup_final_ids(season: str) -> list[str]:
    yy = season_code(season)
    return [f"006{yy}00001"] if int(yy) >= 23 else []


def candidate_ids(season: str) -> list[str]:
    """Every ID that could exist for a completed season, in a stable order."""
    return regular_season_ids(season) + cup_final_ids(season) + playin_ids(season) + playoff_ids(season)
