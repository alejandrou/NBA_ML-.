---
id: F8-030
title: Add the features schema for player-season metrics
track: data
areas:
  - database-schema
  - testing
  - documentation
priority: 78
depends_on:
  - F8-026
  - F8-027
  - F8-028
  - F8-029
read:
  - docs/architecture/SYSTEM_DESIGN.md
  - docs/architecture/PLAYER_METRICS.md
  - docs/validation/MIGRATION_HEAD_HANDOVER.md
  - docs/decisions/0005-use-alembic-migrations.md
  - src/nba_data/db/models/ml.py
  - src/nba_data/db/models/core.py
  - src/nba_data/features/dictionary.py
  - alembic/versions/0012_ml_predictions.py
  - tests/unit/test_ml_db_models.py
  - tests/unit/test_migration_snapshots.py
validation:
  - uv run pytest tests/unit/test_features_db_models.py tests/unit/test_migration_snapshots.py
  - uv run pytest tests/integration/test_features_schema_postgres.py
  - uv run ruff check .
  - uv run mypy src/nba_data
  - uv run pytest
  - bash scripts/validate_database.sh
  - uv run python scripts/validate_tasks.py
critical_actions:
  - Applying the features revision to the persistent nba database — from merged origin/main, after a verified backup, with the owner's direct instruction. This card creates the revision file and applies it only to a disposable database.
---

# Goal

Create the `features` schema and the six tables that hold generated
player-season metrics, their ranks, role definitions, profiles, and awards, and
record the decision that generated metrics are a served product resource. No row is
written here; `F8-031` builds and loads them.

# Evidence and current state

- `SYSTEM_DESIGN.md` lists generated metrics under Planned Direction: stored in
  `features`, never mixed into `core` or `stats`, formula versions recorded.
- The Alembic head is `0013_portable_lineage_checks`. `ml` (revision 0012) is
  the model for a generated-data schema: frozen check text pinned to the models
  by a unit test, JSONB where the shape is versioned by definition.
- The current season has no `core.player_seasons` rows (`F8-014` gave it 30
  team-seasons and no player-seasons), and `stats.player_game_totals`
  references `core.players` directly for that reason. `F8-038` needs to store
  box-derived metrics for exactly those players.
- `F8-026` to `F8-029` fix what has to be stored: 37 metric definitions, values
  with a null reason, ranks per cohort, a profile per player-season, awards.

# Human decisions or resources

- [x] **Generated metrics are served** (decided 2026-11-16). ADR 0023 records
      it: metrics, ranks, roles, and awards parsed from official text are
      computed by the `data` track, stored in `features` with their definition
      version, and read by the API as stored. The API still computes nothing.
      The contract amendment itself is `F6-023`'s.
- [x] **Grain key is `(player_id, season_id)`**, with foreign keys to
      `core.players` and `core.seasons` — not `player_season_id` — so a season
      without official player-season rows can hold derived values.
- [x] **The dictionary is stored**, not imported by the API from code: the
      definitions served always match the values stored beside them.
- [x] **Tables**:
      - `features.metric_definitions` — `definition_version`, `metric_key`,
        `source` (`official_tables`, `box_scores`), `category`, `label`,
        `description`, `formula`, `unit`, `higher_is_better` (null = neutral),
        `weight` `numeric(4,2)`, `decimals`, `display_order`. Unique
        `(definition_version, metric_key)`.
      - `features.player_season_metric_values` — `player_id`, `season_id`,
        `season_type` (`regular`, `postseason`), `metric_definition_id`,
        `value` `numeric(12,4)`, `null_reason` (`missing_input`,
        `zero_denominator`, `no_attempts`), `computed_at`. Exactly one of
        `value` and `null_reason` is set. Unique `(player_id, season_id,
        season_type, metric_definition_id)`. Index `(metric_definition_id,
        season_id, season_type)`.
      - `features.player_season_metric_ranks` — `metric_value_id` (cascade on
        delete), `cohort` (`league`, `guards`, `wings`, `bigs`), `percentile`
        `numeric(5,2)` in 0 to 100, `rank` ≥ 1, `cohort_n` ≥ `rank`. Unique
        `(metric_value_id, cohort)`. Index `(cohort, rank)`.
      - `features.player_season_profiles` — `player_id`, `season_id`,
        `season_type`, `metrics_definition_version`, `roles_definition_version`,
        `games`, `minutes`, `qualification_minutes`, `qualified`,
        `position_estimate` `numeric(5,4)` in 1 to 5, `position_source`
        (`court_share`, `listed_position`, `previous_season`),
        `position_group` (`guard`, `wing`, `big`), `offensive_role`,
        `defensive_role`, `category_scores` JSONB, `computed_at`. Unique
        `(player_id, season_id, season_type, metrics_definition_version)`.
      - `features.player_season_awards` — `player_id`, `season_id`,
        `definition_version`, `award` (the ten keys of `F8-029`), `vote_rank`
        ≥ 1, `team_number` 1 to 3. Shape per award: `all_star` has neither,
        `all_nba` and `all_defensive` have `team_number` only, the rest have
        `vote_rank` only. Unique `(player_id, season_id, definition_version,
        award)`.
