---
id: F8-044
title: Add the play-by-play schema and loader
track: data
areas:
  - database-schema
  - scraping
  - data-quality
  - testing
  - documentation
priority: 96
depends_on:
  - F8-043
read:
  - docs/ml/PREDICTOR_PLAN.md
  - docs/validation/MIGRATION_HEAD_HANDOVER.md
  - src/nba_data/db/models/core.py
  - src/nba_data/db/models/stats.py
  - src/nba_data/scraping/loaders/games.py
  - src/nba_data/scraping/offline_games_backfill.py
  - src/nba_data/cli/main.py
  - alembic/versions/0013_portable_lineage_checks.py
  - scripts/preflight_migration_data.py
  - tasks/CROSS_TRACK.md
validation:
  - uv run pytest tests/unit/test_play_by_play_loader.py tests/unit/test_play_by_play_lineups.py
  - uv run pytest tests/integration/test_play_by_play_schema_postgres.py tests/integration/test_play_by_play_loader_postgres.py
  - uv run nba-data backfill play-by-play --help
  - bash scripts/validate_database.sh
  - uv run ruff check .
  - uv run mypy src/nba_data
  - uv run pytest
  - uv run python scripts/validate_tasks.py
critical_actions:
  - None here. The revision is written and tested on a disposable database only; applying it to nba and loading are F8-045.
---

# Goal

Store play-by-play in `stats` — feeds, events, participants, period-start
lineups, and each game's reconciliation status — with one idempotent, cache-only
loader, so `nba` can hold every game's events.

# Evidence and current state

- The head revision is `0013`. `core.games` (unique
  `basketball_reference_game_id`) and `core.players` exist; `stats` tables carry
  `_LineageMixin` (source URL, cache path, parser version, timestamps).
- `backfill games` (`cli/main.py:732`) is the pattern: an explicit approval flag,
  `_require_write_target`, `_locked_load`, per-season reports, `--require-complete`.
- `PREDICTOR_PLAN.md` (Play-by-play events) fixes the grain: the event key
  includes the feed version, the clock is never a key, original text is kept
  beside the normalized class, unresolved actors keep their external id and are
  flagged, and each source correction is a content-identified version.
- F8-043 produces the classified events, roles, lineups, and status.

# Human decisions or resources

- [x] **What is stored** (owner, 2026-11-29): the three `stats.play_by_play_*`
      tables of the plan, plus period-start lineups and each game's
      reconciliation status. `features.possessions` and `features.lineup_stints*`
      stay out unless F8-015 keeps model features.

# Acceptance criteria

- Revision `0014` creates, in `stats`:
  - `play_by_play_feeds` — one row per game and content hash: game FK, lineage,
    content hash, reconstruction version, reconciliation status (check
    constraint on F8-043's four values), plus-minus lines compared and exact,
    `is_current` with at most one current feed per game (partial unique index).
  - `play_by_play_events` — feed FK, `sequence` (unique per feed), period, clock
    text, seconds remaining, side, type, subtype, description, points, visitor
    and home score.
  - `play_by_play_participants` — feed FK, event sequence, ordinal, role, the
    Basketball Reference player id as published, the resolved `core.players` FK
    (nullable) and a `resolved` flag.
  - `play_by_play_period_lineups` — feed FK, period, team FK, player FK; empty
    for a period that did not resolve.
  - Indexes on game, player, and (feed, sequence); deletes cascade from feed.
- Downgrade drops them; the preflight script knows the new tables.
- `nba-data backfill play-by-play --season N ... --execute-approved-play-by-play-backfill
  [--require-complete] [--output dir]` loads cached pages for the season's
  selected games: an unchanged page is a no-op, a changed page adds a feed and
  moves `is_current`, an unknown player id is stored unresolved and counted.
  Reports per season: games, feeds added, events, participants, unresolved ids,
  status counts, documented exceptions.
- **Games without a `core.games` row.** Seven selected games have a cached box
  score but were quarantined by F8-018 as source errors and are absent from
  `core.games` (`GAME_DATASET_ACQUISITION.md`, *Quarantines — source errors*;
  `PLAY_BY_PLAY_ACQUISITION.md`, *Which games*): `201703250LAC`,
  `201711110UTA`, `201711240DEN`, `201712040NOP`, `202212250DEN`,
  `202303020GSW`, `202311210PHI`. The loader holds them as one named constant
  citing that table. Each is skipped, writes nothing, and is listed in its
  season's report as a documented exception with its F8-018 code; it does not
  fail the season, including under `--require-complete`. Any other selected
  game missing from `core.games` fails the season. A documented exception that
  has a `core.games` row is loaded normally and reported as a stale exception.
  Coverage is required for the other 14,435 games.
- Tests: rerun writes nothing; a changed page adds a version and keeps the old
  one; one current feed per game is enforced by the database; unresolved ids are
  kept; missing pages fail only with `--require-complete`; a documented
  exception without a `core.games` row is reported and does not fail
  `--require-complete`; an undocumented game without a `core.games` row fails
  the season; a documented exception that has a row is loaded and flagged
  stale; refuses without the approval flag or against a read-only target.
- `MIGRATION_HEAD_HANDOVER.md` documents `0014`. A handoff card in the app
  track's `tasks/planning/` and an Open entry in `tasks/CROSS_TRACK.md` (additive).

# Scope

`alembic/versions/0014_*`, `db/models/stats.py`, the loader and backfill module,
the CLI command, preflight, their tests, handover doc, cross-track entry.

# Out of scope

Applying the revision to `nba`, loading `nba` (F8-045). Possessions, stints,
features, API routes.

# Impact

- Four new `stats` tables (about 6–7 million events and 10 million participants
  for 12 seasons); one new CLI command.

# Cross-track impact

- Additive: new `stats.play_by_play_*` tables the app may read later; handoff
  card and `CROSS_TRACK.md` entry written by this card.

# Implementation notes

- Use bulk inserts per game inside one transaction per season, as the games
  loader does, and refresh planner statistics at the end.
- Season selection reuses `select_season_games`, so the loader covers exactly
  the games F8-041 plans.

# Durable knowledge updates

- `docs/validation/MIGRATION_HEAD_HANDOVER.md` — revision `0014`.
- `docs/ml/PREDICTOR_PLAN.md` — the play-by-play tables as built.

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
