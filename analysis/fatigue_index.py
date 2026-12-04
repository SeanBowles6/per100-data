"""Phase 4: fit the fatigue index on 2021-22 to 2024-25 and validate it on 2025-26.

Two outputs, as approved after Phase 3:

1. Team fatigue index (0-100), for game outcomes.
   Weights = the schedule coefficients of the Q2 margin model (rating difference and
   neutral site as controls), fit on the training seasons only. A term whose coefficient
   comes out positive (fatigue "helps") is dropped and the model refit, so every weight
   is a cost in points and the index can only go up with fatigue. 100 = a back-to-back
   that is also a 3rd game in 4 nights after crossing 3 time zones.

2. Player workload flag, for injury risk.
   The only Q1 signal: minutes in the last 7 days at a given role. Logistic model on the
   training seasons: new_injury ~ min_last_7d + role + role_missing + days to next game.

Validation on 2025-26, which the weights never saw:
   team    out-of-sample error of a margin / win model with vs without the index,
           paired bootstrap CIs; calibration slope of the index (1 = right size).
   player  new-injury rate for flagged vs other player-games (crude and adjusted for
           days to next game x role), AUC, and the refit coefficient on the test season.

Usage: python -m analysis.fatigue_index
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf

from analysis import q1_injuries as q1
from analysis.common import (ACCENT, ACCENT_PALE, BASE, INK_2, connect, game_table, save_figure,
                             save_results, style)
from analysis.q2_margin import prepare
from analysis.stats import mantel_haenszel_rr, rate_ratio, wilson
from transform.fatigue_index import score_players, score_teams

TRAIN = ("2021-22", "2022-23", "2023-24", "2024-25")
TEST = "2025-26"
TEAM_TERMS = ["b2b", "three_in_four", "tz_abs", "travel_1000mi", "altitude_gain_1000ft"]
DIFF = {"b2b": "b2b_diff", "three_in_four": "three_in_four_diff", "tz_abs": "tz_abs_diff",
        "travel_1000mi": "travel_diff_1000mi", "altitude_gain_1000ft": "altitude_gain_diff_1000ft"}
CAP = {"b2b": 1, "three_in_four": 1, "tz_abs": 3}  # the fatigue that maps to 100
FLAG_RATIO = 1.25            # 'high' workload = at least 25% higher odds than usual
BOOT = 2000
RNG = np.random.default_rng(20261204)
NOTE = "Per100 · fit on NBA regular seasons 2021-22 to 2024-25, tested on 2025-26 · 95% CIs"


# ----------------------------------------------------------------- team ---


def fit_team_weights(train: pd.DataFrame) -> dict:
    terms = list(TEAM_TERMS)
    dropped = []
    while True:
        formula = "margin ~ rating_diff + neutral_site + " + " + ".join(DIFF[t] for t in terms)
        m = smf.ols(formula, data=train).fit(cov_type="HC3")
        positive = [t for t in terms if m.params[DIFF[t]] >= 0]
        if not positive:
            break
        worst = max(positive, key=lambda t: m.params[DIFF[t]])
        terms.remove(worst)
        dropped.append(worst)
    ci = m.conf_int()
    weights = {t: float(m.params[DIFF[t]]) for t in terms}
    cap = -sum(weights.get(t, 0) * k for t, k in CAP.items())
    return {
        "weights": weights,
        "ci": {t: [float(ci.loc[DIFF[t], 0]), float(ci.loc[DIFF[t], 1])] for t in terms},
        "dropped_positive": dropped,
        "cap_points": cap,
        "cap_definition": "back-to-back + 3rd game in 4 nights + 3 time zones crossed",
        "home_court_points": float(m.params["Intercept"]),
        "train_n": int(m.nobs),
    }


def add_points(g: pd.DataFrame, weights: dict) -> pd.DataFrame:
    def side(prefix: str) -> pd.DataFrame:
        f = pd.DataFrame({c: g[f"{prefix}_{c}"] for c in
                          ("b2b", "three_in_four", "tz_change_h", "travel_miles", "altitude_change_ft")})
        return score_teams(f, weights)

    h, a = side("home"), side("away")
    return g.assign(home_points=h.fatigue_points, away_points=a.fatigue_points,
                    home_index=h.fatigue_index, away_index=a.fatigue_index,
                    points_diff=h.fatigue_points - a.fatigue_points)


def boot_ci(x: np.ndarray) -> list[float]:
    idx = RNG.integers(0, len(x), size=(BOOT, len(x)))
    means = x[idx].mean(axis=1)
    return [float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975))]


def validate_team(train: pd.DataFrame, test: pd.DataFrame) -> dict:
    base_f = "rating_diff + neutral_site"
    base = smf.ols(f"margin ~ {base_f}", data=train).fit()
    full = smf.ols(f"margin ~ {base_f} + points_diff", data=train).fit()
    e0, e1 = test.margin - base.predict(test), test.margin - full.predict(test)
    se_gain = (e0**2 - e1**2).to_numpy()        # > 0 means the index helps

    wb = smf.logit(f"home_win ~ {base_f}", data=train).fit(disp=0)
    wf = smf.logit(f"home_win ~ {base_f} + points_diff", data=train).fit(disp=0)
    p0, p1 = wb.predict(test).clip(1e-6, 1 - 1e-6), wf.predict(test).clip(1e-6, 1 - 1e-6)
    y = test.home_win
    ll0 = -(y * np.log(p0) + (1 - y) * np.log(1 - p0))
    ll1 = -(y * np.log(p1) + (1 - y) * np.log(1 - p1))
    brier_gain = ((p0 - y) ** 2 - (p1 - y) ** 2).to_numpy()

    # Calibration: on the test season, does a point of predicted fatigue cost a point?
    cal = smf.ols("resid ~ points_diff", data=test.assign(resid=e0)).fit(cov_type="HC3")
    games_with_gap = int((test.points_diff != 0).sum())
    return {
        "test_games": len(test),
        "games_with_fatigue_gap": games_with_gap,
        "rmse_without": float(np.sqrt((e0**2).mean())), "rmse_with": float(np.sqrt((e1**2).mean())),
        "mse_gain": float(se_gain.mean()), "mse_gain_ci": boot_ci(se_gain),
        "log_loss_without": float(ll0.mean()), "log_loss_with": float(ll1.mean()),
        "log_loss_gain": float((ll0 - ll1).mean()), "log_loss_gain_ci": boot_ci((ll0 - ll1).to_numpy()),
        "brier_without": float(((p0 - y) ** 2).mean()), "brier_with": float(((p1 - y) ** 2).mean()),
        "brier_gain_ci": boot_ci(brier_gain),
        "calibration_slope": float(cal.params["points_diff"]),
        "calibration_slope_ci": [float(v) for v in cal.conf_int().loc["points_diff"]],
        "test_residuals": e0.to_numpy(),
    }


def calibration_bins(test: pd.DataFrame, resid: np.ndarray) -> list[dict]:
    """Mean margin residual (after quality and venue) by the home-minus-away index gap."""
    gap = test.home_index - test.away_index
    bins = pd.cut(gap, [-101, -50, -10, 10, 50, 101],
                  labels=["Home much more tired", "Home more tired", "Even", "Away more tired",
                          "Away much more tired"])
    out = []
    for label, idx in test.groupby(bins, observed=True).groups.items():
        r = resid[test.index.get_indexer(idx)]
        pts = test.loc[idx, "points_diff"]
        se = r.std(ddof=1) / math.sqrt(len(r))
        out.append({"bin": label, "games": len(r), "mean_resid": float(r.mean()),
                    "lo": float(r.mean() - 1.96 * se), "hi": float(r.mean() + 1.96 * se),
                    "predicted": float(pts.mean())})
    return out


# --------------------------------------------------------------- player ---


def fit_player(train: pd.DataFrame) -> dict:
    m = smf.logit("new_injury ~ min_last_7d_10 + role_minutes_10 + role_missing + C(next_gap)",
                  data=train).fit(disp=0, cov_type="cluster", cov_kwds={"groups": train.player_id})
    lo, hi = m.conf_int().loc["min_last_7d_10"]
    return {"beta_per_minute": float(m.params["min_last_7d_10"]) / 10,
            "odds_ratio_per_10_min": float(math.exp(m.params["min_last_7d_10"])),
            "odds_ratio_per_10_min_ci": [math.exp(lo), math.exp(hi)],
            "typical_games_7d": 3, "flag_ratio": FLAG_RATIO, "train_n": int(m.nobs),
            "role_coef_per_10_min": float(m.params["role_minutes_10"])}


def auc(y: np.ndarray, score: np.ndarray) -> float:
    """Mann-Whitney AUC with average ranks for ties."""
    ranks = pd.Series(score).rank().to_numpy()
    n1 = y.sum()
    n0 = len(y) - n1
    return float((ranks[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def validate_player(test: pd.DataFrame, weights: dict) -> tuple[dict, pd.DataFrame]:
    s = score_players(test, weights)
    t = test.join(s)
    t["flag"] = t.workload_flag == "high"
    y = t.new_injury.to_numpy()
    a, b = t[t.flag], t[~t.flag]
    ra, rb = wilson(int(a.new_injury.sum()), len(a)), wilson(int(b.new_injury.sum()), len(b))
    strata = []
    for _, d in t.groupby(["next_gap", "role_quintile"]):
        f, o = d[d.flag], d[~d.flag]
        strata.append((int(f.new_injury.sum()), len(f), int(o.new_injury.sum()), len(o)))
    refit = smf.logit("new_injury ~ min_last_7d_10 + role_minutes_10 + role_missing + C(next_gap)",
                      data=t).fit(disp=0, cov_type="cluster", cov_kwds={"groups": t.player_id})
    lo, hi = refit.conf_int().loc["min_last_7d_10"]
    role_only = auc(y, t.role_minutes_10.to_numpy())
    return {
        "test_player_games": len(t), "test_new_injuries": int(y.sum()),
        "flagged_share": float(t.flag.mean()),
        "flagged": ra.per(1000), "not_flagged": rb.per(1000),
        "risk_ratio": rate_ratio(ra.events, ra.n, rb.events, rb.n).as_dict(),
        "risk_ratio_adjusted": mantel_haenszel_rr(strata).as_dict(),
        "auc_workload_ratio": auc(y, t.injury_odds_ratio.to_numpy()),
        "auc_role_only": role_only,
        "auc_role_plus_workload": auc(y, (weights["player"]["role_coef_per_10_min"] * t.role_minutes_10
                                          + 10 * weights["player"]["beta_per_minute"] * t.min_last_7d_10
                                          ).to_numpy()),
        "test_odds_ratio_per_10_min": math.exp(refit.params["min_last_7d_10"]),
        "test_odds_ratio_per_10_min_ci": [math.exp(lo), math.exp(hi)],
    }, t


def excess_bins(t: pd.DataFrame) -> list[dict]:
    bins = pd.cut(t.excess_min_last_7d, [-1e9, -30, -10, 10, 30, 1e9],
                  labels=["30+ under", "10-30 under", "Typical (±10)", "10-30 over", "30+ over"])
    out = []
    for label, d in t.groupby(bins, observed=True):
        w = wilson(int(d.new_injury.sum()), len(d)).per(1000)
        out.append({"bin": label, **w, "mean_odds_ratio": float(d.injury_odds_ratio.mean())})
    return out


# ------------------------------------------------- stability (robustness) ---


def leave_one_season_out(games: pd.DataFrame, players: pd.DataFrame) -> list[dict]:
    """Fit on the other four seasons, test on one. Not a forecast (it uses later seasons
    to test earlier ones); it shows whether 2025-26 is a typical test season."""
    out = []
    for s in sorted(games.season.unique()):
        gtr, gte = games[games.season != s], games[games.season == s]
        ptr, pte = players[players.season != s], players[players.season == s]
        w = {"team": fit_team_weights(gtr), "player": fit_player(ptr)}
        gtr, gte = add_points(gtr, w), add_points(gte, w)
        tv = validate_team(gtr, gte)
        tv.pop("test_residuals")
        pv, _ = validate_player(pte.reset_index(drop=True), w)
        out.append({"test_season": s, "b2b_weight": w["team"]["weights"]["b2b"],
                    "calibration_slope": tv["calibration_slope"],
                    "calibration_slope_ci": tv["calibration_slope_ci"],
                    "mse_gain": tv["mse_gain"], "mse_gain_ci": tv["mse_gain_ci"],
                    "player_test_odds_ratio_per_10_min": pv["test_odds_ratio_per_10_min"],
                    "player_test_odds_ratio_ci": pv["test_odds_ratio_per_10_min_ci"],
                    "player_auc_workload": pv["auc_workload_ratio"]})
    return out


# ---------------------------------------------------------------- plots ---


def plot(cal: list[dict], bins: list[dict]) -> None:
    import matplotlib.pyplot as plt

    style()
    fig, ax = plt.subplots(figsize=(8, 3.6))
    x = np.arange(len(cal))
    ax.axhline(0, color=INK_2, lw=1)
    ax.plot(x, [c["predicted"] for c in cal], "s", ms=9, mfc="white", mec=BASE, mew=1.8, zorder=3,
            label="Predicted by the index (from 2021-25 weights)")
    for i, c in enumerate(cal):
        ax.plot([i, i], [c["lo"], c["hi"]], color=ACCENT, lw=2, solid_capstyle="round")
    ax.plot(x, [c["mean_resid"] for c in cal], "o", ms=8, color=ACCENT, mec="white", mew=1.5, zorder=4,
            label="Observed in 2025-26 (mean, 95% CI)")
    ax.set_xticks(x)
    ax.set_xticklabels([f"{c['bin']}\n(n={c['games']:,})" for c in cal], fontsize=8.5)
    ax.grid(axis="y", color="#e6e6e6")
    ax.grid(axis="x", visible=False)
    ax.set_ylabel("Home margin vs expectation (points)", fontsize=8.5)
    ax.legend(loc="upper right", fontsize=8.5)
    ax.set_title("2025-26 (unseen): the more tired team underperforms, but the signal is noisy", pad=12)
    save_figure(fig, "fatigue_index_calibration",
                NOTE + " · expectation = team ratings + home court · bins = home minus away index")

    fig, ax = plt.subplots(figsize=(8, 3.4))
    x = np.arange(len(bins))
    ax.bar(x, [b["rate"] for b in bins], width=0.6, color=[BASE, BASE, BASE, ACCENT, ACCENT])
    for i, b in enumerate(bins):
        ax.plot([i, i], [b["lo"], b["hi"]], color=INK_2, lw=1.2)
        ax.annotate(f"{b['rate']:.1f}", (i, b["hi"]), xytext=(0, 4), textcoords="offset points",
                    ha="center", fontsize=8.5, color=INK_2)
    ax.set_xticks(x)
    ax.set_xticklabels([f"{b['bin']}\n(n={b['n']:,})" for b in bins], fontsize=8.5)
    ax.grid(axis="y", color="#e6e6e6")
    ax.grid(axis="x", visible=False)
    ax.set_xlabel("Minutes in the last 7 days vs the player's usual (season minutes per game × 3)",
                  fontsize=8.5)
    ax.set_ylabel("New injuries per 1,000 player-games", fontsize=8.5)
    ax.set_title("2025-26 (unseen): no clear link between heavy weeks and new injuries", pad=12)
    save_figure(fig, "workload_flag_validation", NOTE + " · not adjusted for role or days to next game")


# ------------------------------------------------------------------ run ---


def run() -> dict:
    games = prepare(game_table(connect()))
    games["home_win"] = games.home_win.astype(int)
    train_g, test_g = games[games.season.isin(TRAIN)], games[games.season == TEST]
    team = fit_team_weights(train_g)

    con = connect()
    players = q1.load(con)
    train_p = players[players.season.isin(TRAIN)]
    test_p = players[players.season == TEST].reset_index(drop=True)
    player = fit_player(train_p)
    weights = {"team": team, "player": player}

    train_g, test_g = add_points(train_g, weights), add_points(test_g, weights)
    team_val = validate_team(train_g, test_g)
    resid = team_val.pop("test_residuals")
    cal = calibration_bins(test_g, resid)
    player_val, scored = validate_player(test_p, weights)
    ex = excess_bins(scored)

    loso = leave_one_season_out(games, players[players.season.isin(TRAIN + (TEST,))])
    plot(cal, ex)
    results = {
        "fit_seasons": list(TRAIN), "test_season": TEST,
        "team": team, "player": player,
        "validation": {"team": team_val, "team_calibration_bins": cal,
                       "player": player_val, "player_excess_bins": ex,
                       "leave_one_season_out": loso},
        "index_distribution_test": {
            "share_zero": float((pd.concat([test_g.home_index, test_g.away_index]) == 0).mean()),
            "quantiles": pd.concat([test_g.home_index, test_g.away_index])
                           .quantile([0.5, 0.75, 0.9, 0.99]).round(1).to_dict(),
        },
    }
    save_results("fatigue_index", results)
    return results


if __name__ == "__main__":
    r = run()
    t, v = r["team"], r["validation"]
    print("team weights:", {k: round(w, 2) for k, w in t["weights"].items()}, "dropped:", t["dropped_positive"],
          f"cap={t['cap_points']:.2f}")
    tv = v["team"]
    print(f"margin RMSE {tv['rmse_without']:.3f} -> {tv['rmse_with']:.3f}; MSE gain {tv['mse_gain']:.3f} {tv['mse_gain_ci']}")
    print(f"log loss {tv['log_loss_without']:.4f} -> {tv['log_loss_with']:.4f} gain CI {tv['log_loss_gain_ci']}")
    print(f"brier {tv['brier_without']:.4f} -> {tv['brier_with']:.4f}  calibration slope "
          f"{tv['calibration_slope']:.2f} {tv['calibration_slope_ci']}")
    for c in v["team_calibration_bins"]:
        print(f"  {c['bin']:<22} n={c['games']:>4} pred {c['predicted']:+.2f} obs {c['mean_resid']:+.2f} ({c['lo']:+.2f},{c['hi']:+.2f})")
    p, pv = r["player"], v["player"]
    print(f"player OR/10min train {p['odds_ratio_per_10_min']:.3f} {p['odds_ratio_per_10_min_ci']}; "
          f"test {pv['test_odds_ratio_per_10_min']:.3f} {pv['test_odds_ratio_per_10_min_ci']}")
    print(f"flagged {100*pv['flagged_share']:.1f}%: {pv['flagged']['rate']:.1f} vs {pv['not_flagged']['rate']:.1f} "
          f"RR {pv['risk_ratio']} adj {pv['risk_ratio_adjusted']}")
    print(f"AUC workload {pv['auc_workload_ratio']:.3f} role-only {pv['auc_role_only']:.3f} role+workload {pv['auc_role_plus_workload']:.3f}")
    for b in v["player_excess_bins"]:
        print(f"  {b['bin']:<14} n={b['n']:>6} rate {b['rate']:.1f} ({b['lo']:.1f}-{b['hi']:.1f})")
    print(r["index_distribution_test"])
    for x in v["leave_one_season_out"]:
        print(f"  holdout {x['test_season']}: b2b {x['b2b_weight']:+.2f}  slope {x['calibration_slope']:.2f} "
              f"({x['calibration_slope_ci'][0]:.2f}-{x['calibration_slope_ci'][1]:.2f})  mse gain {x['mse_gain']:+.2f} "
              f"({x['mse_gain_ci'][0]:+.2f},{x['mse_gain_ci'][1]:+.2f})  player OR {x['player_test_odds_ratio_per_10_min']:.3f} "
              f"({x['player_test_odds_ratio_ci'][0]:.3f}-{x['player_test_odds_ratio_ci'][1]:.3f}) AUC {x['player_auc_workload']:.3f}")
