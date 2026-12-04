"""Q2: Does fatigue affect point margin after controlling for team quality?

Unit: a regular-season game (2021-22 to 2025-26), seen from the NBA home team's side.
Outcome: final margin (home points minus away points).
Team quality: each team's pre-game rating (season-to-date average margin, blended with
last season's early on; see analysis/common.py). Its coefficient is 1.00, i.e. the
rating is on the right scale.

Every fatigue variable enters as home minus away, so a coefficient reads as "points
gained by the home team per unit of fatigue advantage". By symmetry the same number is
the cost to whichever team carries the fatigue. OLS with heteroskedasticity-robust
(HC3) standard errors.

Usage: python -m analysis.q2_margin
"""

from __future__ import annotations

import pandas as pd
import statsmodels.formula.api as smf

from analysis.common import (ACCENT, BASE, INK_2, SOURCE_NOTE, connect, game_table, save_figure,
                             save_results, style)

MODEL = ("margin ~ rating_diff + neutral_site + b2b_diff + three_in_four_diff + travel_diff_1000mi"
         " + tz_abs_diff + altitude_gain_diff_1000ft")

TERMS = {
    "b2b_diff": "Back-to-back",
    "three_in_four_diff": "3rd game in 4 days",
    "travel_diff_1000mi": "Travel, per 1,000 miles",
    "tz_abs_diff": "Time zones crossed, per zone",
    "altitude_gain_diff_1000ft": "Altitude gain, per 1,000 ft",
}


def prepare(g: pd.DataFrame) -> pd.DataFrame:
    def side(prefix: str) -> pd.DataFrame:
        return pd.DataFrame({
            "b2b": g[f"{prefix}_b2b"].fillna(False).astype(int),
            "three_in_four": g[f"{prefix}_three_in_four"].astype(int),
            "travel": g[f"{prefix}_travel_miles"].fillna(0) / 1000,
            "tz": g[f"{prefix}_tz_change_h"].fillna(0).abs(),
            "alt": g[f"{prefix}_altitude_change_ft"].fillna(0).clip(lower=0) / 1000,
        })

    h, a = side("home"), side("away")
    return g.assign(
        rating_diff=g.home_rating - g.away_rating,
        # 16 games were at neutral sites (Cup in Las Vegas, Mexico City, Paris, ...). With this
        # flag the intercept is the home-court advantage at a real home game.
        neutral_site=(~g.home_at_home.astype(bool)).astype(int),
        b2b_diff=h.b2b - a.b2b,
        three_in_four_diff=h.three_in_four - a.three_in_four,
        travel_diff_1000mi=h.travel - a.travel,
        tz_abs_diff=h.tz - a.tz,
        altitude_gain_diff_1000ft=h.alt - a.alt,
    )


def fit(df: pd.DataFrame, formula: str = MODEL) -> tuple[dict, object]:
    if df.neutral_site.nunique() == 1:  # a season without neutral-site games
        formula = formula.replace(" + neutral_site", "")
    m = smf.ols(formula, data=df).fit(cov_type="HC3")
    ci = m.conf_int()
    coefs = {
        name: {"label": TERMS.get(name, name), "points": float(m.params[name]),
               "lo": float(ci.loc[name, 0]), "hi": float(ci.loc[name, 1]), "p": float(m.pvalues[name])}
        for name in m.params.index
    }
    coefs["home_court"] = coefs.pop("Intercept") | {"label": "Home court"}
    return {"n": int(m.nobs), "r2": float(m.rsquared), "coefficients": coefs}, m


def plot(model: dict) -> None:
    import matplotlib.pyplot as plt

    style()
    items = [model["coefficients"][k] for k in TERMS]
    fig, ax = plt.subplots(figsize=(8, 3.2))
    ax.axvline(0, color=INK_2, lw=1)
    for i, t in enumerate(items):
        y = len(items) - 1 - i
        sig = t["lo"] > 0 or t["hi"] < 0
        color = ACCENT if sig else BASE
        ax.plot([t["lo"], t["hi"]], [y, y], color=color, lw=2, solid_capstyle="round")
        ax.plot(t["points"], y, "o", ms=8, color=color, mec="white", mew=1.5, zorder=3)
        ax.annotate(f"{t['points']:+.2f}", (t["hi"], y), xytext=(6, 0), textcoords="offset points",
                    va="center", fontsize=8.5, color=INK_2)
    ax.set_yticks(range(len(items)))
    ax.set_yticklabels([t["label"] for t in reversed(items)])
    ax.set_xlabel("Points of final margin for the more-fatigued team (negative = it does worse). "
                  "Coloured = 95% CI excludes 0", fontsize=8.5)
    b2b = model["coefficients"]["b2b_diff"]
    ax.set_title(f"A back-to-back costs about {abs(b2b['points']):.1f} points, after team quality", pad=12)
    save_figure(fig, "q2_margin_effects", SOURCE_NOTE + " · OLS, robust SEs, controls: team ratings, home court, neutral site")


def run() -> dict:
    g = prepare(game_table(connect()))
    model, _ = fit(g)
    no_quality, _ = fit(g, MODEL.replace("rating_diff + ", ""))
    # A "home minus away" coefficient is the change in the home margin when the home team
    # carries one more unit of fatigue than the away team, i.e. the effect on the fatigued
    # team's own margin. Negative = fatigue hurts. No sign flip needed.
    by_season = {}
    for s, d in g.groupby("season"):
        r, _ = fit(d)
        by_season[s] = {k: r["coefficients"][k] for k in ("b2b_diff",)}
    results = {
        "question": "Does fatigue affect point margin after controlling for team quality?",
        "unit": "regular-season game, NBA home team's perspective, 2021-22 to 2025-26",
        "n_games": len(g),
        "home_court_points": model["coefficients"]["home_court"],
        "rating_coefficient": model["coefficients"]["rating_diff"],
        "model": model,
        "model_without_team_quality": no_quality,
        "b2b_by_season": by_season,
        "note": "Fatigue terms are home-minus-away; a coefficient is the change in the fatigued "
                "team's margin per unit (e.g. per back-to-back).",
    }
    plot(model)
    save_results("q2_margin", results)
    return results


if __name__ == "__main__":
    r = run()
    print(f"n={r['n_games']:,}  R2={r['model']['r2']:.3f}  home court={r['home_court_points']['points']:.2f}"
          f"  rating coef={r['rating_coefficient']['points']:.3f}")
    for k, t in r["model"]["coefficients"].items():
        nq = r["model_without_team_quality"]["coefficients"].get(k)
        extra = f"   (without quality: {nq['points']:+.2f})" if nq else ""
        print(f"  {t['label']:<32} {t['points']:+.2f} ({t['lo']:+.2f} to {t['hi']:+.2f}){extra}")
    print({s: round(v["b2b_diff"]["points"], 2) for s, v in r["b2b_by_season"].items()})
