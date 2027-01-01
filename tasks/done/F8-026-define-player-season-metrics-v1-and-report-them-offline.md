---
id: F8-026
title: Define player-season-metrics-v1 and report them offline
track: data
areas:
  - database-read
  - data-quality
  - testing
  - documentation
priority: 82
depends_on: []
read:
  - docs/architecture/SYSTEM_DESIGN.md
  - docs/domain/BUSINESS_RULES.md
  - src/nba_data/db/models/stats.py
  - src/nba_data/domain/stat_dimensions.py
  - src/nba_data/ml/team_features.py
  - src/nba_data/ml/team_games.py
  - src/nba_data/cli/main.py
validation:
  - uv run pytest tests/unit/test_player_season_metrics.py tests/unit/test_metric_cohorts.py tests/unit/test_metric_percentiles.py tests/unit/test_metric_dictionary.py tests/unit/test_player_season_inputs_query.py tests/unit/test_cli_features.py
  - uv run pytest tests/integration/test_player_season_inputs_postgres.py
  - uv run ruff check .
  - uv run mypy src/nba_data
  - uv run pytest
  - uv run nba-data features report-player-metrics --season 2026 --output reports/features/f8-026
  - bash scripts/validate_database.sh
  - uv run python scripts/validate_tasks.py
critical_actions:
  - None. Pure formulas and a read-only report over the loaded official tables; no acquisition, no revision, no database write.
---

# Goal

Create `src/nba_data/features/`: the first generated player metrics, defined in
code, versioned, and computed from the official season tables already loaded —
37 metrics, their cohorts, and their percentiles — with a read-only report that
shows whether they come out clean for every season from 2000 to 2026. Nothing is
stored yet; `F8-030` and `F8-031` do that.

# Evidence and current state

- `SYSTEM_DESIGN.md` plans a `features` schema for generated metrics and
  rankings; neither it nor `src/nba_data/features/` exists.
- The reverse-engineering study of Spreadsheet Sports (owner's research folder,
  outside the repository) recovered a dictionary of 40 player metrics with
  published formulas. 37 need only columns of `stats.player_season_*`; the three
  rim-protection metrics need lineups and wait for `F8-040`.
- Every input column exists (`src/nba_data/db/models/stats.py`): `totals`
  (`fg3`, `fg3a`, `ft`, `fta`, `fga`, `pts`, `mp`, `g`), `per_game`,
  `per_poss` (`pts_per_poss`, `fg3a_per_poss`, `fg2_per_poss`, `fg3_per_poss`,
  `ast_per_poss`, `drtg`), `advanced` (`ts_pct`, `fg3a_per_fga_pct`,
  `fta_per_fga_pct`, `usg_pct`, `ast_pct`, `tov_pct`, `stl_pct`, `blk_pct`,
  `orb_pct`, `drb_pct`, `dws`, `ws_per_48`, `dbpm`, `bpm`, `vorp`), `shooting`
  (`pct_fga_0_3`, `fg_pct_0_3`, `pct_ast_fg2`, `pct_ast_fg3`,
  `pct_fg3a_corner3`), `pbp` (`pct_pg` to `pct_c`, `net_plus_minus`).
- `stats.player_season_*` and `stats.player_postseason_*` hold one official
  aggregate row per player-season; for a traded player it is the published
  multi-team row.
- The study could not reproduce the site's percentiles with any of four rank
  formulas, and the site publishes neither its cohort nor its tie rule. We
  define ours instead of copying theirs.
- The pattern to follow is `team-pregame-v1` (`ml/team_features.py`): pure
  Python, a version constant, any formula change mints a new version.

# Human decisions or resources

- [x] **Version**: `PLAYER_METRICS_DEFINITION_VERSION = "player-season-metrics-v1"`.
      A change to a formula, constant, cohort, qualification, or percentile rule
      mints `v2`. Until `F8-031` stores the first row, `v1` may still be edited
      (`F8-027` settles its shrinkage constants).
- [x] **Source rows**: the official aggregate row of each family, regular and
      postseason computed separately. Never summed from team stints. A missing
      family row makes the metrics that need it null with reason
      `missing_input`.
- [x] **Arithmetic**: `Decimal` end to end, results quantized to 4 decimals
      (`ROUND_HALF_EVEN`), so two runs give byte-identical output.
