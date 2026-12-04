"""Download box scores and write games / team_games / player_games Parquet files.

Past seasons: every candidate game ID is tried (see game_ids.py).
Current season: completed games are taken from the CDN schedule file, and the
full schedule (including future games) is written to data/schedule/.

Output layout (one file per season, so a single season can be rebuilt alone):
    data/games/2021-22.parquet
    data/team_games/2021-22.parquet
    data/player_games/2021-22.parquet
    data/schedule/2026-27.parquet        (current season only)

Usage:
    python -m ingest.backfill_games --seasons 2021-22 2022-23
    python -m ingest.backfill_games --seasons 2026-27          # current season
    python -m ingest.backfill_games --all
"""

from __future__ import annotations

import argparse
import gzip
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import pandas as pd

from .boxscores import parse_boxscore
from .common import CDN, CURRENT_SEASON, DATA_DIR, SEASON_TYPES, SEASONS, STATIC_DIR, CdnClient
from .game_ids import candidate_ids
from .pbp_repair import boxscore_from_pbp

log = logging.getLogger(__name__)

_local = threading.local()


def _client(min_interval: float) -> CdnClient:
    if not hasattr(_local, "client"):
        _local.client = CdnClient(min_interval=min_interval)
    return _local.client


def fetch_boxscores(
    game_ids: list[str], workers: int = 4, min_interval: float = 0.5, cache_dir: Path | None = None
) -> list[dict]:
    """Fetch box scores in parallel; missing IDs are dropped. Optionally cache raw JSON."""

    def one(gid: str) -> dict | None:
        cached = cache_dir / f"{gid}.json.gz" if cache_dir else None
        if cached and cached.exists():
            return json.loads(gzip.decompress(cached.read_bytes()))
        game = _client(min_interval).boxscore(gid)
        if game is not None and cached:
            cached.write_bytes(gzip.compress(json.dumps(game).encode()))
        return game

    if cache_dir:
        cache_dir.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        games = list(pool.map(one, game_ids))
    return [g for g in games if g is not None]


def repair_unfinished(games: list[dict], client: CdnClient | None = None) -> list[dict]:
    """Rebuild box scores that are stuck before 'final' for games already played.

    The game counts as played if its play-by-play ends with a 'game end' action.
    Games that genuinely have not finished are left alone (and later skipped).
    """
    client = client or CdnClient()
    out = []
    for game in games:
        if game.get("gameStatus") != 3:
            pbp = client.get_json(f"{CDN}/liveData/playbyplay/playbyplay_{game['gameId']}.json")
            actions = pbp["game"]["actions"] if pbp else []
            if actions and actions[-1]["actionType"] == "game" and actions[-1]["subType"] == "end":
                log.warning("%s: box score not final; rebuilt from play-by-play", game["gameId"])
                game = boxscore_from_pbp(game, actions)
        out.append(game)
    return out


def schedule_frame(league_schedule: dict) -> pd.DataFrame:
    """Current-season schedule: one row per game, including games not yet played."""
    rows = []
    for day in league_schedule["gameDates"]:
        for g in day["games"]:
            if g["gameId"][:3] not in SEASON_TYPES:
                continue  # preseason / All-Star
            rows.append(
                {
                    "game_id": g["gameId"],
                    "season": league_schedule["seasonYear"],
                    "season_type": SEASON_TYPES[g["gameId"][:3]],
                    "game_date": date.fromisoformat(g["gameDateTimeEst"][:10]),
                    "tipoff_utc": g["gameDateTimeUTC"],
                    "game_status": g["gameStatus"],  # 1 scheduled, 2 live, 3 final
                    "home_team_id": g["homeTeam"]["teamId"],
                    "away_team_id": g["awayTeam"]["teamId"],
                    "home_team": g["homeTeam"]["teamTricode"],
                    "away_team": g["awayTeam"]["teamTricode"],
                    "arena_name": g["arenaName"],
                    "arena_city": g["arenaCity"],
                    "is_neutral": bool(g.get("isNeutral")),
                }
            )
    return pd.DataFrame(rows)


def apply_corrections(player_rows: list[dict]) -> int:
    """Apply documented fixes from ingest/static/corrections.csv. Returns rows changed."""
    fixes = pd.read_csv(STATIC_DIR / "corrections.csv", comment="#", dtype={"game_id": str})
    fixes = fixes.dropna(subset=["player_id", "corrected_value"])
    lookup = {(r.game_id, int(r.player_id), r.column): float(r.corrected_value) for r in fixes.itertuples()}
    changed = 0
    for row in player_rows:
        for (gid, pid, col), value in lookup.items():
            if row["game_id"] == gid and row["player_id"] == pid:
                row[col] = int(value) if isinstance(row[col], int) else value  # keep ids integer
                changed += 1
    return changed


SORT_KEYS = {
    "games": ["game_date", "game_id"],
    "team_games": ["game_date", "game_id", "is_home"],
    "player_games": ["game_date", "game_id", "team_id", "player_id"],
}


def parse_games(games: list[dict]) -> dict[str, pd.DataFrame]:
    """Parse final box scores into the three tables (documented corrections applied)."""
    game_rows, team_rows, player_rows = [], [], []
    for game in games:
        if game.get("gameStatus") != 3:
            continue  # only final games
        g, t, p = parse_boxscore(game)
        game_rows.append(g)
        team_rows.extend(t)
        player_rows.extend(p)
    if n := apply_corrections(player_rows):
        log.info("applied %d documented corrections", n)
    return {"games": pd.DataFrame(game_rows), "team_games": pd.DataFrame(team_rows),
            "player_games": pd.DataFrame(player_rows)}


def write_table(df: pd.DataFrame, table: str, season: str, out_dir: Path = DATA_DIR) -> int:
    df = df.sort_values(SORT_KEYS[table]).reset_index(drop=True)
    path = out_dir / table / f"{season}.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path, index=False)
    return len(df)


def write_season(season: str, games: list[dict], out_dir: Path = DATA_DIR) -> dict[str, int]:
    """Parse box scores and write the three tables for one season."""
    return {table: write_table(df, table, season, out_dir) for table, df in parse_games(games).items()}


def backfill_season(season: str, cache_dir: Path | None = None, workers: int = 4) -> dict[str, int]:
    if season == CURRENT_SEASON:
        sched = CdnClient().schedule()
        sdf = schedule_frame(sched)
        path = DATA_DIR / "schedule" / f"{season}.parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        sdf.to_parquet(path, index=False)
        ids = sdf.loc[sdf.game_status == 3, "game_id"].tolist()
    else:
        ids = candidate_ids(season)
    log.info("%s: trying %d game ids", season, len(ids))
    games = fetch_boxscores(ids, workers=workers, cache_dir=cache_dir / season if cache_dir else None)
    games = repair_unfinished(games)
    counts = write_season(season, games)
    log.info("%s: wrote %s", season, counts)
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill NBA box scores into Parquet.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--seasons", nargs="+", choices=SEASONS)
    group.add_argument("--all", action="store_true")
    parser.add_argument("--cache-dir", type=Path, help="optional dir for raw JSON (not committed)")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    for season in SEASONS if args.all else args.seasons:
        backfill_season(season, cache_dir=args.cache_dir, workers=args.workers)


if __name__ == "__main__":
    main()
