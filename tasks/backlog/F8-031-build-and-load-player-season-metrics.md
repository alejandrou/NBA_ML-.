---
id: F8-031
title: Build and load player-season metrics
track: data
areas:
  - database-read
  - data-quality
  - testing
  - documentation
priority: 77
depends_on:
  - F8-030
read:
  - docs/architecture/SYSTEM_DESIGN.md
  - docs/architecture/PLAYER_METRICS.md
  - docs/domain/BUSINESS_RULES.md
  - src/nba_data/db/models/features.py
  - src/nba_data/db/load_guard.py
  - src/nba_data/db/load_lock.py
  - src/nba_data/ml/register.py
  - src/nba_data/scraping/loaders/games.py
  - src/nba_data/cli/main.py
validation:
  - uv run pytest tests/unit/test_features_build.py tests/unit/test_cli_features.py tests/unit/test_load_guard.py
  - uv run pytest tests/integration/test_features_build_postgres.py
  - uv run ruff check .
  - uv run mypy src/nba_data
  - uv run pytest
  - bash scripts/validate_database.sh
  - uv run python scripts/validate_tasks.py
critical_actions:
  - Running the features build against the persistent nba database — after F8-030's revision is applied there, from merged origin/main, with the owner's direct instruction. Review uses a disposable database.
---

# Goal

One idempotent command that computes the metrics, ranks, profiles, and awards
of `F8-026` to `F8-029` and writes them to the `features` tables of `F8-030`,
season by season, with a report. After the owner runs it on `nba`, the app
track has data to serve.

# Evidence and current state

- The formulas, cohorts, percentiles, roles, scores, and awards parser are pure
  functions with read-only reports (`F8-026` to `F8-029`).
- The tables exist and are empty (`F8-030`).
- Every database writer runs `require_load_target` (`db/load_guard.py`) and the
  exclusive load lock (`db/load_lock.py`), and takes an explicit
  `--execute-approved-...` flag before an engine is constructed.

# Human decisions or resources

- [x] **Command**: `nba-data features build-player-metrics
      --execute-approved-features-build [--season <end year> ...]
      [--season-type regular|postseason] [--output <dir>]`. Without `--season`
      it builds every season that has official aggregate rows. The flag is
      required before any engine exists.
- [x] **One transaction per season and season type**, committed on its own: a
      failing season writes nothing and the others load.
- [x] **Idempotent by value**: a row whose stored value, reason, ranks, or
      profile equals the computed one is left untouched, `computed_at`
      included. A rerun over unchanged `stats` reports everything `unchanged`
      and writes nothing.
- [x] **Rows that no longer apply are deleted** in the same transaction — a
      player who lost qualification loses his ranks; a cohort that fell under
      20 loses all of them — and counted in the report.
- [x] **One stored version per source.** Writing a definition version different
      from the stored one for the same `source` replaces it for the seasons
      being built and refuses to leave a season on the old version: a version
      change requires building every season in the same run. Generated rows are
      reproducible from `stats` and code, so replacing them loses nothing.
- [x] **Awards** load from the regular-season aggregate only; an unrecognised
      token or a family conflict quarantines that player-season's awards, is
      reported, and makes the command exit non-zero while the metrics still
      load.
- [x] **Seasons without official rows are refused**, not built from box scores;
      that is `F8-038`, under its own definition.

# Acceptance criteria

- `src/nba_data/features/build.py`: reads through `player_season_inputs.py`,
  computes with the pure modules, and writes with portable
  select-then-insert/update logic, transaction control left to the caller.
- The CLI command runs the load-target guard and the exclusive load lock, and a
  test proves it constructs no engine without the approval flag.
- The JSON report gives, per season and season type: metric and role definitions
  written, values inserted, updated, unchanged, and deleted, ranks likewise, profiles
  likewise, awards likewise, null counts by reason, cohort sizes, quarantined
  awards with their reason, and the definition versions. Non-zero exit when a
  season fails, has no rows, or has quarantined awards.
- Unit tests: insert, update, unchanged, and delete paths; the version
  replacement rule and its refusal; a failing season leaves the others
  committed.
- `tests/integration/test_features_build_postgres.py` on disposable
  PostgreSQL: seed two seasons of official rows, build, assert stored values
  and ranks against the pure functions, rerun and assert zero writes, change
  one input and assert exactly the affected values and ranks change.
- Review records a full build on a disposable database restored from the
  latest `nba` backup: row counts per table, runtime, and the report.
- `SYSTEM_DESIGN.md` documents the command beside the other writers;
  `PLAYER_METRICS.md` documents how to rebuild after a `stats` reload.

# Scope

`src/nba_data/features/build.py`, the CLI command, tests, and the two
documents.

# Out of scope

Applying the revision or running the build on `nba` (owner steps). Scheduling
the build after each stats load. The API. Box-derived metrics (`F8-038`).

# Impact

- A new database writer, guarded like the others.

# Cross-track impact

- Additive: once run on `nba`, the `features` tables hold rows for `F6-023` and
  `F6-024`. Record it under the same Open entry `F8-030` created, or a new one
  pointing at `F6-023`, when this card moves to review.

# Implementation notes

- About 13,000 regular player-seasons × 37 metrics is under 500,000 value
  rows; build per season in memory, no streaming needed.
- Compare `Decimal` values after quantizing, so a rerun never sees a phantom
  difference.

# Durable knowledge updates

- `docs/architecture/SYSTEM_DESIGN.md`.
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
