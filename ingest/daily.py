"""Daily incremental updates for the current season (Phase 5).

Called by pipeline/daily.py; each step can also be run alone:

    python -m ingest.daily games        # schedule + new / recently changed box scores
    python -m ingest.daily history      # 5 p.m. injury snapshots for game days still missing
    python -m ingest.daily latest       # the most recent injury report, for tonight's board

Box scores: games that went final since the last run are fetched, and the last
REFETCH_DAYS days of games are fetched again because the NBA sometimes corrects
stats the morning after. The season files are merged by game_id (new rows win).

Injury history keeps the one-report-per-game-day rule (nearest 5 p.m. ET), so the
history built by the backfill and by the daily run is the same kind of data.
The latest report is kept separately in data/injury_latest.parquet (overwritten).
"""

from __future__ import annotations

import argparse
import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import duckdb
import pandas as pd

from .backfill_games import fetch_boxscores, parse_games, repair_unfinished, schedule_frame, write_table
from .common import CURRENT_SEASON, DATA_DIR, CdnClient
from .injuries import download, parse_pdf, report_url, snapshot_for_day

log = logging.getLogger(__name__)

ET = ZoneInfo("America/New_York")
REFETCH_DAYS = 2
MAX_HISTORY_DAYS = 10      # catch-up limit per run, so one run never takes too long
LATEST_LOOKBACK_H = 8      # how far back to look for the latest injury report


class SeasonMismatch(RuntimeError):
    """The CDN schedule is for a different season than CURRENT_SEASON."""


def merge_partition(old: pd.DataFrame | None, new: pd.DataFrame, key: str = "game_id") -> pd.DataFrame:
    """Replace every row of `old` whose key appears in `new`, then append `new`."""
    if old is None or old.empty:
        return new.copy()
    if new.empty:
        return old.copy()
    kept = old[~old[key].isin(set(new[key]))]
    return pd.concat([kept, new], ignore_index=True)


def _read(table: str, season: str) -> pd.DataFrame | None:
    path = DATA_DIR / table / f"{season}.parquet"
    return pd.read_parquet(path) if path.exists() else None


def games_to_fetch(schedule: pd.DataFrame, existing: pd.DataFrame | None,
                   refetch_days: int = REFETCH_DAYS) -> list[str]:
    """Final games not stored yet, plus final games from the last `refetch_days` stored days."""
    final = schedule[schedule.game_status == 3]
    if existing is None or existing.empty:
        return sorted(final.game_id)
    have = set(existing.game_id)
    cutoff = pd.to_datetime(existing.game_date).max().date() - timedelta(days=refetch_days - 1)
    recent = final[pd.to_datetime(final.game_date).dt.date >= cutoff]
    return sorted(set(final.game_id) - have | set(recent.game_id))


def update_games(season: str = CURRENT_SEASON) -> dict:
    client = CdnClient()
    sched = schedule_frame(client.schedule())
    found = set(sched.season)
    if found != {season}:
        raise SeasonMismatch(
            f"CDN schedule is for {found}, config says {season}. Update CURRENT_SEASON and "
            "SEASONS in ingest/common.py at the season rollover (see docs/automation.md)."
        )
    path = DATA_DIR / "schedule" / f"{season}.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    sched.to_parquet(path, index=False)

    ids = games_to_fetch(sched, _read("games", season))
    log.info("schedule: %d games (%d final); fetching %d box scores",
             len(sched), int((sched.game_status == 3).sum()), len(ids))
    if not ids:
        return {"fetched": 0}
    games = repair_unfinished(fetch_boxscores(ids, workers=4))
    new = parse_games(games)
    counts = {"fetched": len(new["games"])}
    for table, df in new.items():
        counts[table] = write_table(merge_partition(_read(table, season), df), table, season)
    log.info("games: %s", counts)
    return counts


def missing_history_days(season: str = CURRENT_SEASON) -> list[date]:
    games = DATA_DIR / "games" / f"{season}.parquet"
    snaps = DATA_DIR / "injury_snapshots" / f"{season}.parquet"
    days = {r[0] for r in duckdb.sql(f"SELECT DISTINCT game_date FROM '{games}'").fetchall()}
    if snaps.exists():
        days -= {r[0] for r in duckdb.sql(f"SELECT DISTINCT game_date FROM '{snaps}'").fetchall()}
    return sorted(days, reverse=True)


def update_injury_history(season: str = CURRENT_SEASON, max_days: int = MAX_HISTORY_DAYS) -> dict:
    missing = missing_history_days(season)
    frames, failed = [], []
    for day in missing[:max_days]:
        snap = snapshot_for_day(day)
        (frames.append(snap) if snap is not None else failed.append(day))
    if frames:
        new = pd.concat(frames, ignore_index=True)
        old = _read("injury_snapshots", season)
        merged = merge_partition(old, new, key="game_date").sort_values(["game_date", "report_ts_et"])
        merged.reset_index(drop=True).to_parquet(DATA_DIR / "injury_snapshots" / f"{season}.parquet", index=False)
    result = {"missing_days": len(missing), "added_days": len(frames), "no_report": [str(d) for d in failed]}
    log.info("injury history: %s", result)
    return result


def latest_report_times(now_et: datetime, hours: int = LATEST_LOOKBACK_H) -> list[datetime]:
    """Quarter-hour report times from now back `hours` hours, newest first."""
    t = now_et.replace(minute=now_et.minute - now_et.minute % 15, second=0, microsecond=0, tzinfo=None)
    return [t - timedelta(minutes=15 * i) for i in range(hours * 4 + 1)]


def update_latest_report(now_et: datetime | None = None) -> dict:
    now_et = now_et or datetime.now(ET)
    for ts in latest_report_times(now_et):
        url = report_url(ts)
        pdf = download(url) if url else None
        if pdf is None:
            continue
        df = parse_pdf(ts, pdf)
        df.to_parquet(DATA_DIR / "injury_latest.parquet", index=False)
        log.info("latest injury report: %s (%d rows)", ts, len(df))
        return {"report_ts_et": ts.isoformat(), "rows": len(df)}
    log.warning("no injury report found in the last %d hours", LATEST_LOOKBACK_H)
    return {"report_ts_et": None, "rows": 0}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("step", choices=["games", "history", "latest"])
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    {"games": update_games, "history": update_injury_history, "latest": update_latest_report}[args.step]()


if __name__ == "__main__":
    main()
