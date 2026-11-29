---
id: F8-036
title: Simulate the rest of the regular season and evaluate it
track: data
areas:
  - ml
  - database-read
  - testing
  - documentation
priority: 66
depends_on:
  - F8-035
read:
  - docs/ml/PREDICTOR_PLAN.md
  - docs/ml/TEAM_PREDICTOR_EVALUATION.md
  - src/nba_data/ml/standings.py
  - src/nba_data/ml/elo.py
  - src/nba_data/ml/models.py
  - src/nba_data/ml/evaluation.py
  - src/nba_data/ml/splits.py
  - src/nba_data/ml/team_features.py
  - src/nba_data/ml/team_games.py
validation:
  - uv run pytest tests/unit/test_season_simulation.py tests/unit/test_standings.py tests/unit/test_ml_dependency_boundary.py tests/unit/test_cli_ml.py
  - uv run ruff check .
  - uv run mypy src/nba_data
  - uv run pytest
  - uv run nba-data ml evaluate-season-simulation --output reports/ml/f8-036
  - uv run python scripts/validate_tasks.py
critical_actions:
  - None. Read-only simulation and evaluation over loaded games; no acquisition, no database write, and no model is registered or served.
---

# Goal

Answer "how many games will this team win, and will it make the playoffs?"
with probabilities, at any date of a season, and find out on past seasons
whether those probabilities deserve to be published. This card builds the
simulator and measures it; storing and serving its output is `F8-039`, and only
if the rule below says go.

# Evidence and current state

- The project has a calibrated per-game model and every regular-season game
  from 2014-15 to 2025-26, with the schedule in `core.games`.
- Spreadsheet Sports simulates 10,000 seasons once, in October, and never
  updates; it perturbs each team's rating in every simulated season so the
  tails are not too narrow. It publishes no calibration of the result.
- The served logistic model reads rolling box-score form (`team-pregame-v1`),
  which cannot be simulated forward without simulating box scores. Elo
  (`ml/elo.py`) can be carried through simulated results.
- `F8-035` turns results into seeds.

# Human decisions or resources

- [x] **Regular season only** (decided 2026-11-16): win totals, seed
      distribution, `top_6` (a direct playoff place) and `top_10` (play-in or
      better). No play-in games, no playoffs, no title: the game model is
      trained and validated on regular-season games only.
- [x] **Four variants, in order of simplicity**:
      1. `home-rate` — every remaining game at the previous season's home-win
         rate.
      2. `elo-static` — Elo ratings at the checkpoint, fixed.
      3. `elo-noise` — as 2, plus one rating shock per team per simulated
         season, drawn from a normal with the standard deviation of the Elo
         change from that point of a season to its end, estimated on earlier
         seasons only.
      4. `logistic-frozen` — the registered logistic family refitted on
         seasons before the target, rolling-form variables frozen at the
         checkpoint, schedule variables recomputed from the calendar, and the
         Elo difference shocked as in 3.
- [x] **No leakage**: everything fitted or estimated for target season `S` uses
      seasons before `S`. Elo's `K` and home advantage and the logistic
      family's settings stay as registered; that they were chosen with
      2020–2024 in view is stated in the report.
- [x] **Design**: target seasons 2020 to 2026; three checkpoints per season,
      the dates by which 25 %, 50 %, and 75 % of the league's regular-season
      games are final; results dated on or before the checkpoint are known; the
      remaining games are the ones actually played, at their played dates
      (a mild use of later rescheduling, stated); 10,000 simulated seasons per
      checkpoint; fixed seed.
- [x] **Primary score**: Brier score of `top_6`, pooled over team-seasons and
      checkpoints. Reported besides: Brier of `top_10`, mean absolute error of
      the expected wins, a ten-bin reliability table for both events, and the
      coverage of the central 80 % win interval.
- [x] **Selection, fixed before any result**: start from `home-rate`; a more
      complex variant replaces the incumbent only if the 95 % interval of the
      difference in primary score, from a bootstrap that resamples whole
      seasons, lies entirely below 0.
- [x] **Publication gate for `F8-039`**: go when the selected variant is not
      `home-rate` and its 80 % win interval covers between 70 % and 90 % of
      outcomes. Otherwise no-go: `F8-039` is deleted unrun and the result is
      recorded as a finding, not tuned away.
- [x] **A null result is an outcome.** Seven seasons is a small sample; the
      report says so next to every interval.

# Acceptance criteria

- `src/nba_data/ml/season_simulation.py`: checkpoint selection, the four
  variants behind one interface, vectorized simulation of the remaining games,
  seeding through `ml/standings.py`, and the scores — pure functions over plain
  data and arrays.
- `nba-data ml evaluate-season-simulation [--season ...] [--simulations N]
  --output <dir>` is read-only and writes `evaluation.json` and a readable
  `EVALUATION.md`: per variant and checkpoint the scores above, the selection
  steps with their intervals, the gate's outcome, and per-season tables.
- Leakage tests: changing any result dated after a checkpoint leaves every
  probability of that checkpoint unchanged; changing a season after `S` leaves
  the fitted parts for `S` unchanged.
- Unit tests: a two-team toy league solved by hand; a season with no games
  left (probabilities are 0 or 1); a checkpoint before any game; the same seed
  gives identical output and a different seed does not; the shock's standard
  deviation uses earlier seasons only; each selection and gate branch.
- The whole evaluation at 10,000 simulations finishes in under 30 minutes on
  the owner's machine; review records the runtime.
- `docs/ml/SEASON_SIMULATION_EVALUATION.md` records the design, the numbers,
  the selection, and the go or no-go, dated; `PREDICTOR_PLAN.md` gains a
  season-simulation section pointing at it.

# Scope

`src/nba_data/ml/season_simulation.py`, one CLI command, tests, one new
document, and `PREDICTOR_PLAN.md`.

# Out of scope

Any table, revision, registration, or served output (`F8-039`). Play-in,
playoffs, and title odds. Injuries and availability. Tuning a variant after
seeing its score.

# Impact

- A new evaluation command; the served model and its forecasts do not change.

# Cross-track impact

- None. `F8-039` creates the handoff if the gate says go.

# Implementation notes

- A logistic model is linear in log-odds, so the Elo shock moves each game's
  logit by `coefficient × shock difference / scale`; simulate as one
  `simulations × games` matrix instead of looping.
- Keep `numpy` imports behind `ml/_numpy.py` as the rest of `ml/` does, and
  `sklearn` out of the simulator itself.
- 2019-20 and 2020-21 are short or interrupted seasons; report them apart as
  well as pooled.

# Durable knowledge updates

- `docs/ml/SEASON_SIMULATION_EVALUATION.md` (new).
- `docs/ml/PREDICTOR_PLAN.md`.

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
