---
id: F8-045
title: Load play-by-play into nba
track: data
areas:
  - scraping
  - data-quality
  - documentation
priority: 95
depends_on:
  - F8-042
  - F8-044
read:
  - docs/validation/PLAY_BY_PLAY_ACQUISITION.md
  - docs/validation/MIGRATION_HEAD_HANDOVER.md
  - docs/validation/PER_GAME_ACQUISITION_PILOT.md
validation:
  - uv run python scripts/backup_database.py create --database nba --destination <backup-dir>
  - uv run python scripts/backup_database.py verify --backup <backup-file> --compare-source
  - uv run python scripts/preflight_migration_data.py
  - uv run alembic upgrade head
  - uv run nba-data backfill play-by-play --season 2015 --season 2016 --season 2017 --season 2018 --season 2019 --season 2020 --season 2021 --season 2022 --season 2023 --season 2024 --season 2025 --season 2026 --execute-approved-play-by-play-backfill --require-complete --output reports/f8-045/nba-load
  - uv run nba-data backfill play-by-play --season 2015 --season 2016 --season 2017 --season 2018 --season 2019 --season 2020 --season 2021 --season 2022 --season 2023 --season 2024 --season 2025 --season 2026 --execute-approved-play-by-play-backfill --require-complete --output reports/f8-045/nba-rerun
  - uv run python scripts/validate_tasks.py
critical_actions:
  - Backing up nba and applying revision 0014 to it — from merged origin/main, on the owner's direct instruction.
  - Loading 2015–2026 play-by-play into nba and its rerun — from merged origin/main, on the owner's direct instruction naming the run.
---

# Goal

Put every acquired play-by-play game of 2014-15 to 2025-26 into `nba`, measure
reconciliation on all of them, and record whether the lineup gate holds for
impact features.

# Evidence and current state

- F8-042 caches the pages; F8-044 delivers revision `0014` and
  `backfill play-by-play`, proven on a disposable database.
- `scripts/backup_database.py` creates and verifies off-disk backups;
  `scripts/preflight_migration_data.py` checks data before a revision.

# Human decisions or resources

- [x] **Lineup gate** (2026-11-06): impact features continue only if at most 2 %
      of published plus-minus lines fail to reproduce across every loaded game;
      `unverified` games are reported apart, never a pass. The events load
      whatever the result.

# Acceptance criteria

- A verified backup precedes `alembic upgrade head` on `nba`, run from merged
  `origin/main`.
- The load passes `--require-complete` for all 12 seasons: 14,435 games
  loaded, and exactly the seven F8-018 quarantined games (no `core.games` row)
  reported as documented exceptions, never loaded. Any other game missing from
  `core.games` fails the load. The rerun adds zero feeds, events, and
  participants.
- Pages F8-042 recorded as `unusable` match their recorded dispositions in the
  load report.
- `PLAY_BY_PLAY_ACQUISITION.md` records per season: games, events, unresolved
  player ids, status counts, plus-minus lines exact, and the share failing; the
  total states the gate's outcome, with 2014-15 and 2015-16 shown apart (noisier
  period minutes).
- `PREDICTOR_PLAN.md` Stage 4 records the outcome, dated, and whether F8-015's
  impact part may run.

# Scope

Running the commands and recording the result.

# Out of scope

Code changes (a defect goes to a new card). Features and models (F8-015).

# Impact

- `nba` gains revision `0014` and its rows.

# Cross-track impact

- None beyond F8-044's handoff.

# Implementation notes

- Replace `<backup-dir>` and `<backup-file>` with the paths used on the day.

# Durable knowledge updates

- `docs/validation/PLAY_BY_PLAY_ACQUISITION.md`, `docs/validation/MIGRATION_HEAD_HANDOVER.md`
  (applied to `nba`, dated), `docs/ml/PREDICTOR_PLAN.md`.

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
