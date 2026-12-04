"""DuckDB connection with one view per Parquet table in data/.

    from transform.db import connect
    con = connect()
    con.sql("SELECT season, count(*) FROM games GROUP BY 1").show()

Each table lives in data/<table>/<season>.parquet (or data/<table>.parquet for
static tables) and is exposed as a view with the table's name.
"""

from __future__ import annotations

from pathlib import Path

import duckdb

from ingest.common import DATA_DIR

PARTITIONED = ["games", "team_games", "player_games", "injury_snapshots", "schedule"]
STATIC = ["venues", "team_game_features", "player_game_features"]  # single-file tables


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