- [x] **Role definitions are stored too** (added 2027-01-02, from the review of
      `F8-028`): `features.role_definitions` — `definition_version`, `side`
      (`offensive`, `defensive`), `role_key`, `label`, `description`,
      `display_order`. Unique `(definition_version, side, role_key)`. The
      profile keeps only the role's key, and the web takes its wording from the
      API, so without this table the labels and sentences of `F8-028` would
      never leave the code.
- [x] **Shape of `category_scores`** (same date): `{cohort: {category: {"score",
      "metrics_used"}}}` for `league` and the player's group cohort. `score` is
      a JSON number with two decimals or null. The column and both roles are
      null for an unqualified player.
- [x] **Revision number**: the next free one when the card starts (`0015` once
      F8-046's `0014` merges), with `down_revision` set to the head on
      `origin/main`.
- [x] **No stored season on the values table beyond `season_id`**, and no
      composite key into `core.player_seasons`: `core` is not changed by this
      card.

# Acceptance criteria

- `docs/decisions/0023-serve-generated-player-metrics-from-features.md`:
  context, the decision above, what it does not allow (the API computing or
  aggregating, metrics in `stats`, unversioned values), and consequences.
- `src/nba_data/db/models/features.py` with the six models; one revision
  creating the schema and tables with every check condition frozen as literal
  text; `downgrade` drops them and the schema.
- `tests/unit/test_features_db_models.py` pins each check condition to the
  revision's text and the allowed values to the constants in
  `src/nba_data/features/` (season types, cohorts, null reasons, position
  groups and sources, role keys, award keys), as `test_ml_db_models.py` does for
  `ml`.
- `tests/unit/test_migration_snapshots.py` covers the new head.
- `tests/integration/test_features_schema_postgres.py` on disposable
  PostgreSQL: upgrade to head and downgrade one step; each constraint rejects
  its violation (value and reason both set, both null, unknown cohort, unknown
  season type, percentile 100.01, `cohort_n` below `rank`, an `all_nba` award
  without `team_number`, an `all_star` with a rank, a duplicate natural key);
  deleting a value row removes its ranks.
- `SYSTEM_DESIGN.md` gains a `features` schema section and the six natural
  keys; `MIGRATION_HEAD_HANDOVER.md` gains the revision, stating that the
  tables are created empty and need no data preflight.

# Scope

`src/nba_data/db/models/features.py`, one file under `alembic/versions/`, the
two unit tests, one integration test, ADR 0023, and the two documents.

# Out of scope

Writing any row (`F8-031`). Applying the revision to `nba`. Any change to
`core`, `stats`, or `ml`. Tables for simulations (`F8-039`) or lineup metrics
(`F8-040`).

# Impact

- A new schema, a new Alembic head, and a new models module.

# Cross-track impact

- Additive: six new `features` tables for the metrics routes. `F6-023` was
  written for five: say in the entry that it also has to serve the role labels
  and descriptions, which `F7-006` shows. The consumer cards already exist —
  `F6-023` and `F6-024` — so no handoff card is created; record the Open entry in `tasks/CROSS_TRACK.md` pointing at `F6-023` when
  this card moves to review.

# Implementation notes

- Derive the allowed values in the models from the `features` constants, but
  write them as literals in the revision: a revision never imports application
  constants.
- If the head moved since this card was written, rebase the revision number and
  `down_revision`; never renumber a merged revision.

# Durable knowledge updates

- `docs/decisions/0023-serve-generated-player-metrics-from-features.md` (new).
- `docs/architecture/SYSTEM_DESIGN.md`.
- `docs/validation/MIGRATION_HEAD_HANDOVER.md`.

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
