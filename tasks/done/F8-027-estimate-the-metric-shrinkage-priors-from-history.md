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

## Result

| Rate | Pairs, fit / held-out | Site K | Best K in the fit | Held-out ratio | Rule's outcome | K now |
|---|---|---|---|---|---|---|
| `fg3` | 7481 / 1281 | 100 | 300 | 94.4 % | adopt | **300** |
| `ft` | 8547 / 1299 | 50 | 25 | 99.6 % | keep, gain too small | **50** |
| `rim_fg` | 8661 / 1321 | 50 | 100 | 96.9 % | adopt | **100** |

Effect on the 379 qualified players of 2025-26: `fg3` moves a league percentile by
1.6 points at the median and 12.5 at most (`claxtni01`), and `rim_fg` by 1.1 and
6.7. No other metric changes.

## Choices the card left open

- **"At least one attempt" means above zero.** One rim attempt out of three shots
  is estimated as 0.999, so a literal 1 would drop real attempts. For threes and
  free throws both readings are the same.
- **The site's constants are fixed in the evaluation**, not read from the metric.
  Otherwise a rerun would compare the adopted constants with themselves.
- The evaluation calls the metric's own shrinkage and league-rate functions. They
  became public in `player_season_metrics.py`. Their results did not change; the
  shortcut for a rate equal to the league's is explained under Branch review.
- `docs/architecture/IMPACT_MAP.md` is outside the stated scope; it lists the
  package's commands, modules, and tests.

## Automated validation

Run on 2027-01-01, and again on 2027-01-02 after the last change.

| Command | Result |
|---|---|
| `uv run pytest` on the three focused files | 146 passed |
| `uv run ruff check .` | passed |
| `uv run mypy src/nba_data` | no issues, 133 files |
| `uv run pytest`, as parallel groups covering all 2781 tests | 2439 passed, 342 skipped (integration, no disposable PostgreSQL) |
| `uv run nba-data features evaluate-shrinkage --output reports/features/f8-027` | exit 0, before and after changing the constants, same bytes |
| `uv run python scripts/validate_tasks.py` | passed |

**Independent checks**, nothing committed:

- All 66 losses and the six pair counts recomputed in SQL: no difference at ten
  decimals.
- 20 deliberate faults in the seasons, pairs, loss, rule, and constants, one at a
  time in a scratch copy: the focused tests caught all 20.

The PostgreSQL integration lane was not run: no query, model, or migration changed.

## Branch review

- After the fix, 146 focused tests passed. The full suite passed 2439 tests
  with 342 skipped and 7 warnings. Ruff, mypy, and task validation in both
  worktrees passed.
- A shooter at the league rate (1 of 3, then 1 of 4) gave K = 50 a rounding
  advantage over K = 0. The shared formula now returns the league rate directly
  when the rates match. The regression test failed before the fix and passed
  after it. The read-only CLI calculation matched the saved JSON byte for byte
  with publication intercepted in memory.
- Keeping the fit fixed and omitting each held-out pair year in turn, the ratio
  of best-fit loss to site loss ranged from 94.06 % to 94.94 % for threes and
  96.05 % to 97.74 % at the rim. Both clear the 99 % threshold in every run.
  For free throws, omitting 2025 → 2026 gives 98.93 %, enough to adopt K = 25.
  All three years together give 99.56 %, so the prescribed rule keeps K = 50.

- Second pass, 2027-01-02: the saved report was reproduced byte for byte and the
  drop-one-year ratios above were confirmed. The fit picks the same K (300, 25,
  100) whichever of its 23 seasons is left out.
- The metric descriptions said a rate is pulled "when he takes few". With the new
  constants the median qualified player's own shots carry only 41 % of `fg3` (11 %
  in the postseason). The three descriptions now say "more the fewer he takes",
  and `PLAYER_METRICS.md` gives the figures.
- `F8-028` scores percentiles and compares none of the three rates with a fixed
  threshold, so the new constants break nothing it plans.

## Manual happy path

1. `uv run nba-data features evaluate-shrinkage --output reports/features/try-027`
2. Open `reports/features/try-027/shrinkage-evaluation.json`; compare `outcome`,
   `prior`, and the losses with the table in `docs/architecture/PLAYER_METRICS.md`.
3. Run the same command again.

Expected result: 300, 50, and 100 for `fg3`, `ft`, and `rim_fg`; the second run
exits 0 and leaves the file as it was.

## Manual sad path

1. Change one number in that report and run the command again.
2. Run the command without `--output`.

Expected result: 1 refuses to replace the file and exits 1; 2 is a usage error,
exit 2.

## Known limitations

- A partially loaded season can still form pairs. The empty-season and empty-pair
  checks cannot establish completeness. The saved run skipped zero rows for all
  three rates.
- Only players who returned for a next season are measured, and only regular
  seasons. The postseason uses the same constants.
- In the 2020s alone the best K is 400 for threes and 50 for free throws. That
  decade includes the held-out pairs, and the card keeps one constant per rate.
- The 2026 and 2000 reports of `F8-026` in `reports/features/f8-026/` used the old
  constants. Writing a new report to that folder is refused; use another one.
