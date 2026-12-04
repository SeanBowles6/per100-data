"""Phase 3: turn injury-report rows into "new injury" events per player-game.

Definition (approved 2026-12-04, see PLAN.md):
    A player-game G counts as followed by a NEW INJURY when
      1. the player played in G (a regular-season game),
      2. on the injury report for the player's next game, the player is listed
         Out or Doubtful with an injury reason, and
      3. the player had no injury-report listing for the same body part
         (any status, any reason) in the 14 days before that report.
    The injury is credited to game G's fatigue.

Reason categories (only `injury` counts):
    injury        'Injury/Illness - <body part>; <condition>' and concussion protocol.
                  'Injury Management' / 'Injury Maintenance' count as injuries (owner's decision).
    illness       'Injury/Illness' rows whose detail is an illness (illness, COVID, respiratory ...)
    covid         'Health and Safety Protocols'
    rest, personal, suspension, g_league, not_with_team,
    reconditioning 'Return to Competition Reconditioning' (an ongoing absence, not a new injury)
    other         trade pending, ineligible, coach's decision, blank

Outputs:
    data/injury_listings/<season>.parquet     every report row, categorized and linked to player_id
    data/player_game_injury/<season>.parquet  one row per regular-season player-game played,
                                          with the outcome and the fatigue features

Usage:
    python -m transform.injury_events
"""

from __future__ import annotations

import logging
import re
import unicodedata

import duckdb
import pandas as pd



log = logging.getLogger(__name__)

LOOKBACK_DAYS = 14
NEW_INJURY_STATUSES = ("Out", "Doubtful")

# ------------------------------------------------------------ categories ---

_ILLNESS = re.compile(
    r"\b(illness|covid|respiratory|flu|influenza|virus|viral|gastro\w*|stomach|strep|"
    r"sinus|food poisoning|migraine|headache|dental|tooth|wisdom)\b",
    re.I,
)

# Ordered: the first match wins, so specific terms come before general ones.
BODY_PARTS: list[tuple[str, str]] = [
    (r"concussion|\bhead\b", "head"),
    (r"achilles", "achilles"),
    (r"hamstring", "hamstring"),
    (r"\bacl\b|\bmcl\b|\bpcl\b|menisc|patell|\bknee", "knee"),
    (r"ankle", "ankle"),
    (r"calf|soleus|gastrocnemius", "calf"),
    (r"quad", "quad"),
    (r"groin|adductor", "groin"),
    (r"\bhip\b|pelvi|glute", "hip"),
    (r"\btoe\b|\btoes\b", "toe"),
    (r"heel|plantar|metatarsal|navicular|midfoot|\bfoot\b|\bfeet\b", "foot"),
    (r"lumbar|spine|\bdisc\b|\bback\b|\bl\d", "back"),
    (r"\bneck\b|cervical", "neck"),
    (r"shoulder|labr|rotator|\bac\b|clavicle", "shoulder"),
    (r"elbow|\bucl\b", "elbow"),
    (r"wrist|scaphoid", "wrist"),
    (r"thumb|finger|metacarpal|\bhand\b", "hand"),
    (r"\brib|oblique|abdom|\bcore\b|hernia", "core"),
    (r"nasal|\bnose\b|\bface\b|facial|\beye\b|orbital|\bjaw\b", "face"),
    (r"tibia|fibula|\bshin\b|lower leg|\bleg\b", "lower_leg"),
    (r"thigh", "thigh"),
]
_BODY_PARTS = [(re.compile(p, re.I), name) for p, name in BODY_PARTS]


def reason_category(reason: str | None) -> str:
    r = (reason or "").strip().lower()
    if not r or r == "-":
        return "other"
    if "health and safety" in r:
        return "covid"
    if r.startswith("g league"):
        return "g_league"
    if "not with team" in r:
        return "not_with_team"
    if r.startswith("rest"):
        return "rest"
    if r.startswith("personal"):
        return "personal"
    if "suspension" in r:
        return "suspension"
    if r.startswith("return to competition"):
        return "reconditioning"
    if r.startswith("concussion"):
        return "injury"
    if "injury/illness" in r or r.startswith(("recovery", "inflammation", "tightness", "laceration",
                                              "soreness", "fracture", "surgery", "procedure")):
        detail = r.split(" - ", 1)[1] if " - " in r else r
        if _ILLNESS.search(detail) and body_part(detail) == "unspecified":
            return "illness"
        if detail.startswith("n/a; rest"):
            return "rest"
        return "injury"
    return "other"


