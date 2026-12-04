"""DuckDB connection with one view per Parquet table in data/.

    from transform.db import connect
    con = connect()
    con.sql("SELECT season, count(*) FROM games GROUP BY 1").show()

Each table lives in data/<table>/<season>.parquet (or data/<table>.parquet for
static tables) and is exposed as a view with the table's name.

Derived tables are partitioned by season too: the daily run rebuilds them in full, but
past seasons' files come out byte-identical, so git stores only the current season's
changes (keeps the repository small; see docs/automation.md).
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

from ingest.common import DATA_DIR

PARTITIONED = ["games", "team_games", "player_games", "injury_snapshots", "schedule",
               "team_game_features", "player_game_features", "injury_listings", "player_game_injury"]
STATIC = ["venues", "injury_latest"]  # single-file tables


def connect(data_dir: Path = DATA_DIR) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    for table in PARTITIONED:
        if any((data_dir / table).glob("*.parquet")):
            con.sql(
                f"CREATE VIEW {table} AS SELECT * FROM read_parquet('{data_dir / table}/*.parquet', union_by_name=true)"
            )
    for table in STATIC:
        path = data_dir / f"{table}.parquet"
        if path.exists():
            con.sql(f"CREATE VIEW {table} AS SELECT * FROM read_parquet('{path}')")
    return con


def tables(con: duckdb.DuckDBPyConnection) -> set[str]:
    return {r[0] for r in con.sql("SELECT view_name FROM duckdb_views() WHERE NOT internal").fetchall()}


def write_partitioned(df: pd.DataFrame, table: str, data_dir: Path = DATA_DIR) -> dict[str, int]:
    """Write one Parquet file per season to data/<table>/<season>.parquet, replacing the
    table's previous files (a season that disappeared is removed)."""
    out = data_dir / table
    out.mkdir(parents=True, exist_ok=True)
    counts = {}
    for season, part in df.groupby("season", sort=True):
        part.reset_index(drop=True).to_parquet(out / f"{season}.parquet", index=False)
        counts[season] = len(part)
    for stale in out.glob("*.parquet"):
        if stale.stem not in counts:
            stale.unlink()
    legacy = data_dir / f"{table}.parquet"  # pre-Phase 5 single-file layout
    if legacy.exists():
        legacy.unlink()
    return counts
