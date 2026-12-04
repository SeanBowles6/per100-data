# Fatigue index — Phase 4

Two scores came out of the Phase 3 results:

- a **team fatigue index (0–100)**, which estimates how much the schedule costs a team
  in tonight's game;
- a **player workload flag**, for injury risk. It is *experimental*; see the validation
  below.

All weights were fit on the regular seasons 2021-22 to 2024-25 and tested on 2025-26,
which the fit never saw.

| What | Where |
|---|---|
| Fit and validation | `analysis/fatigue_index.py` |
| Stored weights and results | `analysis/results/fatigue_index.json` |
| Scoring functions (used by the daily pipeline) | `transform/fatigue_index.py` |
| Tests | `tests/test_fatigue_index.py` |

## Team fatigue index

### How it is built

1. **Fit the weights.** Use the Q2 margin model (team ratings and a neutral-site flag as
   controls) on the four training seasons. Each schedule term's coefficient is that
   term's cost in points of final margin.
2. **Keep only costs.** A term whose coefficient comes out positive, i.e. fatigue
   "helping", is dropped and the model refit. Only travel distance was dropped. It
   adds nothing once back-to-backs and time zones are in the model, which matches the
   Phase 3 results.
3. **Add up the cost.**
   fatigue points = Σ weight × term, for each team and game.
4. **Scale to 0–100.**
   index = 100 × min(fatigue points ÷ 4.06, 1).
   4.06 points is the cost of the reference "worst normal night": the second leg of a
   back-to-back that is also a 3rd game in 4 nights, after crossing 3 time zones. A
   fully rested team scores 0.

| Term | Weight (points of margin) | 95% CI (training fit) |
|---|---|---|
| Back-to-back | −2.77 | −3.63 to −1.90 |
| 3rd game in 4 nights | −0.38 | −1.12 to +0.36 |
| Time zones crossed, per zone | −0.30 | −0.71 to +0.10 |
| Altitude gained, per 1,000 ft | −0.35 | −0.81 to +0.11 |
| Travel distance | dropped (coefficient was positive) | |

**Reading the index.**

- 68 is a plain back-to-back with no other fatigue.
- A 50-point gap between two teams is worth about 2 points of margin, or roughly 6
  percentage points of win probability.
- In 2025-26, 31% of team-games scored 0, the median was 7.5 and the 90th percentile
  was 77.5.

**Caveat on the minor terms.** Only the back-to-back weight is clearly different from
zero. The other three are kept because they have the expected sign and a plausible
mechanism, but each is small. The index is essentially a back-to-back flag, adjusted
for travel direction, time zones and altitude.

### Validation on 2025-26 (1,230 games)

![Calibration](../analysis/figures/fatigue_index_calibration.png)

| Measure | Without index | With index | Gain (95% CI) |
|---|---|---|---|
| Margin RMSE (points) | 14.59 | 14.57 | MSE lower by 0.65 (−2.0 to +3.2) |
| Win log loss | 0.5970 | 0.5971 | 0.0000 (−0.005 to +0.005) |
| Win Brier score | 0.2045 | 0.2049 | (−0.003 to +0.002) |

The calibration slope is **0.63 (0.07 to 1.19)**. A slope of 1 means a point of
predicted fatigue costs a point of margin.

- **Direction:** right. The more tired team underperformed its expectation, and the
  slope is above zero.
- **Size:** about two-thirds of what the training seasons predicted. A slope of 1 is
  inside the interval.
- **Prediction:** no measurable improvement over team quality and home court in a
  single season. This is expected. Game margins have a spread of about 14.6 points, and
  the index moves the prediction by about 2–3 points in only the quarter of games with a
  back-to-back gap. One season is too few games to detect that reliably.

**Is 2025-26 typical?** To check, each season was held out in turn and the weights refit
on the other four. This is a stability check, not a forecast, because later seasons
are used to predict earlier ones.

| Held-out season | Back-to-back weight | Calibration slope | MSE gain (points²) |
|---|---|---|---|
| 2021-22 | −2.36 | 0.93 (0.41–1.45) | +1.91 (−0.43 to +4.33) |
| 2022-23 | −2.64 | 0.87 (0.35–1.38) | +1.61 (−0.55 to +3.76) |
| 2023-24 | −2.53 | 1.00 (0.47–1.54) | +2.08 (−0.05 to +4.27) |
| 2024-25 | −2.13 | 1.16 (0.57–1.74) | +2.50 (+0.29 to +4.83) |
| **2025-26** | −2.77 | **0.63 (0.07–1.19)** | +0.65 (−2.00 to +3.19) |

The slope is close to 1 in four of the five seasons, and every season improves the
error. 2025-26 is the weakest season, as it was for the raw back-to-back effect in Q2
(−1.2 points against −1.7 to −3.8 in other seasons). **Conclusion:** the team index is
correctly sized and stable. It is a modest effect, worth showing as context for a game
and not as a betting edge.

## Player workload flag (experimental)

### How it is built

The Q1 signal was minutes in the last 7 days at a given role. The flag uses a logistic
model on the training seasons:

new_injury ~ minutes in last 7 days + role + days to the next game

It reports the player's odds of a new injury relative to a player of the same role
having a typical week:

- **typical week** = the player's season minutes per game × 3, the usual number of team
  games in a 7-day window;
- **odds ratio** = exp(0.0057 × (minutes in last 7 days − typical week)), which is 1.059
  per extra 10 minutes (1.041–1.077);
- **flag** "high" when the odds ratio is at least 1.25, i.e. about 39 minutes or more
  above the typical week.

### Validation on 2025-26 (26,568 player-games, 615 new injuries): did not hold

![Workload validation](../analysis/figures/workload_flag_validation.png)

- **Test-season odds ratio** per extra 10 minutes: **1.002 (0.972–1.032)**, against
  1.059 in training.
- **Flagged player-games** (4.4%): 26.8 new injuries per 1,000 against 23.0 for the
  rest. The adjusted risk ratio is 1.15 (0.80–1.64), which is not significant.
- **AUC** of the workload ratio alone: 0.50 (no ranking ability). Role alone gives
  0.61; adding workload to role does not help (0.60).

**Holding out each season in turn:**

| Held-out season | Odds ratio per 10 min | AUC |
|---|---|---|
| 2021-22 | 1.027 (0.995–1.059) | 0.52 |
| 2022-23 | 1.074 (1.038–1.112) | 0.56 |
| 2023-24 | 1.077 (1.041–1.114) | 0.56 |
| 2024-25 | 1.058 (1.029–1.089) | 0.55 |
| 2025-26 | 1.002 (0.972–1.032) | 0.50 |

The signal exists in three seasons, is borderline in one and absent in the most recent
one. Even at its best (AUC 0.56) it ranks individual player-games barely better than
chance. That is normal for injury prediction from schedule and box-score data, but it
is too weak to label a specific player "at risk".

Possible reasons 2025-26 differs: the injury report moved to 15-minute updates in
December 2025, reporting habits may have changed, and with a single season the
estimate is noisy. We can't separate these with the data we have.

## What gets published

To be decided with the owner (see the end-of-phase summary). The recommended default
for Phase 5–6:

- show the **team index** with its points breakdown (e.g. "back-to-back −2.8, 2 time
  zones −0.6");
- show **player workload** as a descriptive number (minutes in the last 7 days against
  the player's usual week), *without* an injury-risk label.
