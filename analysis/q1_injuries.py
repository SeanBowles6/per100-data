"""Q1: Is the rate of new injuries higher after high-fatigue games? (player-game level)

Unit: a regular-season player-game the player played in (2021-22 to 2025-26).
Outcome: a new injury listed on the report for the team's next game (see
transform/injury_events.py for the exact rule). The fatigue features describe game G.

Two measurement issues found while building this, and how they are handled:
- Days until the next game. An injury is only seen if it is still on the report for the
  team's next game, and minor knocks heal when that game is two or three days away. The
  listing rate is 26.8 per 1,000 when the team plays the next day and about 19 otherwise.
  The second leg of a back-to-back is never followed by a next-day game, so crude
  comparisons are biased against finding a back-to-back effect. Every adjusted estimate
  stratifies or controls for days until the next game.
- Minutes in game G are NOT a control: a player hurt during G leaves early, so low
  minutes are partly a result of the injury (reverse causation). Player role is measured
  by season-to-date average minutes *before* G instead.

Step 1 (rates): new injuries per 1,000 player-games in each high-fatigue group vs the
rest, Wilson 95% CIs; crude risk ratios, and Mantel-Haenszel risk ratios adjusted for
days to the next game x player-role quintile.
Step 2 (model): logistic regression with all fatigue features together, controlling for
role, days to the next game and season, with standard errors clustered by player (the
same player appears many times).
Step 3 (sensitivity): the same model with the outcome redefined (Questionable included;
'Injury Management' excluded).

Usage: python -m analysis.q1_injuries
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf

from analysis.common import (ACCENT, BASE, INK, INK_2, SEASON_SQL, SOURCE_NOTE, connect,
                             save_figure, save_results, style)
from analysis.stats import mantel_haenszel_rr, rate_ratio, wilson

PER = 1000
TOP_SHARE = 0.10  # "heavy recent load" = top 10% of minutes in the last 7 days

CONTROLS = " + role_minutes_10 + role_missing + C(next_gap) + C(season)"
MODEL = ("{y} ~ b2b * road + three_in_four + travel_1000mi + tz_abs + altitude_gain_1000ft"
         " + min_last_7d_10" + CONTROLS)
# Without recent minutes: recent minutes are partly *caused* by a dense schedule, so this
# version shows the total schedule effect rather than the effect at equal workload.
MODEL_SCHEDULE_ONLY = ("{y} ~ b2b * road + three_in_four + travel_1000mi + tz_abs + altitude_gain_1000ft"
                       + CONTROLS)

TERMS = {  # model term -> plain-English label (in plot order)
    "b2b[T.True]": "Back-to-back (at home)",
    "road[T.True]": "Road game (not b2b)",
    "b2b[T.True]:road[T.True]": "Extra effect of b2b on the road",
    "three_in_four[T.True]": "3rd game in 4 days",
    "travel_1000mi": "Travel, per 1,000 miles",
    "tz_abs": "Time zones crossed, per zone",
    "altitude_gain_1000ft": "Altitude gain, per 1,000 ft",
    "min_last_7d_10": "Minutes in last 7 days, per 10",
}


ROLE_SQL = """
SELECT game_id, player_id,
       avg(minutes) OVER (PARTITION BY player_id, season ORDER BY game_date
                          ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS role_minutes
FROM player_game_features WHERE played AND season_type = 'regular'
"""


def load(con) -> pd.DataFrame:
    df = con.sql(
        f"""SELECT i.*, r.role_minutes, date_diff('day', i.game_date, i.next_date) AS days_to_next
            FROM player_game_injury i LEFT JOIN ({ROLE_SQL}) r USING (game_id, player_id)
            WHERE i.season IN {SEASON_SQL}"""
    ).df()
    # Player role: season-to-date minutes per game before this game. The first game of a
    # player's season has no history; it gets the sample median and a flag.
    df["role_missing"] = df.role_minutes.isna().astype(int)
    df["role_minutes_10"] = df.role_minutes.fillna(df.role_minutes.median()) / 10
    df["role_quintile"] = pd.qcut(df.role_minutes_10, 5, labels=False)
    df["next_gap"] = df.days_to_next.clip(upper=4).astype(int)  # 1, 2, 3, 4+ days
    df["road"] = ~df.at_home.astype(bool)
    df["b2b"] = df.b2b.fillna(False).astype(bool)
    df["road_b2b"] = df.road_b2b.fillna(False).astype(bool)
    df["three_in_four"] = df.three_in_four.astype(bool)
    df["travel_1000mi"] = df.travel_miles.fillna(0) / 1000
    df["tz_abs"] = df.tz_change_h.fillna(0).abs()
    df["altitude_gain_1000ft"] = df.altitude_change_ft.fillna(0).clip(lower=0) / 1000
    df["min_last_7d_10"] = df.min_last_7d / 10
    df["minutes_10"] = df.minutes / 10
    threshold = df.min_last_7d.quantile(1 - TOP_SHARE)
    df["heavy_load"] = df.min_last_7d >= threshold
    df.attrs["heavy_load_threshold"] = float(threshold)
    for col in ("new_injury", "new_injury_incl_questionable", "new_injury_excl_management"):
        df[col] = df[col].astype(int)
    return df


def group_rates(df: pd.DataFrame, y: str = "new_injury") -> list[dict]:
    groups = [
        ("road_b2b", "Road back-to-back", "All other games"),
        ("b2b", "Back-to-back (any)", "Not a back-to-back"),
        ("three_in_four", "3rd game in 4 days", "Not 3-in-4"),
        ("heavy_load", f"Top 10% minutes, last 7 days (≥{df.attrs['heavy_load_threshold']:.0f})",
         "Other 90%"),
    ]
    out = []
    for col, label, base_label in groups:
        a, b = df[df[col]], df[~df[col]]
        ra, rb = wilson(int(a[y].sum()), len(a)), wilson(int(b[y].sum()), len(b))
        out.append({
            "group": col, "label": label, "baseline_label": base_label,
            "fatigued": ra.per(PER), "baseline": rb.per(PER),
            "risk_ratio": rate_ratio(ra.events, ra.n, rb.events, rb.n).as_dict(),
            "risk_ratio_adjusted": adjusted_rr(df, col, y).as_dict(),
        })
    # Teramoto et al. compared away vs home *within* back-to-backs.
    b2b = df[df.b2b]
    ra = wilson(int(b2b[b2b.road][y].sum()), int(b2b.road.sum()))
    rb = wilson(int(b2b[~b2b.road][y].sum()), int((~b2b.road).sum()))
    out.append({
        "group": "b2b_road_vs_home", "label": "Back-to-back on the road", "baseline_label": "Back-to-back at home",
        "fatigued": ra.per(PER), "baseline": rb.per(PER),
        "risk_ratio": rate_ratio(ra.events, ra.n, rb.events, rb.n).as_dict(),
        "risk_ratio_adjusted": adjusted_rr(b2b, "road", y).as_dict(),
    })
    return out


def adjusted_rr(df: pd.DataFrame, col: str, y: str):
    """Mantel-Haenszel RR within strata of days-to-next-game x player-role quintile."""
    strata = []
    for _, g in df.groupby(["next_gap", "role_quintile"]):
        e, u = g[g[col]], g[~g[col]]
        strata.append((int(e[y].sum()), len(e), int(u[y].sum()), len(u)))
    return mantel_haenszel_rr(strata)


def fit(df: pd.DataFrame, y: str, formula: str = MODEL) -> dict:
    model = smf.logit(formula.format(y=y), data=df).fit(
        disp=False, cov_type="cluster", cov_kwds={"groups": df.player_id}
    )
    ci = model.conf_int()
    terms = {
        name: {"label": label, "odds_ratio": float(np.exp(model.params[name])),
               "lo": float(np.exp(ci.loc[name, 0])), "hi": float(np.exp(ci.loc[name, 1])),
               "p": float(model.pvalues[name])}
        for name, label in TERMS.items() if name in model.params
    }
    # Odds ratio of a road b2b vs a rested home game (sum of the three b2b/road terms).
    names = ["b2b[T.True]", "road[T.True]", "b2b[T.True]:road[T.True]"]
    w = np.zeros(len(model.params))
    for n in names:
        w[list(model.params.index).index(n)] = 1
    est = float(w @ model.params.values)
    se = float(np.sqrt(w @ model.cov_params().values @ w))
    terms["road_b2b_vs_rested_home"] = {
        "label": "Road b2b vs rested home game (combined)",
        "odds_ratio": float(np.exp(est)), "lo": float(np.exp(est - 1.96 * se)),
        "hi": float(np.exp(est + 1.96 * se)),
    }
    return {"outcome": y, "n": int(model.nobs), "events": int(df[y].sum()),
            "pseudo_r2": float(model.prsquared), "terms": terms}


def plot_rates(rates: list[dict]) -> None:
    """Crude vs adjusted risk ratios per fatigue group (1 = same injury rate)."""
    import matplotlib.pyplot as plt

    style()
    fig, ax = plt.subplots(figsize=(8, 3.8))
    ax.axvline(1, color=INK_2, lw=1)
    labels = []
    for i, r in enumerate(rates):
        y = len(rates) - 1 - i
        label = r["label"] if r["group"] != "b2b_road_vs_home" else "Back-to-back: road vs home"
        labels.append(f"{label}\n{r['fatigued']['n']:,} player-games")
        for key, color, dy, name in (("risk_ratio", BASE, 0.15, "crude"),
                                     ("risk_ratio_adjusted", ACCENT, -0.15, "adjusted")):
            v = r[key]
            ax.plot([v["lo"], v["hi"]], [y + dy] * 2, color=color, lw=2, solid_capstyle="round")
            ax.plot(v["ratio"], y + dy, "o", ms=8, color=color, mec="white", mew=1.5, zorder=3,
                    label=name if i == 0 else None)
            ax.annotate(f"{v['ratio']:.2f}", (v["hi"], y + dy), xytext=(5, 0), textcoords="offset points",
                        va="center", fontsize=8, color=INK_2)
    ax.set_yticks(range(len(rates)))
    ax.set_yticklabels(list(reversed(labels)), fontsize=8.5)
    ax.set_xscale("log")
    ax.set_xticks([0.6, 0.8, 1, 1.25, 1.6])
    ax.set_xticklabels(["0.6", "0.8", "1", "1.25", "1.6"])
    ax.set_xlabel("Risk ratio of a new injury vs the comparison group (log scale; 1 = no difference)")
    ax.legend(loc="upper right", fontsize=8.5, handletextpad=0.3,
              title="adjusted = within days-to-next-game × role", title_fontsize=7.5)
    ax.set_title("Once timing and player role are accounted for, fatigue barely moves injury risk", pad=12)
    save_figure(fig, "q1_injury_rates", SOURCE_NOTE)


def plot_odds(model: dict) -> None:
    import matplotlib.pyplot as plt

    style()
    items = [v for k, v in model["terms"].items() if k != "road_b2b_vs_rested_home"]
    fig, ax = plt.subplots(figsize=(8, 4.2))
    ax.axvline(1, color=INK_2, lw=1)
    for i, t in enumerate(items):
        y = len(items) - 1 - i
        sig = t["lo"] > 1 or t["hi"] < 1
        color = ACCENT if sig else BASE
        ax.plot([t["lo"], t["hi"]], [y, y], color=color, lw=2, solid_capstyle="round")
        ax.plot(t["odds_ratio"], y, "o", ms=8, color=color, mec="white", mew=1.5, zorder=3)
        ax.annotate(f"{t['odds_ratio']:.2f}", (t["hi"], y), xytext=(6, 0), textcoords="offset points",
                    va="center", fontsize=8.5, color=INK_2)
    ax.set_yticks(range(len(items)))
    ax.set_yticklabels([t["label"] for t in reversed(items)])
    ax.set_xscale("log")
    ax.set_xticks([0.7, 0.85, 1, 1.15, 1.3])
    ax.set_xticklabels(["0.7", "0.85", "1", "1.15", "1.3"])
    ax.set_xlabel("Odds ratio for a new injury (log scale; 1 = no effect). Coloured = 95% CI excludes 1")
    ax.set_title("Holding everything else equal, which factors move injury odds?", pad=12)
    save_figure(fig, "q1_odds_ratios", SOURCE_NOTE + " · logistic regression, SEs clustered by player")


def run() -> dict:
    con = connect()
    df = load(con)
    results = {
        "question": "Is the rate of new injuries higher after high-fatigue games?",
        "unit": "regular-season player-game played, 2021-22 to 2025-26",
        "n_player_games": len(df),
        "n_players": int(df.player_id.nunique()),
        "new_injuries": int(df.new_injury.sum()),
        "overall": wilson(int(df.new_injury.sum()), len(df)).per(PER),
        "heavy_load_threshold_minutes": df.attrs["heavy_load_threshold"],
        "rates": group_rates(df),
        "model": fit(df, "new_injury"),
        "model_schedule_only": fit(df, "new_injury", MODEL_SCHEDULE_ONLY),
        "rate_by_days_to_next_game": [
            {"days_to_next": int(k), **wilson(int(g.new_injury.sum()), len(g)).per(PER)}
            for k, g in df.groupby("next_gap")
        ],
        "sensitivity": {
            "incl_questionable": {"rates": group_rates(df, "new_injury_incl_questionable"),
                                  "model": fit(df, "new_injury_incl_questionable")},
            "excl_injury_management": {"rates": group_rates(df, "new_injury_excl_management"),
                                       "model": fit(df, "new_injury_excl_management")},
        },
        "by_season": [
            {"season": s, **wilson(int(g.new_injury.sum()), len(g)).per(PER)}
            for s, g in df.groupby("season")
        ],
    }
    plot_rates(results["rates"])
    plot_odds(results["model"])
    save_results("q1_injuries", results)
    return results


if __name__ == "__main__":
    r = run()
    print(f"n={r['n_player_games']:,} new injuries={r['new_injuries']:,} "
          f"overall={r['overall']['rate']:.1f}/1000")
    for g in r["rates"]:
        rr, ra = g["risk_ratio"], g["risk_ratio_adjusted"]
        print(f"  {g['label']:<52} {g['fatigued']['rate']:5.1f} vs {g['baseline']['rate']:5.1f}"
              f"  RR {rr['ratio']:.2f} ({rr['lo']:.2f}-{rr['hi']:.2f})  adj {ra['ratio']:.2f}"
              f" ({ra['lo']:.2f}-{ra['hi']:.2f})  n={g['fatigued']['n']:,}")
    for key in ("model", "model_schedule_only"):
        print(key)
        for k, t in r[key]["terms"].items():
            print(f"  OR {t['label']:<45} {t['odds_ratio']:.3f} ({t['lo']:.3f}-{t['hi']:.3f})")
    for sname, sv in r["sensitivity"].items():
        t = sv["model"]["terms"]
        print(sname, {k: round(v["odds_ratio"], 3) for k, v in t.items()
                      if k in ("b2b[T.True]", "road_b2b_vs_rested_home", "min_last_7d_10", "three_in_four[T.True]")})
