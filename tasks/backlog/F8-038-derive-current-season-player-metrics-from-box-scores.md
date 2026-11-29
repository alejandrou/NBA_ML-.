---
id: F8-038
title: Derive current-season player metrics from box scores
track: data
areas:
  - database-read
  - data-quality
  - testing
  - documentation
priority: 45
depends_on:
  - F8-031
  - F8-020
read:
  - docs/architecture/PLAYER_METRICS.md
  - docs/architecture/SYSTEM_DESIGN.md
  - docs/domain/BUSINESS_RULES.md
  - docs/validation/CURRENT_SEASON_REFRESH.md
  - src/nba_data/features/player_season_metrics.py
  - src/nba_data/features/build.py
  - src/nba_data/db/models/stats.py
  - src/nba_data/db/models/features.py
validation:
  - uv run pytest tests/unit/test_player_box_metrics.py tests/unit/test_features_build.py tests/unit/test_cli_features.py
  - uv run pytest tests/integration/test_features_build_postgres.py
  - uv run ruff check .
  - uv run mypy src/nba_data
  - uv run pytest
  - bash scripts/validate_database.sh
  - uv run python scripts/validate_tasks.py
critical_actions:
  - Running the box-metrics build against the persistent nba database — the owner's direct instruction. No acquisition and no revision.
---

# Goal

Give the season in progress a player page. The official season tables for the
current season are not loaded — its team pages give identity only — so
`player-season-metrics-v1` has nothing to compute from. The box scores are
loaded, though, and sixteen of the metrics need nothing else. This card
computes that subset from `stats.player_game_totals`, labelled as derived from
box scores and never mixed with the official values.

# Evidence and current state

- `F8-014` gave the current season 30 team-seasons, its games, and no
  `core.player_seasons` rows; `stats.player_season_*` has no row for it.
- `stats.player_game_totals` holds each line's participation, seconds, and the
  15 counters, and references `core.players` directly.
- `F8-030` keys the `features` tables on `(player_id, season_id)` and gives
  `metric_definitions` a `source` column for exactly this case.
- Spreadsheet Sports aggregates its season statistics from stored games in the
  same way.

# Human decisions or resources

- [x] **Definition**: `player-season-box-metrics-v1`, `source = box_scores`.
      Same keys and formulas as v1 where the box score is enough: the ten
      `pg_*` metrics, `ts`, `rts`, `fg3`, `fg3r`, `ftr`, `ft`. The shrinkage
      constants are v1's.
- [x] **Everything else is absent, not null**: possession, on/off, advanced,
      and shot-location metrics cannot be derived from a box score and get no
      row. Roles and category scores are not derived either.
- [x] **Only seasons without official aggregate rows.** The build refuses a
      season that has them: official values always win, and the two sources
      never coexist for one season.
- [x] **Games counted**: final games with `game_type = 'regular_season'`; a
      line counts as a game played only when the player took part. Inactive
      lines add nothing.
- [x] **Qualification**: `minutes ≥ round(500 × G / 82)`, `G` the most games
      any team has played so far. Cohort minimum of 20 as in v1.
- [x] **Position group**: the player's group in his latest stored profile from
      an earlier season (`position_source = previous_season`); none for a
      rookie, who is then ranked in the `league` cohort only.
- [x] **Rebuilt, not accumulated**: every run recomputes the season from all
      its lines, so a corrected box score corrects the metrics.

# Acceptance criteria

- `src/nba_data/features/player_box_metrics.py` (pure) and a read-only query
  aggregating a season's lines per player; `features/build.py` gains the box
  source behind `nba-data features build-player-metrics --source box-scores
  --season <end year> --execute-approved-features-build`.
- The build writes definitions, values, ranks, and profiles through the same
  idempotent path as `F8-031`, and its report states the source, `G`, the
  qualification minutes, and the latest game date included.
- Unit tests: each of the sixteen formulas from lines; a player with only
  inactive lines (no row); a traded player (lines summed across teams, the
  player counted once); a cup-final game excluded; a season that has official
  rows is refused; a rookie has no position group; rerun writes nothing.
- The integration test seeds a season of lines without official rows, builds,
  and checks stored values against the pure functions.
- `PLAYER_METRICS.md` explains the two sources and that box-derived values are
  replaced by official ones when a season's official tables are loaded;
  `CURRENT_SEASON_REFRESH.md` adds the build as the step after a game load.

# Scope

One new module and one query under `src/nba_data/features/`, the build's source
option, tests, and two documents.

# Out of scope

Per-possession and on/off estimates. Creating `core.player_seasons` rows for
the current season. Loading the current season's official tables. Running the
build automatically after a load.

# Impact

- The `features` tables gain rows for a season that had none.

# Cross-track impact

- Additive: `F6-023` already returns the `source` of the metrics it serves, so
  the route needs no change; note the new source under the existing Open entry
  in `tasks/CROSS_TRACK.md` when this card moves to review.

# Implementation notes

- When the season's official tables are eventually loaded, the next official
  build must delete that season's box-derived rows in the same transaction;
  cover it with a test here, since this card introduces the second source.

# Durable knowledge updates

- `docs/architecture/PLAYER_METRICS.md`.
- `docs/validation/CURRENT_SEASON_REFRESH.md`.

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
