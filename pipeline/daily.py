"""One entry point for the scheduled runs (GitHub Actions, see .github/workflows/daily.yml).

    python -m pipeline.daily --run morning     # results, features, injuries, outputs
    python -m pipeline.daily --run afternoon   # latest injury report, outputs

Morning (after last night's games are final):
    1. schedule + new box scores              ingest.daily.update_games
    2. injury history (5 p.m. snapshots)      ingest.daily.update_injury_history
    3. fatigue features, injury events        transform.features, transform.injury_events
    4. latest injury report                   ingest.daily.update_latest_report
    5. consistency checks (fail the run)      check_games
    6. JSON for the site                      publish.outputs.build
Afternoon (around 2 p.m. ET): steps 4 and 6 only.

The workflow then runs the full pytest suite (unit tests + data-quality checks) and
commits only if everything passed. Any exception here exits non-zero, so the GitHub run
shows as failed and GitHub emails the repository owner.
"""

from __future__ import annotations

import argparse
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import duckdb

from ingest.common import CURRENT_SEASON, DATA_DIR

log = logging.getLogger("pipeline")
ET = ZoneInfo("America/New_York")


class CheckFailed(RuntimeError):
    pass


def check_games(today_et) -> list[str]:
    """Hard failure: a game the schedule marks final is missing from games.
    Warning: a game from before today is still not final (postponed or stuck)."""
    sched = DATA_DIR / "schedule" / f"{CURRENT_SEASON}.parquet"
    games = DATA_DIR / "games" / f"{CURRENT_SEASON}.parquet"
    missing = duckdb.sql(
        f"SELECT game_id FROM '{sched}' WHERE game_status = 3 "
        f"AND game_id NOT IN (SELECT game_id FROM '{games}')").fetchall()
    if missing:
        raise CheckFailed(f"{len(missing)} final games have no box score stored: {[m[0] for m in missing][:10]}")
    stale = duckdb.sql(
        f"SELECT game_id, game_date, away_team || '@' || home_team FROM '{sched}' "
        f"WHERE game_status <> 3 AND game_date < DATE '{today_et}' "
        f"AND coalesce(home_team_id, 0) <> 0").fetchall()
    return [f"{d:%Y-%m-%d} {gid} {m}: not final in the schedule (postponed?)" for gid, d, m in stale]


def morning(now_et: datetime) -> list[str]:
    from ingest import daily
    from transform import features, injury_events

    daily.update_games()
    hist = daily.update_injury_history()
    features.main()
    injury_events.main()
    daily.update_latest_report(now_et)
    warnings = check_games(now_et.date())
    if hist["no_report"]:
        warnings.append(f"no injury report found for game days {hist['no_report']}")
    if hist["missing_days"] > hist["added_days"] + len(hist["no_report"]):
        warnings.append(f"{hist['missing_days']} injury-history days still missing (catching up)")
    return warnings


def afternoon(now_et: datetime) -> list[str]:
    from ingest import daily

    latest = daily.update_latest_report(now_et)
    if latest["report_ts_et"] is None:
        return ["no injury report found in the last 8 hours"]
    age = now_et.replace(tzinfo=None) - datetime.fromisoformat(latest["report_ts_et"])
    return [f"latest injury report is {age} old"] if age > timedelta(hours=3) else []


def main() -> None:
    from publish.outputs import build

    parser = argparse.ArgumentParser(description="Scheduled data refresh.")
    parser.add_argument("--run", choices=["morning", "afternoon"], required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    now_et = datetime.now(ET)
    log.info("%s run at %s ET", args.run, now_et.strftime("%Y-%m-%d %H:%M"))
    warnings = (morning if args.run == "morning" else afternoon)(now_et)
    for w in warnings:
        log.warning(w)
    meta = build(now_et.date(), args.run, warnings)
    log.info("done: %s", {k: meta[k] for k in ("board_date", "games_through", "games_tonight", "injury_report_et")})


if __name__ == "__main__":
    main()