def body_part(reason: str | None) -> str:
    """'Injury/Illness - Left Ankle; Sprain' -> 'left_ankle'. Side kept when given."""
    text = (reason or "").lower()
    text = text.split(" - ", 1)[1] if text.startswith("injury/illness - ") else text
    for pattern, name in _BODY_PARTS:
        m = pattern.search(text)
        if m:
            before = text[: m.start()]
            side = "left" if "left" in before[-20:] else "right" if "right" in before[-20:] else ""
            return f"{side}_{name}" if side else name
    return "unspecified"


# ------------------------------------------------------------- names ---

_SUFFIX = re.compile(r"\b(jr|sr|ii|iii|iv|v)\b")


def normalize_name(name: str) -> str:
    """'Dončić, Luka' / 'Luka Doncic' -> 'luka doncic'; drops suffixes and punctuation."""
    if "," in name:
        last, first = name.rsplit(",", 1)  # 'Udeh, Jr., Ernest' -> first 'Ernest'
        name = f"{first} {last}"
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    name = re.sub(r"[.,'’\-]", "", name.lower())
    name = _SUFFIX.sub("", name)
    return " ".join(name.split())


# ------------------------------------------------------------- build ---

LISTINGS_SQL = """
SELECT i.*, s.season
FROM injury_snapshots i
JOIN (SELECT DISTINCT game_date, season FROM games) s USING (game_date)
WHERE i.player_name IS NOT NULL
ORDER BY i.report_ts_et, i.game_date, i.matchup, i.team, i.player_name, i.status, i.reason
"""

EXPOSURE_SQL = f"""
WITH team_next AS (  -- the team's next game; box scores can omit inactive players, so the
                     -- player's own next box-score row is not a reliable "next game"
    SELECT t.game_id, t.team_id,
           lead(t.game_date) OVER (PARTITION BY t.team_id, t.season ORDER BY g.tipoff_utc) AS next_date
    FROM team_games t JOIN games g USING (game_id)
),
exposures AS (
    SELECT p.game_id, p.season, p.game_date, tn.next_date, p.team_id, p.team,
           p.player_id, p.player_name, p.minutes
    FROM player_games p JOIN team_next tn USING (game_id, team_id)
    WHERE p.season_type = 'regular' AND p.played AND tn.next_date IS NOT NULL
),
next_listing AS (   -- the player's rows on the report for the player's next game
    SELECT e.game_id, e.player_id, l.status, l.category, l.body_part, l.reason
    FROM exposures e
    JOIN listings l ON l.player_id = e.player_id AND l.game_date = e.next_date
),
flagged AS (
    SELECT n.*,
           n.category = 'injury' AND NOT EXISTS (
               SELECT 1 FROM listings prev
               WHERE prev.player_id = n.player_id
                 AND prev.body_part = n.body_part
                 AND prev.game_date BETWEEN e.next_date - INTERVAL {LOOKBACK_DAYS} DAYS
                                        AND e.next_date - INTERVAL 1 DAY
           ) AS is_new
    FROM next_listing n JOIN exposures e USING (game_id, player_id)
),
outcome AS (
    SELECT game_id, player_id,
           bool_or(is_new AND status IN {NEW_INJURY_STATUSES})                  AS new_injury,
           bool_or(is_new AND status IN ('Out', 'Doubtful', 'Questionable'))    AS new_injury_incl_questionable,
           bool_or(is_new AND status IN {NEW_INJURY_STATUSES}
                   AND NOT regexp_matches(lower(reason), 'injury (management|maintenance)'))
                                                                               AS new_injury_excl_management,
           first(body_part ORDER BY is_new DESC, status) FILTER (WHERE is_new) AS new_injury_body_part
    FROM flagged GROUP BY ALL
)
SELECT e.*,
       coalesce(o.new_injury, false)                   AS new_injury,
       coalesce(o.new_injury_incl_questionable, false) AS new_injury_incl_questionable,
       coalesce(o.new_injury_excl_management, false)   AS new_injury_excl_management,
       o.new_injury_body_part,
       f.days_rest, f.b2b, f.b2b_type, f.road_b2b, f.three_in_four, f.four_in_six,
       f.at_home, f.road_streak, f.travel_miles, f.tz_change_h, f.elevation_ft, f.altitude_change_ft,
       pf.min_last_7d, pf.games_last_7d, pf.consecutive_games
FROM exposures e
LEFT JOIN outcome o USING (game_id, player_id)
JOIN team_game_features f ON f.game_id = e.game_id AND f.team_id = e.team_id
JOIN player_game_features pf ON pf.game_id = e.game_id AND pf.player_id = e.player_id
ORDER BY e.game_date, e.game_id, e.player_id
"""