- [x] **The 37 metrics** (key — category — formula):
      - `pts75` scoring — `0.75 × per_poss.pts_per_poss`
      - `ts` scoring — `advanced.ts_pct`
      - `rts` scoring — `ts − league TS`, league TS = `Σpts / (2 × (Σfga + 0.44 × Σfta))`
      - `rim_fg` scoring — `(rim makes + K_rim × league rim FG%) / (rim attempts + K_rim)`,
        rim attempts = `totals.fga × shooting.pct_fga_0_3`, rim makes = rim attempts × `fg_pct_0_3`
      - `rim_rate` scoring, neutral — `shooting.pct_fga_0_3`
      - `ftr` scoring — `advanced.fta_per_fga_pct`
      - `fg3` shooting — `(fg3 + K_3 × league 3P%) / (fg3a + K_3)`
      - `fg3a75` shooting — `0.75 × per_poss.fg3a_per_poss`
      - `fg3r` shooting, neutral — `advanced.fg3a_per_fga_pct`
      - `corner3` shooting, neutral — `shooting.pct_fg3a_corner3`
      - `ft` shooting — `(ft + K_ft × league FT%) / (fta + K_ft)`
      - `sce75` creation — `0.75 × (fg2_per_poss × (1 − pct_ast_fg2) + fg3_per_poss × (1 − pct_ast_fg3) + ast_per_poss)`
      - `load` creation — `(usg_pct + ast_pct) / 2`
      - `ast` creation — `advanced.ast_pct`
      - `unast` creation — `1 − (fg2 × pct_ast_fg2 + fg3 × pct_ast_fg3) / (fg2 + fg3)`
      - `tov` creation, lower is better — `advanced.tov_pct`
      - `stl`, `dbpm` defense — `advanced.stl_pct`, `advanced.dbpm`
      - `dws48` defense — `advanced.dws × 48 / totals.mp`
      - `drtg` defense, lower is better — `per_poss.drtg`
      - `blk`, `drb`, `orb` interior — `advanced.blk_pct`, `drb_pct`, `orb_pct`
      - `bpm`, `ws48`, `vorp` impact — `advanced.bpm`, `ws_per_48`, `vorp`
      - `onoff` impact — `pbp.net_plus_minus`
      - `pg_pts`, `pg_trb`, `pg_ast`, `pg_stl`, `pg_blk`, `pg_mpg`, `pg_fg`,
        `pg_fg3`, `pg_ft`, and `pg_tov` (lower is better) box — the matching
        `per_game` column
- [x] **League rates** (for `rts` and the three shrunk rates) are sums over
      every aggregate row of that season and season type, qualified or not.
- [x] **Shrinkage constants**: `K_3 = 100`, `K_ft = 50`, `K_rim = 50` attempts,
      provisional. `F8-027` confirms or replaces them by a pre-registered rule
      before anything is stored.
- [x] **Null is never zero**: a null input gives null (`missing_input`); a zero
      denominator gives null (`zero_denominator`); a shrunk rate with zero
      attempts gives null (`no_attempts`) rather than the league rate, so a
      player who never shoots threes is not ranked as an average shooter.
- [x] **Qualification**: regular season `mp ≥ round(500 × G / 82)`, where `G`
      is the largest `g` of any aggregate row that season (500 in an 82-game
      season, 402 in 2011-12, and it scales during a season in progress).
      Postseason `mp ≥ 100`. Unqualified players get values and no ranks.
- [x] **Position estimate**: `Σ k × share_k / Σ share_k` over `pbp.pct_pg` (1)
      to `pct_c` (5) when the shares sum above zero (`court_share`); otherwise
      the mean of the listed positions in `advanced.position` (`PG` 1 … `C` 5,
      `SG-PG` 1.5) (`listed_position`); otherwise null. Groups: `guard` below
      2.4, `wing` from 2.4, `big` from 3.6. These thresholds are ours, v1.
- [x] **Cohorts**: `league` (every qualified player) and `guards`, `wings`,
      `bigs` (qualified players of that group). A cohort under 20 players gets
      no ranks.
- [x] **Percentile**: midrank, `100 × (worse + 0.5 × tied) / n`, where `tied`
      counts the player; 2 decimals. `worse` follows the metric's direction;
      neutral metrics rank by ascending value and are labelled style, not
      quality. `rank = 1 + number strictly better`; ties share a rank.
      `cohort_n` travels with every rank.
