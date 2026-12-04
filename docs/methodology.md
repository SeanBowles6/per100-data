# Methodology — Phase 3 analysis

How each question was answered, and what limits the answers. Results are in
[findings.md](findings.md). Code: `analysis/`. Re-run everything with
`python -m analysis.run_all` (about 6 seconds once the Parquet tables exist).

## Sample

- **Seasons:** NBA regular seasons 2021-22 to 2025-26. Every season in this window has a
  complete official injury-report archive. 2026-27 is in progress and is left out, so
  the results don't move every night. Phase 4 holds out 2025-26 for validation.
- **Fatigue features** count all games played, including play-in, playoffs and the Cup
  final, so a back-to-back that follows a Cup game is still a back-to-back. The analysis
  itself uses regular-season games only.
- **Venue:** every game uses the arena in its own box score. Cup games in Las Vegas and
  games in Mexico City, Paris and other cities therefore count as real travel. A team is
  "at home" only when it is the listed home team *and* the arena is within 100 miles of
  its usual building.

## Q1: injuries

**Unit.** A regular-season player-game in which the player played and the team has a
later game: 130,833 player-games, 1,027 players.

**Outcome: new injury.** This is the definition approved for Phase 3.

- The player played in game G.
- On the injury report for the team's next game, the player is listed Out or Doubtful
  with an injury reason.
- There was no listing for the same body part in the 14 days before that report.

The injury is credited to G. History keeps one report per game day: the one closest
to 5 p.m. ET.

- **Counted as injuries:** "Injury Management" and "Injury Maintenance".
- **Not counted:** rest, illness, personal reasons, suspensions, G League / two-way
  assignments, COVID health-and-safety protocols and "Not With Team".
- **Body part:** read from the reason text by regular expression, with the side kept
  (e.g. `left_ankle`).
- **Name matching:** report names are matched to box-score player IDs by normalized
  name, team and season.

Result: 2,584 new injuries, 19.8 per 1,000 player-games.

**Comparisons.** Each fatigued group is compared with all other player-games, using two
measures:

- **Crude risk ratio,** with a Katz log interval.
- **Adjusted risk ratio:** a Mantel–Haenszel ratio with the Greenland–Robins variance.
  The strata are days to the next game (1, 2, 3, 4+) × the player's role (quintile of
  season-to-date minutes per game *before* G).

The groups are:

- Road back-to-back
- Any back-to-back
- Third game in four days
- Top 10% of minutes in the last 7 days (≥ 111 minutes)
- Road vs home back-to-backs

**Model.** Logistic regression of new_injury on:

- back-to-back × road
- 3-in-4
- travel (per 1,000 miles)
- time zones crossed
- altitude gained (per 1,000 ft)
- minutes in the last 7 days (per 10)

plus four controls: role minutes, missing role (first game of the season), days to the
next game, and season. Standard errors are clustered by player. A second model drops
the minutes term to show the schedule-only effect.

**Two design choices matter more than any other:**

1. **Days to the next game is controlled for.** Whether an injury reaches a report at
   all depends on how soon the next report comes. When the next game is the next day,
   26.8 new injuries per 1,000 player-games are recorded. With 2 or more days' gap the
   figure is 17–19, because a knock that clears up in two days never appears. The second
   leg of a back-to-back is never followed by a next-day game, so without this control
   back-to-backs look protective for a reason that has nothing to do with fatigue.
2. **Minutes in game G are *not* a control.** An injury during G cuts G's minutes, so
   that variable is partly an outcome (reverse causation). Role is measured from minutes
   *before* G instead.

**Sensitivity checks.** Each one changes a single rule:

- count Questionable as well;
- leave out injury-management listings;
- run the schedule-only model.

## Q2: point margin

**Unit.** A regular-season game, seen from the listed home team: 6,150 games.

**Model.** OLS of final margin on four sets of terms, with HC3 robust standard errors:

- **Team quality:** the difference in pre-game ratings.
- **Neutral site:** a flag for the 16 games played away from both teams' arenas. With
  this flag, the intercept is the home-court advantage at a true home game.
- **Fatigue:** home-minus-away differences in each fatigue feature: back-to-back, 3-in-4,
  travel, time zones crossed and altitude gained.

**Reading the coefficients.** Each fatigue coefficient is the change in a team's own
margin when it carries one more unit of that fatigue than its opponent. A negative
value means fatigue hurts.

**Team quality.** A team's rating is its season-to-date average margin, strictly before
the game. Early in a season it is blended with last season's average, which counts for
10 games and is regressed 40% toward zero:

rating = (10 · 0.6 · last-season margin + n · season-to-date margin) / (10 + n)

No future information is used. In 2021-22 there is no previous season in the data, so
the prior is 0.

**Check on the rating.** On its own, the rating predicts margin with a coefficient of
1.00 (0.90–1.03 in each season), so it is on the right scale and is not
over-controlling.

## Q3: rest mismatch

**Rest-mismatch game.** One team has 0 days of rest (the second night of a back-to-back)
and the other has at least 1. Season openers have no rest value and are left out.

**Expected result.** A logistic model, home_win ~ rating difference + neutral site, is
fit on the 4,532 games *without* a mismatch. It gives each mismatch game the rested
team's expected win probability from quality and venue alone.

**Rest edge.** Observed win rate minus expected win rate. Its 95% interval treats games
as independent Bernoulli(p) draws:

var = Σp(1−p) / n²

The raw win rate is also reported, with a Wilson interval.

## Charts

- One accent colour (`#ce796b`) marks estimates whose 95% interval excludes "no effect".
  Everything else is neutral grey.
- The palette's lighter shades are used only as background bands.
- Every chart prints its sample, source and method in the footer.

## Limitations

1. **Correlation, not causation.** Schedules are fixed in advance, which helps, but
   teams react to them.
2. **Selection: teams rest players on back-to-backs.** The players most at risk often
   sit the second night, so the ones who play are a healthier group. This pushes
   back-to-back injury rates *down* and is probably part of why back-to-backs look
   slightly protective. The Q2 and Q3 effects are "total" effects: they include the
   effect of stars sitting out, not only tired legs.
3. **The outcome is "listed on the injury report", not "injured".** Reporting rules and
   habits change; the league's Player Participation Policy (from 2023-24) changed how
   teams rest players and how those absences are reported.
   Minor injuries that heal before the next report are never seen (see days to the next
   game above). Questionable listings are treated as a sensitivity check only.
4. **Injury timing is approximate.** An injury is credited to the game before the
   listing. It may have happened in practice or earlier.
5. **Travel is a direct flight between arenas.** Actual itineraries, flight times and
   hotel arrivals aren't public.
6. **Multiple comparisons.** Q1 tests about a dozen terms. One of them, altitude gain
   (OR 0.94 per 1,000 ft, p = 0.008), is significant in the "protective" direction with
   no plausible mechanism. It is most likely a chance finding and should not be
   interpreted.
7. **Data gaps.** 2.1% of injury-report names could not be matched to a player ID. Box
   scores from 2026-10-20 to 2026-11-11 omit inactive players. That gap is outside the
   analysis window, but it would bias a naive next-game rule (see
   [known_issues.md](known_issues.md)).
8. **The sample is small for rare events.** 2,584 injuries spread across fatigue groups
   leave intervals of roughly ±12% on the risk ratios. Effects smaller than that cannot
   be ruled out.