def link_players(listings: pd.DataFrame, roster: pd.DataFrame) -> pd.DataFrame:
    """Attach player_id by normalized name: first name + team + season, then name + season
    when only one player in that season has the name (covers trades between report and game)."""
    # Deterministic: if one name maps to several ids in a team-season, prefer the id with
    # the most box-score rows (then the lower id), so reruns give byte-identical output.
    if "n_rows" not in roster:
        roster = roster.assign(n_rows=1)
    roster = (roster.assign(key=roster.player_name.map(normalize_name))
              .sort_values(["season", "key", "n_rows", "player_id"], ascending=[True, True, False, True]))
    listings = listings.assign(key=listings.player_name.map(normalize_name))

    by_team = roster.drop_duplicates(["season", "key", "team_name"])[["season", "key", "team_name", "player_id"]]
    out = listings.merge(
        by_team, left_on=["season", "key", "team"], right_on=["season", "key", "team_name"], how="left"
    ).drop(columns="team_name")

    unique = roster.drop_duplicates(["season", "key", "player_id"])
    n_players = unique.groupby(["season", "key"]).player_id.transform("nunique")
    by_name = unique[n_players == 1][["season", "key", "player_id"]].rename(columns={"player_id": "by_name"})
    out = out.merge(by_name, on=["season", "key"], how="left")
    out["player_id"] = out.player_id.fillna(out.by_name)
    return out.drop(columns=["key", "by_name"])


def build(con: duckdb.DuckDBPyConnection) -> tuple[pd.DataFrame, pd.DataFrame]:
    listings = con.sql(LISTINGS_SQL).df()
    listings["category"] = listings.reason.map(reason_category)
    listings["body_part"] = listings.reason.map(body_part)

    roster = con.sql(
        """SELECT p.season, p.player_id, p.player_name, t.team_name, count(*) AS n_rows
           FROM player_games p JOIN team_names t USING (team_id) GROUP BY ALL"""
    ).df()
    listings = link_players(listings, roster)
    matched = listings.player_id.notna().mean()
    log.info("linked %.1f%% of %d listings to a player_id", 100 * matched, len(listings))
    unmatched = listings[listings.player_id.isna()].player_name.value_counts()
    if len(unmatched):
        log.info("most frequent unmatched names: %s", unmatched.head(10).to_dict())
    listings["player_id"] = listings.player_id.astype("Int64")

    con.register("listings", listings)
    exposure = con.sql(EXPOSURE_SQL).df()
    return listings, exposure


def main() -> None:
    from transform.db import connect, write_partitioned

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    con = connect()
    con.register("team_names", team_names())
    listings, exposure = build(con)
    write_partitioned(listings, "injury_listings")
    write_partitioned(exposure, "player_game_injury")
    log.info(
        "%d exposures, %d new injuries (%.2f per 1,000 player-games)",
        len(exposure), exposure.new_injury.sum(), 1000 * exposure.new_injury.mean(),
    )


def team_names() -> pd.DataFrame:
    """team_id -> full name as printed on the injury report."""
    from ingest.common import STATIC_DIR

    return pd.read_csv(STATIC_DIR / "teams.csv")


if __name__ == "__main__":
    main()