- [x] **No overall score.** Category scores come in `F8-028`; a single "OVR"
      would be an unvalidated ranking and is not built.
- [x] **The site's dataset is not a fixture.** It has no redistribution licence.
      Comparing a few values against it is a manual check recorded in review,
      nothing committed.

# Acceptance criteria

- `src/nba_data/features/` with `player_season_metrics.py` (pure formulas and
  the version constant), `cohorts.py` (qualification, position estimate,
  groups), `percentiles.py` (midrank, direction, ties, minimum cohort),
  `dictionary.py` (for each key: category, label, one plain-language sentence,
  formula text, unit, direction, decimals, display order, input columns), and
  `player_season_inputs.py` (one read-only query per season and season type
  joining the eight families on `player_season_id`; never mutates the Session).
- No module under `features/` imports `sklearn`, `numpy`, the API, or the
  scraping package; a test pins that.
- `nba-data features report-player-metrics --season <end year> [--season-type
  regular|postseason] --output <dir>` opens a read-only transaction and writes
  one JSON report: player rows, qualified count, `G`, the qualification
  minutes, league rates, cohort sizes, per-metric null counts by reason, and
  the top and bottom five of each metric by Basketball Reference player id. It
  exits non-zero when the season has no rows.
- Unit tests: every formula against hand-computed values; each null reason; a
  traded player (aggregate row used, stints ignored); a missing family;
  qualification at `G` = 82, 66, and 20; position from court shares, from a
  listed position, and null; percentiles with ties, both directions, a neutral
  metric, a cohort of 19 (no ranks) and of 20; the dictionary has exactly 37
  keys, each with a formula function; two runs produce identical bytes.
- An integration test loads a few player-seasons on disposable PostgreSQL and
  reads them through the inputs query.
- Review records the report for 2026, 2000, and one postseason, and explains
  every metric whose null count exceeds 5 % of qualified players.
- `docs/architecture/PLAYER_METRICS.md` states the definition, the cohort and
  qualification rules, the percentile rule, the null policy, and what the
  metrics do not measure.

# Scope

`src/nba_data/features/` (new package), a `features` Typer group in
`src/nba_data/cli/main.py`, `tests/unit/`, one integration test, the new
durable document, and a line in `SYSTEM_DESIGN.md`.

# Out of scope

Any table, revision, or write (`F8-030`, `F8-031`). Roles and category scores
(`F8-028`). Shrinkage estimation (`F8-027`). Rim protection and other lineup
metrics (`F8-040`). The API and the web.

# Impact

- A new package and CLI group; no existing behaviour changes.

# Cross-track impact

- None.

# Implementation notes

- Check the stored unit of every percentage column on real rows before writing
  thresholds or formulas (`ast_pct` is published as `28.0`, `fg3a_per_fga_pct`
  as `.250`); pin the unit in a test.
- The report writes under `reports/`, which is never committed.

# Durable knowledge updates

- `docs/architecture/PLAYER_METRICS.md` (new).
- `docs/architecture/SYSTEM_DESIGN.md` — the `features/` package in the layout.

# Review evidence

## Where the result differs from the card's wording

- **`G` is capped at 82.** The card defines `G` as the largest `g` of any row and
  also says 500 minutes in an 82-game season. Both cannot hold: a traded player
  reaches 83 to 85 games in 11 of the 27 seasons, which gives 506 to 518 minutes.
  The cap keeps 500. It decides the qualification of 25 player-seasons.
- **The assisted share of zero makes is not a missing input.** The source leaves
  it blank exactly where the makes are zero (verified in all 27 seasons, both
  season types). `sce75` and `unast` count zero assisted makes there. Read
  literally, the null rule would drop 72 of the 312 qualified players of
  1999-2000, 59 of them bigs, from both metrics. A blank share of actual makes is
  still `missing_input`.
- **`pg_fg`, `pg_fg3`, `pg_ft` are FG%, 3P%, FT%**, as in the owner's study; the
  card only said "the matching `per_game` column".
- `docs/architecture/IMPACT_MAP.md` is outside the stated scope; it said that no
  `features` package existed.

## Automated validation

Run on 2027-01-01, the full suite as parallel groups covering all 2754 tests.

