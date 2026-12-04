# per100-data · NBA rest, travel and injuries

**Does the NBA schedule wear teams down, and does it get players hurt?**

This repository is the data pipeline behind the [Per100](https://seanbowles6.github.io/per100-data/)
NBA fatigue module. It collects five-plus seasons of box scores and official injury
reports, measures each team's rest and travel before every game, tests what that fatigue
actually costs, and publishes a nightly fatigue board. It runs entirely on free GitHub
infrastructure, with no servers, API keys or local machine.

- **Live preview:** <https://seanbowles6.github.io/per100-data/>
  (tonight's board, team pages with a travel map, findings, methodology)
- **Data for the site:** [`outputs/`](outputs/) JSON, refreshed twice a day during the season
  ([format](docs/json_format.md))
- **Full results:** [docs/findings.md](docs/findings.md) and [docs/fatigue_index.md](docs/fatigue_index.md)

## Key findings

Regular seasons 2021-22 to 2025-26, with team quality controlled throughout.

| Question | Answer |
|---|---|
| What does a back-to-back cost? | **−2.5 points of final margin** (95% CI −3.3 to −1.7), over 6,150 games. It is negative in every season and larger than home-court advantage (+1.8). |
| How often does the rested team win a rest mismatch? | **7.1 percentage points more often** than quality and venue predict (57.4% vs 50.3%, CI +4.8 to +9.4), over 1,539 games. |
| Do travel distance, time zones or altitude matter? | Not measurably once back-to-backs are in the model. Distance adds nothing; time zones and 3-in-4s lean negative but within noise. |
| Do compressed schedules cause more new injuries? | **No.** Over 130,833 player-games and 2,584 new injuries, back-to-backs and 3-in-4s were not linked to more new injuries. This agrees with the NBA's own 2024 load-management study. |
| Do heavy-minute weeks predict injuries? | **Not reliably.** In the training seasons, +10 minutes in the past week went with ~5% higher odds. On the held-out 2025-26 season the effect vanished (odds ratio 1.00, AUC 0.50). The site shows minutes as context only. |

![Rest-mismatch win rates](analysis/figures/q3_rest_mismatch.png)

From these results comes a **0–100 team fatigue index**: each schedule factor weighted by
its measured cost in points. A plain back-to-back scores 68; 100 is a back-to-back that is
also a 3rd game in 4 nights after crossing 3 time zones. The weights were fit on 2021-22 to
2024-25 and checked on held-out seasons. The index points in the right direction in every
season, and its size is right in four of five ([details](docs/fatigue_index.md)).
It is a modest effect, best read as context for a game, not as a betting edge.

## Architecture

```mermaid
flowchart LR
    subgraph Sources["Free public sources"]
        CDN["cdn.nba.com<br/>schedule + box scores"]
        INJ["Official NBA injury<br/>report PDFs"]
    end
    subgraph Repo["This repository (GitHub Actions)"]
        I["ingest/<br/>fetch, correct, store"]
        D[("data/<br/>Parquet, one file<br/>per table per season")]
        T["transform/<br/>rest, travel, time zones,<br/>altitude, injury events"]
        A["analysis/<br/>models, validation,<br/>index weights"]
        P["publish/<br/>JSON + site build"]
        O[("outputs/<br/>site JSON")]
    end
    subgraph Out["Readers"]
        GP["GitHub Pages<br/>preview site"]
        V["Per100 on Vercel"]
    end
    CDN --> I
    INJ --> I
    I --> D --> T --> D
    D --> A -->|weights| P
    D --> P --> O
    O --> GP
    O -->|raw.githubusercontent| V
```

- **Storage:** DuckDB over Parquet, every table partitioned by season. Rebuilds are
  deterministic, so past-season files come out byte-identical and each daily commit
  touches only the current season.
- **Schedule:** GitHub Actions runs a morning job (last night's games, injury history,
  features, JSON) and an afternoon job (latest injury report, JSON) during the season.
  A data-quality test suite must pass before anything is committed. The Pages site
  redeploys after each run. See [docs/automation.md](docs/automation.md).
- **Travel uses the real venue** of each game (NBA Cup games in Las Vegas, games in
  Mexico City, Paris, London, Berlin), not the home team's arena.

### Data at a glance

| | |
|---|---|
| Games | 6,930, including play-in and playoffs (2021-22 to 2025-26 complete, plus 2026-27 to date) |
| Player-games | 236,639, covering 1,138 players |
| Injury reports parsed | 1,101 official reports, 105,519 rows |
| Venues | 48, with coordinates, time zone and altitude |
| Storage | 51 Parquet files, under 10 MB |
| Tests | 128 unit and data-quality tests, run on every push and before every data commit |

## Repository layout

| Path | What it holds |
|---|---|
| [`ingest/`](ingest/) | Fetch box scores, schedule and injury reports; source corrections in `ingest/static/corrections.csv` |
| [`transform/`](transform/) | Rest, travel and injury features; DuckDB views (`transform.db.connect()`) |
| [`analysis/`](analysis/) | The three questions and the fatigue index; results in `analysis/results/`, charts in `analysis/figures/` |
| [`publish/`](publish/) | Site JSON (`outputs.py`) and the Pages build (`site.py`) |
| [`pipeline/`](pipeline/) | The daily morning and afternoon runs |
| [`site/`](site/) | The static preview site (HTML, CSS, JS; Leaflet and marked vendored) |
| [`data/`](data/), [`outputs/`](outputs/) | Parquet tables and site JSON, committed by the workflows |
| [`docs/`](docs/) | Methodology, findings, data dictionary, JSON format, automation, known issues |
| [`tests/`](tests/) | pytest: unit tests and data-quality checks |

## How to run

Nothing needs to run on your own computer: every step is a GitHub Actions workflow.

| Workflow | When | What |
|---|---|---|
| **Daily refresh** (`daily.yml`) | 6:23 a.m. and 2:07 p.m. ET in season, or by hand | New games, injury reports, features, site JSON |
| **Pages** (`pages.yml`) | After each daily refresh and on site changes | Builds and deploys the preview site |
| **Backfill seasons** (`backfill.yml`) | By hand | Rebuilds whole seasons from the source, then re-runs the analysis |
| **Tests** (`tests.yml`) | Every push and pull request | The full pytest suite |

To run it locally instead (Python 3.11+; Java is needed only for the injury PDFs):

```bash
pip install -r requirements.txt
```

```bash
python -m pytest -q
```

```bash
python -m analysis.run_all
```

```bash
python -m pipeline.daily --run morning
```

```bash
python -m publish.site && python -m http.server -d _site 8000
```

## Methodology, in brief

- **Outcomes, not opinions.** Every weight in the index is a fitted cost in points of
  margin, with team quality measured by a pre-game rating that uses no future information.
- **Held-out testing.** The index and the workload measure were fit on four seasons and
  tested on a fifth they never saw, then on each season held out in turn.
- **Honest nulls.** Results that did not hold up (schedule → injuries, minutes → injuries
  out of sample) are reported, and the site does not label any player "at risk".
- **New injuries** are first appearances on the official report, excluding rest, illness,
  personal, suspension, G League / two-way, COVID protocol and "Not With Team" listings. The report's timing is controlled
  for, because a next-day report catches more injuries than one two days later.
- **Source errors are corrected in the open**, one row per fix with a note, never silently.

Full detail: [docs/methodology.md](docs/methodology.md). Known limitations:
[docs/known_issues.md](docs/known_issues.md).

## Data sources and attribution

- **Box scores and schedule:** the NBA's public stats CDN (`cdn.nba.com`), requested with
  the headers used by [nba_api](https://github.com/swar/nba_api).
- **Injury reports:** the NBA's official game-day injury reports (from 2021-22), parsed with
  [nbainjuries](https://pypi.org/project/nbainjuries/) (MIT).
- **Venues:** arena coordinates, time zones and elevations compiled and checked for this
  project ([docs/venue_verification.md](docs/venue_verification.md)).
- **Prior work cited:** the NBA's 2024 load-management study, and Teramoto et al. (2017),
  *J Sci Med Sport* 20(3):230–235 ([findings](docs/findings.md#how-this-compares-with-earlier-work)).
- **Site libraries:** [Leaflet](https://leafletjs.com) (BSD-2-Clause) and
  [marked](https://marked.js.org) (MIT); map tiles © OpenStreetMap contributors © CARTO.

This is an independent project. It is not affiliated with or endorsed by the NBA. NBA data
belongs to the NBA and is used here for non-commercial analysis.

## Extending it

The same pattern (ingest → transform → analyze → JSON → site page) is meant to carry over
to other sports. [docs/adding_a_module.md](docs/adding_a_module.md) walks through it,
using NFL short weeks from nflverse as the example.
