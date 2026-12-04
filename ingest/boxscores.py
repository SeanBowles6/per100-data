"""Turn cdn.nba.com box-score JSON into rows for games, team_games and player_games.

Parsing is pure (dict in, rows out) so it can be unit-tested against a saved
fixture without the network.
"""

from __future__ import annotations

import re
from datetime import date

from .common import SEASON_TYPES, season_from_game_id

_ISO_MINUTES = re.compile(r"PT(?:(\d+)M)?(?:([\d.]+)S)?")


def parse_minutes(value: str | None) -> float:
    """'PT31M16.00S' -> 31.267 (minutes as a decimal). Empty -> 0.0."""
    if not value:
        return 0.0
    m = _ISO_MINUTES.fullmatch(value)
    if not m:
        raise ValueError(f"unrecognised minutes value: {value!r}")
    mins, secs = m.groups()
    return int(mins or 0) + float(secs or 0) / 60


def game_date_et(game: dict) -> date:
    """Calendar date of the game in US Eastern time (the NBA's 'game day')."""
    return date.fromisoformat(game["gameEt"][:10])


def parse_boxscore(game: dict) -> tuple[dict, list[dict], list[dict]]:
    """Return (game_row, team_game_rows, player_game_rows) for one final game."""
    gid = game["gameId"]
    arena = game.get("arena") or {}
    home, away = game["homeTeam"], game["awayTeam"]
    gdate = game_date_et(game)
    season = season_from_game_id(gid)

    game_row = {
        "game_id": gid,
        "season": season,
        "season_type": SEASON_TYPES[gid[:3]],
        "game_date": gdate,
        "tipoff_utc": game["gameTimeUTC"],
        "home_team_id": home["teamId"],
        "away_team_id": away["teamId"],
        "home_team": home["teamTricode"],
        "away_team": away["teamTricode"],
        "home_pts": home["score"],
        "away_pts": away["score"],
        "periods": game["period"],
        "arena_id": arena.get("arenaId"),
        "arena_name": arena.get("arenaName"),
        "arena_city": arena.get("arenaCity"),
        "arena_timezone": arena.get("arenaTimezone"),
        "attendance": game.get("attendance"),
    }

    team_rows, player_rows = [], []
    for team, opp, is_home in ((home, away, True), (away, home, False)):
        s = team["statistics"]
        team_rows.append(
            {
                "game_id": gid,
                "season": season,
                "season_type": game_row["season_type"],
                "game_date": gdate,
                "team_id": team["teamId"],
                "team": team["teamTricode"],
                "opp_team_id": opp["teamId"],
                "opp_team": opp["teamTricode"],
                "is_home": is_home,
                "pts": team["score"],
                "opp_pts": opp["score"],
                "margin": team["score"] - opp["score"],
                "win": team["score"] > opp["score"],
                "fga": s["fieldGoalsAttempted"],
                "fgm": s["fieldGoalsMade"],
                "fg3a": s["threePointersAttempted"],
                "fg3m": s["threePointersMade"],
                "fta": s["freeThrowsAttempted"],
                "ftm": s["freeThrowsMade"],
                "oreb": s["reboundsOffensive"],
                "dreb": s["reboundsDefensive"],
                "ast": s["assists"],
                "tov": s["turnoversTotal"],
                "minutes": parse_minutes(s["minutes"]),
            }
        )
        for p in team["players"]:
            ps = p.get("statistics", {})
            player_rows.append(
                {
                    "game_id": gid,
                    "season": season,
                    "season_type": game_row["season_type"],
                    "game_date": gdate,
                    "team_id": team["teamId"],
                    "team": team["teamTricode"],
                    "player_id": p["personId"],
                    "player_name": p["name"],
                    "status": p["status"],
                    "played": p.get("played") == "1",
                    "starter": p.get("starter") == "1",
                    "not_playing_reason": p.get("notPlayingReason"),
                    "not_playing_description": (p.get("notPlayingDescription") or "").strip() or None,
                    "minutes": parse_minutes(ps.get("minutes")),
                    "pts": ps.get("points", 0),
                    "reb": ps.get("reboundsTotal", 0),
                    "ast": ps.get("assists", 0),
                    "stl": ps.get("steals", 0),
                    "blk": ps.get("blocks", 0),
                    "tov": ps.get("turnovers", 0),
                    "pf": ps.get("foulsPersonal", 0),
                    "plus_minus": ps.get("plusMinusPoints", 0.0),
                }
            )
    return game_row, team_rows, player_rows
