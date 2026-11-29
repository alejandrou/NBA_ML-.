---
id: F8-028
title: Derive player roles and category scores
track: data
areas:
  - database-read
  - data-quality
  - testing
  - documentation
priority: 80
depends_on:
  - F8-026
read:
  - docs/architecture/PLAYER_METRICS.md
  - src/nba_data/features/player_season_metrics.py
  - src/nba_data/features/cohorts.py
  - src/nba_data/features/percentiles.py
  - src/nba_data/features/dictionary.py
validation:
  - uv run pytest tests/unit/test_player_roles.py tests/unit/test_metric_category_scores.py tests/unit/test_metric_dictionary.py tests/unit/test_cli_features.py
  - uv run ruff check .
  - uv run mypy src/nba_data
  - uv run pytest
  - uv run nba-data features report-player-metrics --season 2026 --output reports/features/f8-028
  - uv run python scripts/validate_tasks.py
critical_actions:
  - None. Pure rules over values F8-026 already computes; no acquisition, no database write.
---

# Goal

Turn the 37 metrics into something a reader can take in at a glance: one
offensive role and one defensive role per qualified player-season, by published
rules, and one score per category. Both are pure, versioned, and reported
offline; `F8-030` and `F8-031` store them.

# Evidence and current state

- The Spreadsheet Sports study recovered 10 offensive and 7 defensive role
  rules, all thresholds on `ast_pct`, `usg_pct`, `fg3a_per_fga_pct`,
  `pct_fga_0_3`, `pct_ast_fg3`, `stl_pct`, `blk_pct`, `drb_pct`, `dbpm`, and
  the position estimate. Every input is loaded.
- Its "Rim Protector" rule prefers a lineup-based number we do not have; its
  published fallback (`BLK% ≥ 4.5`) uses loaded data.
- `F8-026` provides the values, the position estimate, the cohorts, and the
  percentiles this card reads.

# Human decisions or resources

- [x] **Version**: `PLAYER_ROLES_DEFINITION_VERSION = "player-roles-v1"`,
      separate from the metrics version; a threshold change mints `v2`.
- [x] **Offensive roles**, first match wins, percentages in Basketball
      Reference units:
      1. `primary_creator` — AST% ≥ 28 and USG% ≥ 20
      2. `go_to_scorer` — USG% ≥ 28
      3. `secondary_handler` — AST% ≥ 18 and USG% ≥ 18
      4. `connector` — AST% ≥ 20 and USG% < 18
      5. `interior_scorer` — position ≥ 3.6, USG% ≥ 21, 3PAr < .25
      6. `rim_runner` — rim rate ≥ .45 and 3PAr < .15
      7. `stretch_big` — position ≥ 4.0 and 3PAr ≥ .30
      8. `spot_up_shooter` — 3PAr ≥ .45 and at least 80 % of made threes assisted
      9. `slasher` — position < 3.6, rim rate ≥ .30, USG% ≥ 18
      10. `play_finisher` — everyone else
- [x] **Defensive roles**, first match wins:
      1. `rim_protector` — BLK% ≥ 4.5 (the lineup-based criterion waits for `F8-040`)
      2. `rebounder` — position ≥ 3.6 and DRB% ≥ 24
      3. `versatile_defender` — STL% ≥ 1.5, BLK% ≥ 1.8, DBPM ≥ 0.5
      4. `ball_hawk` — STL% ≥ 2.3
      5. `rebounder` — position ≥ 2.4 and DRB% ≥ 22
      6. `big_helper` — position ≥ 3.6
      7. `perimeter_helper` — everyone else
- [x] **Who gets a role**: qualified players only. A rule with a null input
      does not match. The offensive role is null when `usg_pct` or `ast_pct` is
      null; the defensive role is null when `stl_pct`, `blk_pct`, or `drb_pct`
      is null — the catch-all never absorbs missing data.
- [x] **Category scores**: for `scoring`, `shooting`, `creation`, `defense`,
      `interior`, and `impact`, the weighted mean of the player's percentiles
      over the category's weighted metrics. Weights: `pts75` 2, `rts` 2,
      `rim_fg` 0.75, `ftr` 0.75; `fg3` 2, `fg3a75` 1.5, `ft` 1; `sce75` 2,
      `ast` 1.5, `load` 1, `unast` 0.5, `tov` 0.5; `stl` 1.5, `dbpm` 1.5,
      `dws48` 1, `drtg` 0.5; `drb` 1.5, `blk` 1, `orb` 1; `bpm` 2, `ws48` 1.5,
      `onoff` 1. Neutral metrics, `ts`, `vorp`, and the `box` category carry
      weight 0. The weights live in the dictionary.
- [x] **Score rules**: computed for the `league` cohort and for the player's
      group cohort; null when metrics holding less than half of the category's
      weight are present; the number of metrics used is kept with the score.
      2 decimals.
- [x] **No overall score**, and no role for unqualified players.

# Acceptance criteria

- `src/nba_data/features/roles.py` and `category_scores.py`, pure; the
  dictionary gains `weight` per metric and the role keys with their labels and
  one-sentence descriptions.
- `features report-player-metrics` adds the role counts, the null-role counts,
  and the distribution of each category score.
- Unit tests: one player per role, built to match exactly one rule; rule order
  (a player matching rules 1 and 2 gets 1); each threshold at its boundary;
  null inputs per the rule above; an unqualified player has no role; a score
  with one metric missing, with more than half the weight missing (null), and
  with every metric at the same percentile; the weights sum as written above.
- Review records, for 2026 and 2016, the role counts and the share of
  qualified players who keep the same offensive role in the following season —
  a description of stability, not a gate.
- `PLAYER_METRICS.md` gains the rules, the weights, and their limits (a role is
  a description of a statistical profile, not of a coach's assignment).

# Scope

Two new modules under `src/nba_data/features/`, the dictionary, the report,
tests, and the durable document.

# Out of scope

Storage (`F8-030`, `F8-031`). The lineup-based rim-protection criterion
(`F8-040`). Tuning thresholds against any outcome.

# Impact

- The report gains two sections.

# Cross-track impact

- None until stored and served (`F8-031`, `F6-023`).

# Implementation notes

- Thresholds are in the units the columns store; `F8-026` pins those units in a
  test — reuse it.
- `rebounder` appears twice on purpose: the second rule admits wings.

# Durable knowledge updates

- `docs/architecture/PLAYER_METRICS.md`.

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
