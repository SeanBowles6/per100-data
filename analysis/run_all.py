"""Re-run every Phase 3 analysis and the Phase 4 index fit: results JSON in analysis/results/, charts in analysis/figures/.

Needs data/player_game_injury.parquet (python -m transform.injury_events) and the feature
tables (python -m transform.features).

Usage: python -m analysis.run_all
"""

from __future__ import annotations

from analysis import fatigue_index, q1_injuries, q2_margin, q3_rest_mismatch


def main() -> None:
    for module in (q1_injuries, q2_margin, q3_rest_mismatch, fatigue_index):
        print(f"running {module.__name__}")
        module.run()


if __name__ == "__main__":
    main()
