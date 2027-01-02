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

- None.

# Implementation notes

- Thresholds are in the units the columns store; `F8-026` pins those units in a
  test — reuse it.
- `rebounder` appears twice on purpose: the second rule admits wings.

# Durable knowledge updates

- `docs/architecture/PLAYER_METRICS.md`.

# Review evidence

## Branch review

- Reproduced a division by zero in `category_score` with only zero weights.
  The season scorer already filters these out. The helper now also ignores them
  and returns a null score with zero metrics used when none contribute.
- Corrected the description of `perimeter_helper`, which called every such player a
  guard or wing; one with no position estimate lands there too. The assignment
  rules still follow the approved thresholds.
- Added tests for zero weights, for 19 usable values in a group of 20, and for
  a report with both scored and null results.
- All 88 subsets of the six categories' weighted metrics agreed with an exact
  fraction calculation. Both roles agreed with the test predicates in 5,000
  synthetic profiles with missing values and overlapping rules (seed 28).
- Checked the saved 2016 and 2026 regular-season role counts against the table
  below. In those reports and the 2026 postseason report, both role totals and
  all scored plus null counts matched their populations. Quartiles were ordered
  and within 0 to 100. This check used the existing JSON files. The stability
  figures below come from the original database run.
- **Missed downstream, now on `F8-030`:** no planned table stored the role labels
  and descriptions this card writes, and the web takes its wording from the API, so
  it could only have shown keys such as `go_to_scorer`. `F8-030` now plans
  `features.role_definitions`, fixes the JSON shape of `category_scores`, and checks
  the role keys. `F8-031` reports the role definitions it writes. `F6-023` still has
  to serve them: `F8-030` says so in its cross-track entry.
- `PLAYER_METRICS.md` said both that "everyone else" never takes in missing data and
  that a player with no position can land there. Only the second is true.

## Where the result differs from the card's wording

- **`primary_creator` cannot match only its own rule.** AST% ≥ 28 and USG% ≥ 20
  always passes `secondary_handler` too (AST% ≥ 18 and USG% ≥ 18). Its test player
  matches both and gets the first. Every other role has a player who matches one
  rule only.
- **2026 has no following season yet.** 2026-27 has no official player rows, so the
  stability of roles is given for 2016 to 2017 and for 2025 to 2026.
- `docs/architecture/IMPACT_MAP.md` is outside the stated scope; it lists the
  modules and tests of this area.

## Automated validation

Run on 2027-01-02, after the review changes. The full suite ran as parallel groups
covering all 2893 tests.

| Command | Result |
|---|---|
| The card's four focused test files | 128 passed |
| `uv run ruff check .` | passed |
| `uv run mypy src/nba_data` | no issues, 135 files |
| `uv run pytest` | 2551 passed, 342 skipped (they need a PostgreSQL test database) |
| `features report-player-metrics --season 2026 --output reports/features/f8-028` | exit 0; a rerun leaves the same bytes |
| The same for 2016 and for the 2026 postseason | exit 0 |
| `uv run python scripts/validate_tasks.py` | passed |

The 342 PostgreSQL tests were not run. The query reads the same columns as before.

**Role counts**, qualified players of the regular season:

| Offensive role | 2016 | 2026 | | Defensive role | 2016 | 2026 |
|---|---|---|---|---|---|---|
| `primary_creator` | 26 | 30 | | `rim_protector` | 23 | 29 |
| `go_to_scorer` | 11 | 17 | | `rebounder` | 34 | 29 |
| `secondary_handler` | 37 | 59 | | `versatile_defender` | 28 | 42 |
| `connector` | 16 | 17 | | `ball_hawk` | 34 | 42 |
| `interior_scorer` | 27 | 6 | | `big_helper` | 65 | 65 |
| `rim_runner` | 42 | 26 | | `perimeter_helper` | 166 | 172 |
| `stretch_big` | 21 | 52 | | null | 0 | 0 |
| `spot_up_shooter` | 48 | 104 | | **Qualified** | **350** | **379** |
| `slasher` | 11 | 5 | | | | |
| `play_finisher` | 111 | 63 | | | | |
| null | 0 | 0 | | | | |

**Stability**, among the players qualified in both seasons:

| Seasons | Players | Same offensive role | Same defensive role |
|---|---|---|---|
| 2016 to 2017 | 291 | 185 (63.6 %) | 217 (74.6 %) |
| 2025 to 2026 | 290 | 177 (61.0 %) | 206 (71.0 %) |

Over the 26 pairs from 2000 to 2026 the offensive share is 59 % to 71 % and the
defensive one 68 % to 79 %.

**Independent checks**, read-only, nothing committed:

- The roles recomputed in SQL for all 27 seasons and both season types: 12,588
  qualified player-seasons, no difference.
- The scores recomputed with exact fractions for the same seasons: 151,056 scores,
  no difference. Two are null, both the shooting score of one postseason player.
- The 2026 report equals the one of `F8-027` in everything but the two new sections.
- 73 deliberate faults in the rules, scores, and report, one at a time in a scratch
  copy: the tests caught 71. The other two change no result: `connector` below 18.1
  instead of 18 (rule 3 already took those players), and DBPM ≥ 0.499 instead of 0.5
  (it is published with one decimal).

## Manual happy path

1. `uv run nba-data features report-player-metrics --season 2026 --output reports/features/try-028`
2. Look at `roles` on the console.
3. Open `reports/features/try-028/player-metrics-2026-regular.json` and look at
   `category_scores`, at the end.
4. Run the same command again.

Expected result: `roles` shows the 2026 counts above, which add up to 379 on each
side; each of the six categories has a distribution for `league`, `guards`, `wings`,
and `bigs`, with `impact` in the league from 1.31 to 99.60; the second run exits 0
and leaves the file as it was.

## Manual sad path

1. `uv run nba-data features report-player-metrics --season 1999 --output reports/features/try-028`
2. Change one number under `roles` in the 2026 report and run the happy-path command
   again.

Expected result: 1 says there are no regular aggregate rows and exits 1, writing
nothing; 2 refuses to replace the file and exits 1.

## Known limitations

- The report gives counts and distributions, not each player's role. Those arrive
  with the stored profiles (`F8-031`).
- `play_finisher` is what is left over, and includes mid-range scorers with a USG% of
  20 to 27. `PLAYER_METRICS.md` says so.
- The thresholds do not follow the era, so role counts are not comparable across
  decades.
