---
id: F8-027
title: Estimate the metric shrinkage priors from history
track: data
areas:
  - database-read
  - data-quality
  - testing
  - documentation
priority: 81
depends_on:
  - F8-026
read:
  - docs/architecture/PLAYER_METRICS.md
  - src/nba_data/features/player_season_metrics.py
  - src/nba_data/features/player_season_inputs.py
  - src/nba_data/ml/evaluation.py
validation:
  - uv run pytest tests/unit/test_metric_shrinkage.py tests/unit/test_player_season_metrics.py tests/unit/test_cli_features.py
  - uv run ruff check .
  - uv run mypy src/nba_data
  - uv run pytest
  - uv run nba-data features evaluate-shrinkage --output reports/features/f8-027
  - uv run python scripts/validate_tasks.py
critical_actions:
  - None. A read-only experiment over the loaded official tables; no acquisition, no database write.
---

# Goal

Replace three borrowed constants with measured ones. `player-season-metrics-v1`
shrinks three-point, free-throw, and rim accuracy toward the league rate with
prior sizes copied from Spreadsheet Sports (100, 50, 50 attempts). Twenty-seven
loaded seasons can say which prior size best predicts a player's next season.
The rule below is fixed before any number is seen, and the constants are settled
before `F8-031` stores the first row.

# Evidence and current state

- `F8-026` defines `fg3`, `ft`, and `rim_fg` as
  `(makes + K × league rate) / (attempts + K)` with provisional `K`.
- The site gives no justification for its constants.
- `stats.player_season_totals` and `stats.player_season_shooting` hold the
  makes and attempts for 2000 to 2026; rim attempts are estimated as
  `fga × pct_fga_0_3`.

# Human decisions or resources

- [x] **Candidates**: `K` in 0, 10, 25, 50, 75, 100, 150, 200, 300, 400, 600
      attempts, for each rate separately.
- [x] **Pairs**: one per player with at least one attempt in regular season
      `s` and in `s + 1`. Prediction: the shrunk rate of `s` with that `K` and
      season `s`'s league rate. Target: the raw rate of `s + 1`. Loss: mean
      squared error weighted by the attempts of `s + 1`.
- [x] **Fit and held-out**: fit on `s` = 2000 to 2022; held-out on `s` = 2023,
      2024, 2025. Nothing from the held-out pairs chooses `K`.
- [x] **Rule**: `K*` is the candidate with the lowest fit loss, the smaller on
      a tie. Adopt `K*` only if its held-out loss is below 99 % of the held-out
      loss of the site's constant; otherwise keep the site's constant. Both
      losses are reported either way.
- [x] **Version**: the adopted constants are written into
      `player-season-metrics-v1`, which is still unstored. After `F8-031` runs
      on `nba`, a change would be `v2`.
- [x] **No per-position or per-era prior.** One constant per rate keeps the
      definition explainable; the report shows the loss by decade so a later
      card can revisit it with evidence.

# Acceptance criteria

- `src/nba_data/features/shrinkage_evaluation.py`: pure functions for the
  pairs, the weighted loss, and the selection rule, taking rows and returning
  plain data.
- `nba-data features evaluate-shrinkage --output <dir>` is read-only and writes
  a JSON report: per rate, the fit and held-out loss of every candidate, `K*`,
  the site's constant, the decision by the rule, the pair counts, and the loss
  by decade.
- Unit tests: the loss on a hand-computed example; `K = 0` equals the raw rate;
  a very large `K` tends to the league rate; the rule's four outcomes (adopt,
  keep on the 99 % margin, keep on held-out reversal, tie picks the smaller);
  a player absent from `s + 1` forms no pair.
- The three constants in `player_season_metrics.py` equal the rule's outcome,
  and the tests of `F8-026` that depend on them are updated in the same change.
- `PLAYER_METRICS.md` records the constants, the rule, and the report's
  numbers, dated.

# Scope

One new module under `src/nba_data/features/`, a CLI command, its tests, three
constants, and the durable document.

# Out of scope

Shrinking any other metric. Aging curves. Storing anything.

# Impact

- Possibly three changed constants in a definition that is not yet stored.

# Cross-track impact

- None.

# Implementation notes

- Rim attempts are estimates from a rounded share; say so in the report and do
  not round them to integers.
- A league rate that drifts between seasons (three-point accuracy) biases every
  candidate equally; do not correct for it.

# Durable knowledge updates

- `docs/architecture/PLAYER_METRICS.md` — the constants and their evidence.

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
