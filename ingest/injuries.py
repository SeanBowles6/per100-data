"""Official NBA injury report snapshots via the `nbainjuries` package.

History keeps one snapshot per game day: the report nearest 5:00 p.m. ET (the
decision recorded in PLAN.md). Live runs (Phase 5) can store every report
they fetch; the table keeps the report timestamp so both fit the same schema.

The NBA publishes the report as a PDF. Until 2025-12-19 it came out hourly; from
2025-12-22 every 15 minutes. `nbainjuries` parses the PDF with tabula-py, which
needs a Java runtime.

Output: data/injury_snapshots/<season>.parquet with columns
    report_ts_et   naive datetime of the report, US Eastern
    game_date      date of the game the row refers to
    game_time_et   e.g. '07:30 (ET)'
    matchup        e.g. 'WAS@MIA'
    team           team name as printed, e.g. 'Washington Wizards'
    player_name    'Last, First' as printed; null for 'NOT YET SUBMITTED' team rows
    status         Out / Doubtful / Questionable / Probable / Available
    reason         free text, e.g. 'Injury/Illness - Right Ankle; Sprain'

Usage:
    python -m ingest.injuries --seasons 2021-22 2022-23
"""

from __future__ import annotations

import argparse
import contextlib
import io
import logging
import tempfile
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb
import pandas as pd
import requests

from .common import DATA_DIR, HEADERS, SEASONS

log = logging.getLogger(__name__)

TARGET_HOUR = 17  # 5 p.m. ET
RETRIES = 3
NEW_FORMAT_FROM = datetime(2025, 12, 22, 9, 0)  # 15-minute reports from here on
COLUMNS = {
    "Game Date": "game_date",
    "Game Time": "game_time_et",
    "Matchup": "matchup",
    "Team": "team",
    "Player Name": "player_name",
    "Current Status": "status",
    "Reason": "reason",
}


def candidate_times(day: date) -> list[datetime]:
    """Report times to try for one day, nearest to 5 p.m. ET first (2 p.m. to 8 p.m.)."""
    target = datetime(day.year, day.month, day.day, TARGET_HOUR)
    step = 15 if target >= NEW_FORMAT_FROM else 60
    offsets = sorted(range(-180, 181, step), key=lambda m: (abs(m), m))
    return [target + timedelta(minutes=m) for m in offsets]


def _session():
    """One HTTP session with nba_api's headers. nbainjuries' own downloads use a
    hard-coded Chrome User-Agent, which Akamai starts to 403 after a few hundred
    requests from one IP (seen during the backfill), and fetch each PDF three times."""
    global _SESSION
    if _SESSION is None:
        _SESSION = requests.Session()
        _SESSION.headers.update({k: v for k, v in HEADERS.items() if k != "Host"})
    return _SESSION


_SESSION: requests.Session | None = None


def report_url(ts: datetime) -> str | None:
    from nbainjuries import injury

    try:
        return injury.gen_url(ts)
    except ValueError:  # timestamp falls in the Dec-2025 URL-format gap
        return None


def download(url: str) -> bytes | None:
    """PDF bytes, or None if the report does not exist. Retries transient errors."""
    for attempt in range(RETRIES):
        try:
            resp = _session().get(url, timeout=30)
        except requests.RequestException as exc:
            err = str(exc)
        else:
            if resp.ok and resp.content.startswith(b"%PDF"):
                return resp.content
            if resp.status_code in (403, 404) and attempt == RETRIES - 1:
                return None  # missing reports also answer 403
            err = f"HTTP {resp.status_code}"
        if attempt < RETRIES - 1:
            wait = 3 * 3**attempt
            log.debug("%s: %s, retry in %ds", url, err, wait)
            time.sleep(wait)
    return None


def parse_pdf(ts: datetime, pdf: bytes) -> pd.DataFrame:
    """Parse one report with nbainjuries' local-file mode (layout chosen by date)."""
    from nbainjuries import injury

    with tempfile.TemporaryDirectory() as tmp:
        name = report_url(ts).rsplit("/", 1)[-1]
        Path(tmp, name).write_bytes(pdf)
        with contextlib.redirect_stdout(io.StringIO()):
            df = injury.get_reportdata(ts, local=True, localdir=tmp, return_df=True)
    missing = set(COLUMNS) - set(df.columns)
    if missing:
        raise ValueError(f"report {ts} is missing columns {missing}; PDF layout may have changed")
    df = df[list(COLUMNS)].rename(columns=COLUMNS)
    df.insert(0, "report_ts_et", ts)
    df["game_date"] = pd.to_datetime(df["game_date"], format="%m/%d/%Y").dt.date
    df["player_name"] = df["player_name"].where(df["player_name"].notna(), None)
    return df


def fetch_snapshot(ts: datetime) -> pd.DataFrame | None:
    url = report_url(ts)
    pdf = download(url) if url else None
    return parse_pdf(ts, pdf) if pdf else None


def snapshot_for_day(day: date) -> pd.DataFrame | None:
    """The parsable report nearest 5 p.m. ET. A report that fails to parse (e.g. the
    2023-05-02 layout switch, which nbainjuries dates to 5:30 p.m. although the
    5 p.m. file already uses the new layout) is logged and the next one tried."""
    from nbainjuries._exceptions import DataValidationError

    for ts in candidate_times(day):
        url = report_url(ts)
        pdf = download(url) if url else None
        if pdf is None:
            continue
        try:
            return parse_pdf(ts, pdf)
        except (DataValidationError, ValueError) as exc:
            log.warning("report %s could not be parsed (%s); trying the next one", ts, str(exc)[:120])
    return None


def game_days(season: str) -> list[date]:
    """Distinct game dates for a season from the games table already on disk."""
    path = DATA_DIR / "games" / f"{season}.parquet"
    rows = duckdb.sql(f"SELECT DISTINCT game_date FROM '{path}' ORDER BY 1").fetchall()
    return [r[0] for r in rows]


def backfill_season(season: str) -> int:
    frames, missing_days = [], []
    days = game_days(season)
    for i, day in enumerate(days, 1):
        snap = snapshot_for_day(day)
        if snap is None:
            missing_days.append(day)
            continue
        frames.append(snap)
        if i % 25 == 0:
            log.info("%s: %d/%d days", season, i, len(days))
    df = pd.concat(frames, ignore_index=True)
    path = DATA_DIR / "injury_snapshots" / f"{season}.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path, index=False)
    log.info(
        "%s: %d rows from %d reports; %d game days without a report: %s",
        season, len(df), len(frames), len(missing_days), missing_days,
    )
    return len(df)


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill daily injury report snapshots.")
    parser.add_argument("--seasons", nargs="+", choices=SEASONS, required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    for season in args.seasons:
        backfill_season(season)


if __name__ == "__main__":
    main()
