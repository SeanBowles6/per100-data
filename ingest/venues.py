"""Build data/venues.parquet from the hand-curated ingest/static/venues.csv.

Venues are keyed by the NBA's `arenaId` from each box score, so neutral-site
games (NBA Cup in Las Vegas, Mexico City, Paris, Berlin, London) get their real
location. Coordinates and elevations were entered by hand and then checked
against OpenStreetMap and a terrain-elevation model with `verify_venues.py`;
see docs/venue_verification.md.

Usage:
    python -m ingest.venues            # build the Parquet file
    python -m ingest.venues --missing  # list arenas in games that the CSV lacks
"""

from __future__ import annotations

import argparse

import pandas as pd

from .common import DATA_DIR, STATIC_DIR

CSV = STATIC_DIR / "venues.csv"
OUT = DATA_DIR / "venues.parquet"


def load() -> pd.DataFrame:
    df = pd.read_csv(CSV, comment="#")
    if df["arena_id"].duplicated().any():
        raise ValueError(f"duplicate arena_id in {CSV}")
    return df


def missing_arenas() -> pd.DataFrame:
    from transform.db import connect

    con = connect()
    known = load()
    con.register("known", known)
    return con.sql(
        """SELECT arena_id, any_value(arena_name) name, any_value(arena_city) city,
                  any_value(arena_timezone) tz, count(*) games,
                  min(game_date) first_game, max(game_date) last_game,
                  mode(home_team) usual_home_team
           FROM games ANTI JOIN known USING (arena_id)
           GROUP BY 1 ORDER BY games DESC"""
    ).df()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--missing", action="store_true")
    args = parser.parse_args()
    if args.missing:
        print(missing_arenas().to_string())
        return
    df = load()
    df.to_parquet(OUT, index=False)
    print(f"wrote {len(df)} venues to {OUT}")


if __name__ == "__main__":
    main()
