"""Q3: In rest-mismatch games, how often does the rested team win?

Rest mismatch: one team is on the second night of a back-to-back (0 days rest) and the
other had at least one day off. Season openers (no rest value) are left out.

A raw win rate mixes rest with team quality and home court, so each game also gets an
EXPECTED win probability for the rested team from a logistic model fit only on games
without a mismatch:  home_win ~ rating_diff + neutral_site.
"Observed minus expected" is the rest edge after quality and venue; its 95% CI treats
games as independent Bernoulli(p) draws (analysis.stats.diff_vs_expected).

Usage: python -m analysis.q3_rest_mismatch
"""

from __future__ import annotations

import pandas as pd
import statsmodels.formula.api as smf

from analysis.common import (ACCENT, ACCENT_PALE, BASE, INK_2, SOURCE_NOTE, connect, game_table,
                             save_figure, save_results, style)
from analysis.stats import diff_vs_expected, wilson


def load() -> pd.DataFrame:
    g = game_table(connect()).dropna(subset=["home_days_rest", "away_days_rest"])
    g = g.assign(rating_diff=g.home_rating - g.away_rating,
                 neutral_site=(~g.home_at_home.astype(bool)).astype(int),
                 home_win=g.home_win.astype(int),
                 home_tired=g.home_days_rest == 0, away_tired=g.away_days_rest == 0)
    g["mismatch"] = g.home_tired != g.away_tired
    return g


def expected_model(g: pd.DataFrame):
    return smf.logit("home_win ~ rating_diff + neutral_site", data=g[~g.mismatch]).fit(disp=0)


def rested_view(g: pd.DataFrame, model) -> pd.DataFrame:
    """One row per mismatch game, from the rested team's side."""
    m = g[g.mismatch].copy()
    p_home = model.predict(m)
    rested_home = m.away_tired
    m["rested_win"] = (m.home_win == rested_home.astype(int)).astype(int)
    m["rested_expected"] = p_home.where(rested_home, 1 - p_home)
    # "Rested team at home" = the tired team is on a road back-to-back, and vice versa.
    m["rested_venue"] = rested_home.map({True: "Rested team at home", False: "Rested team on the road"})
    m.loc[m.neutral_site == 1, "rested_venue"] = "Neutral site"
    rest = m.home_days_rest.where(rested_home, m.away_days_rest)
    m["rested_days"] = rest.clip(upper=2).map({1: "1 day off", 2: "2+ days off"})
    m["quality_gap"] = m.rating_diff.where(rested_home, -m.rating_diff)
    return m


def summarize(m: pd.DataFrame) -> dict:
    w = wilson(int(m.rested_win.sum()), len(m))
    d = diff_vs_expected(m.rested_win.tolist(), m.rested_expected.tolist())
    return {"games": len(m), "win_rate": w.rate, "win_lo": w.lo, "win_hi": w.hi,
            "expected": d["expected"], "edge": d["diff"], "edge_lo": d["lo"], "edge_hi": d["hi"]}


def plot(groups: dict[str, dict]) -> None:
    import matplotlib.pyplot as plt

    style()
    labels = list(groups)
    fig, ax = plt.subplots(figsize=(8, 0.55 * len(labels) + 1.3))
    ax.axvline(0, color=INK_2, lw=1)
    for i, k in enumerate(labels):
        t, y = groups[k], len(labels) - 1 - i
        sig = t["edge_lo"] > 0 or t["edge_hi"] < 0
        color = ACCENT if sig else BASE
        if i == 0:
            ax.axhspan(y - 0.45, y + 0.45, color=ACCENT_PALE, alpha=0.35, lw=0, zorder=0)
        ax.plot([100 * t["edge_lo"], 100 * t["edge_hi"]], [y, y], color=color, lw=2, solid_capstyle="round")
        ax.plot(100 * t["edge"], y, "o", ms=8, color=color, mec="white", mew=1.5, zorder=3)
        ax.annotate(f"won {100 * t['win_rate']:.0f}% vs {100 * t['expected']:.0f}% expected  (n={t['games']:,})",
                    (100 * t["edge_hi"], y), xytext=(6, 0), textcoords="offset points",
                    va="center", fontsize=8.5, color=INK_2)
    ax.set_yticks(range(len(labels)))
    ax.set_yticklabels(list(reversed(labels)))
    ax.set_xlim(right=ax.get_xlim()[1] + 9)
    ax.set_xlabel("Rested team's win % minus expected win % (percentage points; expected from team "
                  "ratings and venue)", fontsize=8.5)
    a = groups["All rest-mismatch games"]
    ax.set_title(f"Rested teams win {100 * a['edge']:.0f} percentage points more often than expected",
                 pad=12)
    save_figure(fig, "q3_rest_mismatch", SOURCE_NOTE + " · expected = logistic model on non-mismatch games")


def run() -> dict:
    g = load()
    model = expected_model(g)
    m = rested_view(g, model)
    groups = {"All rest-mismatch games": summarize(m)}
    for col in ("rested_venue", "rested_days"):
        for k, d in m.groupby(col):
            groups[k] = summarize(d)
    by_season = {s: summarize(d) for s, d in m.groupby("season")}
    results = {
        "question": "In rest-mismatch games, how often does the rested team win?",
        "definition": "one team on 0 days rest (2nd night of a back-to-back), the other on 1+ days",
        "n_games": len(g), "n_mismatch": len(m),
        "share_of_games": len(m) / len(g),
        "rested_team_better_rated_share": float((m.quality_gap > 0).mean()),
        "expected_model": {"formula": "home_win ~ rating_diff + neutral_site",
                           "fit_on": int((~g.mismatch).sum()),
                           "params": model.params.to_dict()},
        "groups": groups,
        "by_season": by_season,
    }
    plot({k: v for k, v in groups.items() if v["games"] >= 30})
    save_results("q3_rest_mismatch", results)
    return results


if __name__ == "__main__":
    r = run()
    print(f"{r['n_mismatch']:,} of {r['n_games']:,} games ({100 * r['share_of_games']:.1f}%) are rest mismatches;"
          f" rested team better rated in {100 * r['rested_team_better_rated_share']:.0f}%")
    for k, t in {**r["groups"], **r["by_season"]}.items():
        print(f"  {k:<36} n={t['games']:>5}  won {100 * t['win_rate']:.1f}%  exp {100 * t['expected']:.1f}%"
              f"  edge {100 * t['edge']:+.1f} ({100 * t['edge_lo']:+.1f} to {100 * t['edge_hi']:+.1f})")
