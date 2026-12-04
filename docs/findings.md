# Findings — rest, travel and NBA results (Phase 3)

NBA regular seasons 2021-22 to 2025-26. Data: cdn.nba.com box scores and the official
NBA injury reports. Methods and limitations are in [methodology.md](methodology.md);
every number below comes from `analysis/results/*.json`.

## In one paragraph

Fatigue shows up clearly in **results**: a team playing the second night of a
back-to-back loses about **2.5 points of margin** after accounting for team quality.
In rest-mismatch games the rested team wins **7 percentage points more often** than
quality and venue predict. Fatigue does **not** show up clearly in **new injuries**.
Once the timing of the next injury report and player role are accounted for,
back-to-backs, road back-to-backs and 3-in-4s are not linked to more new injuries.
The one workload signal is a player's own recent minutes: each extra 10 minutes in the
past week raises the odds of a new injury by about 5%.

## Q1 — Are new injuries more common after high-fatigue games?

130,833 player-games and 2,584 new injuries: 19.8 per 1,000 player-games
(95% CI 19.0–20.5).

![Injury rates](../analysis/figures/q1_injury_rates.png)

| Group (vs all other player-games) | Rate per 1,000 | Crude risk ratio | Adjusted risk ratio |
|---|---|---|---|
| Road back-to-back | 16.0 | 0.80 (0.69–0.92) | 0.88 (0.76–1.02) |
| Any back-to-back | 16.1 | 0.79 (0.71–0.88) | 0.88 (0.79–0.99) |
| 3rd game in 4 days | 17.6 | 0.86 (0.79–0.94) | 0.96 (0.88–1.06) |
| Top 10% minutes in the last 7 days (≥ 111) | 26.9 | 1.42 (1.27–1.59) | 1.08 (0.96–1.21) |
| Back-to-back on the road vs at home | 16.0 vs 16.3 | 0.98 (0.80–1.20) | 0.97 (0.79–1.19) |

"Adjusted" means matched on days to the next game and player role.

- **Schedule-based fatigue does not predict more new injuries.** The crude ratios even
  point the other way. Most of that "protection" is a measurement effect: an injury
  after a back-to-back is never followed by a next-day report, and a next-day report
  catches 27 new injuries per 1,000 player-games against 17–19 after longer gaps. With
  that controlled, the ratios move toward 1. Back-to-backs stay slightly below 1. The
  likely reason is that teams sit at-risk players on the second night (see Limitations).
- **Road vs home back-to-backs: no difference** (0.97, 0.79–1.19).
- **Recent minutes is the one workload signal.** In the full logistic model the odds
  ratio is 1.048 per extra 10 minutes in the last 7 days (1.032–1.065), on top of role.
  A player who logged 40 more minutes than usual in a week carries about 20% higher
  odds of a new injury. The top-10% group's crude ratio of 1.42 shrinks to 1.08 once
  role is accounted for: heavy-minute players are mostly starters, and starters get
  hurt more.
- **The results hold under the sensitivity checks** (counting Questionable, excluding
  injury management). With Questionable counted, the top-10% minutes group is
  significant: adjusted risk ratio 1.13 (1.04–1.22).

![Odds ratios](../analysis/figures/q1_odds_ratios.png)

## Q2 — Does fatigue affect point margin after team quality?

6,150 games. OLS of final margin with robust standard errors. Team quality is the
pre-game rating, which uses no future information.

![Margin effects](../analysis/figures/q2_margin_effects.png)

| Fatigue (team vs opponent) | Effect on that team's margin |
|---|---|
| Back-to-back | **−2.47 points (−3.29 to −1.66)** |
| 3rd game in 4 days | −0.57 (−1.25 to +0.11) |
| Time zones crossed, per zone | −0.53 (−1.14 to +0.07) |
| Travel, per 1,000 miles | +0.13 (−0.71 to +0.98) |
| Altitude gain, per 1,000 ft | −0.06 (−0.50 to +0.38) |
| Home court (intercept, for reference) | +1.83 (+1.42 to +2.23) |

- **The back-to-back penalty is the only clear effect, and it is larger than home-court
  advantage.** It is negative in every season: −3.2, −1.7, −2.4, −3.8 and −1.2 points.
- Distance travelled adds nothing once back-to-backs are in the model. Time zones and
  3-in-4 lean negative but are not distinguishable from zero.
- This is a *total* effect: tired legs plus the stars who sit the second night.

## Q3 — In rest-mismatch games, how often does the rested team win?

1,539 games (25% of the sample) had one team on a back-to-back and the other with at
least a day off. The rested team was the better-rated team in exactly half of them.

![Rest mismatch](../analysis/figures/q3_rest_mismatch.png)

| Games | Rested team won | Expected (quality and venue) | Rest edge |
|---|---|---|---|
| All rest mismatches (n = 1,539) | 57.4% | 50.3% | **+7.1 pts (+4.8 to +9.4)** |
| Rested team at home (n = 860) | 60.0% | 55.5% | +4.5 (+1.4 to +7.6) |
| Rested team on the road (n = 679) | 54.1% | 43.7% | +10.3 (+6.8 to +13.8) |
| Rested team had 1 day off (n = 1,147) | 56.2% | 50.6% | +5.6 (+2.9 to +8.3) |
| Rested team had 2+ days off (n = 392) | 60.7% | 49.4% | +11.3 (+6.7 to +15.9) |

- The edge is positive in all five seasons: +8.2, +7.1, +8.2, +8.9 and +2.8 points. The
  2025-26 interval includes zero.
- The edge is about the size you'd expect from the Q2 margin penalty: 2.5 points of
  margin is roughly 7 points of win probability.
- More days off goes with a larger edge. The edge is also larger when the tired team is
  at home, i.e. on a back-to-back that ends at home. The two venue intervals overlap,
  so treat that split as suggestive only.

## How this compares with earlier work

> **Citations not yet verified.** This environment can't reach PubMed, doi.org or
> nba.com, so the two summaries below come from secondary descriptions, not the original
> documents. They must be checked against the originals before this page is published.

- **NBA load-management study** (commissioned by the league; reportedly analysed with
  IQVIA and released in early 2024). As reported, it found no evidence that resting
  healthy players lowers their later injury risk. Our Q1 is consistent with that
  direction: schedule density did not predict new injuries. But our design is different.
  We look at the game after each game, not at whether resting helps.
- **Teramoto et al. 2017,** *J Sci Med Sport* 20(3):230–235. This paper is often quoted
  as "road back-to-backs have 3.5x the injury rate". Secondary sources suggest the
  figure is an *odds ratio* for away vs home games **within** back-to-backs, and that
  back-to-backs on their own were not significant. If that is right, the popular "3.5x"
  is a misreading. We do not reproduce a road-vs-home difference within back-to-backs
  (adjusted risk ratio 0.97, 0.79–1.19). Their seasons come before ours; our window
  starts in 2021-22, when load management was already routine.

## What this means for the fatigue index (Phase 4)

- **For game outcomes,** the back-to-back is by far the strongest input. Time zones and
  3-in-4 are weak secondary terms, and travel and altitude add nothing once the others
  are in.
- **For injury risk,** the player's own minutes over the last 7 days, relative to their
  role, is the only supported input. Schedule flags should not be sold as injury
  predictors.