| Command | Result |
|---|---|
| `uv run ruff check .` | passed |
| `uv run mypy src/nba_data` | no issues, 132 files |
| `uv run pytest` (unit, 6 groups) | 2411 passed |
| `bash scripts/validate_database.sh` (integration, disposable PostgreSQL, dropped after) | 343 passed |
| `uv run python scripts/validate_tasks.py` | passed |
| `features report-player-metrics` for 2026, 2000, and the 2026 postseason | exit 0 |

**The three reports** (`reports/features/f8-026/`, never committed):

| | 2026 regular | 2000 regular | 2026 postseason |
|---|---|---|---|
| Player rows | 582 | 439 | 230 |
| `G` used (most games) | 82 (82) | 82 (85) | 23 (23), not used |
| Minutes to qualify | 500 | 500 | 100 |
| Qualified | 379 | 312 | 128 |
| Guards / wings / bigs | 143 / 93 / 143 | 121 / 74 / 117 | 44 / 38 / 46 |
| League TS / 3P% / FT% / rim FG% | .5814 / .3596 / .7829 / .7033 | .5228 / .3530 / .7502 / .6325 | .5618 / .3476 / .7682 / .6749 |
| Missing family rows | 0 | 0 | 0 |

**Nulls above 5 % of qualified players**: only `fg3`, `corner3`, and `pg_fg3`, for
28 players in 2000 (9.0 %) and 7 in the 2026 postseason (5.5 %); none in 2026. All
of them attempted no three. `fg3` says `no_attempts`; the other two copy a column
the source leaves blank and say `missing_input`.

**All 27 seasons, both season types**, computed in one read-only run: no missing
family, no row left out of a league rate. The only other qualified nulls are
players with no free throw, no rim attempt, or no made shot.

**Independent checks**, nothing committed:

- The eight computed metrics recomputed in SQL for 2026 and 2000: 8168 values, no
  difference above 0.0001.
- Against the values the study saved from Spreadsheet Sports for 2025-26: the same
  379 players, and the published columns are identical. `fg3` and `ft` differ by
  up to 0.018 because the site rebuilds makes and attempts from rounded per-game
  numbers (reproduced to 0.0005); ours use the exact totals. `unast` differs by up
  to 0.004 and `rim_fg` by 0.001; the cause was not traced.

## Branch review

- The console counted keys in the coverage maps. It showed eight missing rows
  for 2026 even though all eight families had zero missing rows. It now prints
  the counts by family, cohort, and position source. A CLI test checks all three
  against the file.
- Rendering league rates inherited the caller's Decimal precision. At precision
  three the byte comparison raised `decimal.InvalidOperation`. Quantization now
  uses the definition's context. The same test passes with reversed input.
- Read-only checks across 2000 to 2026 covered 18,780 aggregate rows. The
  1,077 qualified rows with no three-point attempts account for the nulls in
  `fg3`, `corner3`, and `pg_fg3`. PostgreSQL reproduced the position rounding
  issue below for three qualified regular-season and two postseason rows.
- `uv run pytest -q` passed 2,412 tests and skipped 342. The disposable
  PostgreSQL lane (`uv run python scripts/validate_postgres_local.py`) passed
  all 343 integration tests, including the four input-query tests. After the
  fixes, all 182 focused tests, Ruff and mypy passed. All three reference
  reports matched the existing files byte for byte. Season 1999 exited 1.

- Second pass: 33 deliberate faults in the formulas, cohorts, ranks, query,
  report, and command, one at a time in a scratch copy; the focused tests caught
  all 33. `F8-030` now stores `position_estimate` as `numeric(5,4)`: with the two
  decimals it planned, 2.3960 (four guards) and 3.5960 (one wing) would have been
  stored as the next group's number.

## Manual happy path

1. `uv run nba-data features report-player-metrics --season 2026 --output reports/features/try`
2. Open `reports/features/try/player-metrics-2026-regular.json`; look at
   `qualified_players`, `cohort_sizes`, and `metrics.bpm.top`.
3. Run the same command again.

Expected result: 379 qualified; `bpm` led by `jokicni01` with 14.2; the second run
exits 0 and leaves the file as it was.

## Manual sad path

1. `uv run nba-data features report-player-metrics --season 1999 --output reports/features/try`
2. Change one number in the 2026 report and run the happy-path command again.
3. Add `--season-type play_in` to it.

Expected result: 1 says there are no regular aggregate rows and exits 1, writing
nothing; 2 refuses to replace the file and exits 1; 3 is a usage error, exit 2.

## Known limitations

- The shrinkage constants are provisional until `F8-027`.
