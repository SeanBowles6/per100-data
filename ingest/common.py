"""Shared constants and helpers for ingestion: seasons, paths, the CDN HTTP client."""

from __future__ import annotations

import logging
import time
from pathlib import Path

import requests
from nba_api.live.nba.library.http import NBALiveHTTP

log = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "data"
STATIC_DIR = Path(__file__).resolve().parent / "static"

# Analysis window. Official injury reports start in 2021-22.
FIRST_SEASON = "2021-22"
CURRENT_SEASON = "2026-27"
SEASONS = ["2021-22", "2022-23", "2023-24", "2024-25", "2025-26", "2026-27"]

CDN = "https://cdn.nba.com/static/json"

# Akamai rejects some header sets (a Chrome UA from python-requests gets 403);
# nba_api's Firefox set works from GitHub Actions and cloud sessions. See
# docs/phase0_feasibility.md.
HEADERS = dict(NBALiveHTTP.headers)

# Game-ID prefix -> season type. Preseason (001) and All-Star (003) are excluded.
SEASON_TYPES = {"002": "regular", "004": "playoffs", "005": "playin", "006": "cup_final"}


def season_code(season: str) -> str:
    """'2021-22' -> '21' (the two digits used inside NBA game IDs)."""
    return season[2:4]


def season_from_game_id(game_id: str) -> str:
    """'0022100001' -> '2021-22'."""
    start = 2000 + int(game_id[3:5])
    return f"{start}-{str(start + 1)[2:]}"


class CdnClient:
    """Small HTTP client for cdn.nba.com with retries and polite pacing.

    `get_json` returns None for HTTP 403/404, which is how the CDN answers a
    game ID that does not exist. Other errors are retried, then raised.
    """

    def __init__(self, min_interval: float = 0.1, retries: int = 4, timeout: int = 30):
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self.min_interval = min_interval
        self.retries = retries
        self.timeout = timeout
        self._last = 0.0

    def get_json(self, url: str) -> dict | None:
        for attempt in range(1, self.retries + 1):
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            try:
                resp = self.session.get(url, timeout=self.timeout)
            except requests.RequestException as exc:
                err: Exception = exc
            else:
                if resp.status_code in (403, 404):
                    return None
                if resp.ok:
                    return resp.json()
                err = requests.HTTPError(f"HTTP {resp.status_code} for {url}")
            backoff = 2**attempt
            log.warning("attempt %d/%d failed (%s); retrying in %ds", attempt, self.retries, err, backoff)
            time.sleep(backoff)
        raise RuntimeError(f"giving up on {url}: {err}")

    def boxscore(self, game_id: str) -> dict | None:
        data = self.get_json(f"{CDN}/liveData/boxscore/boxscore_{game_id}.json")
        return data["game"] if data else None

    def schedule(self) -> dict:
        data = self.get_json(f"{CDN}/staticData/scheduleLeagueV2.json")
        if data is None:
            raise RuntimeError("season schedule not available")
        return data["leagueSchedule"]
