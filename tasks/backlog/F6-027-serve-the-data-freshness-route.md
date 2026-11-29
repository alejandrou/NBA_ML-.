---
id: F6-027
title: Serve the data freshness route
track: app
areas:
  - api
  - database-read
  - testing
priority: 55
depends_on:
  - F6-021
  - F6-023
read:
  - docs/architecture/API_CONTRACT.md
  - docs/architecture/API_ARCHITECTURE.md
  - docs/architecture/SYSTEM_DESIGN.md
  - src/nba_data/db/models/core.py
  - src/nba_data/db/models/ml.py
  - src/nba_data/db/models/features.py
  - src/nba_data/api/routers/health.py
  - src/nba_data/api/services/readiness.py
validation:
  - uv run pytest tests/unit/test_data_freshness_api.py tests/unit/test_data_freshness_query_repository.py tests/unit/test_api_foundation.py
  - uv run ruff check .
  - uv run mypy src/nba_data
  - uv run pytest -m "not integration and not live"
  - bash scripts/validate_database.sh
  - uv run python scripts/validate_tasks.py
critical_actions:
  - None. The route reads the database.
---

# Goal

Tell a reader how current the data is: the last game loaded, the first game
still to be played, the model in service and its last forecast date, and the
version and time of the stored metrics. Today the only public signal is "API
ready".

# Evidence and current state

- Every dataset Spreadsheet Sports publishes carries `updated` and `through`;
  the study recommends keeping "fetched", "covers through", and "computed"
  apart.
- The project keeps richer lineage per row, privately, and publishes none of
  it.
- `core.games` has `game_date` and `status`; `ml.model_versions` has the
  single active model; `ml.predictions` has `cutoff_date`;
  `features.player_season_metric_values` has `computed_at`. `F6-020`, `F6-021`,
  and `F6-023` add those tables to readiness.

# Human decisions or resources

- [x] **Route**: `GET /api/v1/data/freshness`, no parameters.
- [x] **Body**: `current_season_year` (the largest stored season),
      `latest_final_game_date`, `earliest_scheduled_game_date`,
      `active_model_version`, `latest_prediction_cutoff_date` (of the active
      model), `metrics_definition_version` and `metrics_computed_at` (the
      latest stored `official_tables` metrics). Each is `null` when nothing is
      stored; an empty database answers 200 with nulls.
- [x] **These are facts about the dataset, not statistics.** Each is a minimum
      or maximum of a stored column; the contract says so, and "the API
      computes nothing" keeps its meaning for every basketball number.
- [x] **No date depends on the clock.** "Complete through" is not derived from
      today's date; the two game dates let a reader see the gap.
- [x] **Lineage stays private**: no `fetched_at`, cache path, load journal, or
      parser version is served.
- [x] **Not part of health**: `/health/ready` keeps answering only whether the
      schema is present.

# Acceptance criteria

- `API_CONTRACT.md` gets the route, body, and the sentence above first, in a
  new `## Data freshness` section.
- `db/repositories/queries/data_freshness.py`: read-only, at most four
  statements, never mutates the Session.
- Offline tests: a populated database; an empty one (all nulls); no active
  model; an active model with no forecast; games all final (no scheduled date);
  postponed games ignored by both game dates; dates and the timestamp
  serialized as the contract's other dates are.
- `tests/integration/test_api_postgres.py` reads the route on disposable
  PostgreSQL.
- If `web/` exists, its committed OpenAPI snapshot is refreshed.

# Scope

`src/nba_data/api/` (route, schema, service, query), tests, and
`API_CONTRACT.md`.

# Out of scope

Per-table or per-season freshness. Any lineage field. A staleness judgment
("out of date") — the route states dates and the client decides what to say.

# Impact

- One new route.

# Cross-track impact

- None.

# Implementation notes

- Box-derived metrics (`F8-038`) have their own version; if they are stored,
  add `box_metrics_computed_at` rather than mixing the two under one field.

# Durable knowledge updates

- `docs/architecture/API_CONTRACT.md`.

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
