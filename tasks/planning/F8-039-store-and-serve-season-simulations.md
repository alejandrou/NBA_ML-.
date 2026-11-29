---
id: F8-039
title: Store and serve season simulations
track: data
areas:
  - planning
  - ml
  - database-schema
priority: 62
depends_on:
  - F8-036
read:
  - docs/ml/PREDICTOR_PLAN.md
  - docs/architecture/SYSTEM_DESIGN.md
  - src/nba_data/db/models/ml.py
  - src/nba_data/ml/predict.py
validation: []
critical_actions:
  - Applying a season-simulation revision to the persistent nba database — from merged origin/main, after a verified backup, with the owner's direct instruction.
  - Running the season simulation against the persistent nba database — the owner's direct instruction.
---

# Goal

If `F8-036` shows the season simulation is calibrated, run it for the season in
progress after each data load, store the result, and hand it to the app track:
projected wins, the chance of a top-six and a top-ten finish, and the seed
distribution per team, dated.

# Evidence and current state

- `F8-036` builds the simulator and evaluates it on 2020 to 2026; it writes
  nothing and registers nothing.
- Its publication gate is fixed in advance: go only when the selected variant
  beats the home-rate simulation and its 80 % win interval covers 70 % to 90 %
  of outcomes.
- `ml.predictions` is the pattern for stored, dated, write-once forecasts.
- Spreadsheet Sports shows preseason-locked odds next to current statistics
  without saying they are old; every stored run here carries its as-of date.

# Human decisions or resources

- [ ] **Go or no-go from `F8-036`.** Not a question for the owner: the
      pre-registered gate decides. On a no-go this card is deleted unrun.
- [x] **Regular season only**, as in `F8-036`: no play-in, playoff, or title
      probability.
- [x] **Write-once runs**: one run per `(season, variant, as-of date)`, never
      updated; the served run is the latest for the season.
- [x] **Proposed tables** (to confirm against the selected variant when
      prepared): `ml.season_simulations` (season, variant, definition version,
      as-of date, simulations, seed, created at) and
      `ml.season_simulation_teams` (run, team-season, conference, division,
      games played, expected wins, the 10th, 50th, and 90th percentile of wins,
      `top_6` and `top_10` probability, seed distribution as JSONB).

# Acceptance criteria

To write in `prepare-task` once `F8-036` records a go.

# Impact

- A revision, a fifth `ml` writer (`nba-data ml simulate-season`), and a step
  in the current-season refresh.

# Cross-track impact

- Additive: new `ml` tables for a season-outlook route and page. The handoff
  cards for the app track (a route such as
  `GET /api/v1/seasons/{season_year}/outlook` and its web page) are minted when
  this card is prepared.

# Implementation notes

Proposed pieces, in order (IDs minted by `prepare-task`):

1. **Schema and writer** — the two tables, the command, idempotent per as-of
   date, guarded like `ml predict`.
2. **Refresh step** — run after each current-season load (`F8-008`), documented
   in `CURRENT_SEASON_REFRESH.md`.
3. **App handoff** — route and page, showing the as-of date beside every
   number and the method page linking `SEASON_SIMULATION_EVALUATION.md`'s
   findings.

# Durable knowledge updates

- `docs/ml/PREDICTOR_PLAN.md`.
- `docs/architecture/SYSTEM_DESIGN.md`.
- `docs/validation/MIGRATION_HEAD_HANDOVER.md`.

# Review evidence

Filled in before the card moves to `tasks/review/`.

## Automated validation

- Command:
- Result:

## Manual happy path

1.
2.
3.

Expected result:

## Manual sad path

1.
2.
3.

Expected result:

## Known limitations

- None.
