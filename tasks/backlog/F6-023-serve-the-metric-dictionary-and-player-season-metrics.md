---
id: F6-023
title: Serve the metric dictionary and player-season metrics
track: app
areas:
  - api
  - database-read
  - testing
priority: 72
depends_on:
  - F6-013
  - F8-031
read:
  - docs/architecture/API_CONTRACT.md
  - docs/architecture/API_ARCHITECTURE.md
  - docs/architecture/PLAYER_METRICS.md
  - docs/decisions/0023-serve-generated-player-metrics-from-features.md
  - src/nba_data/db/models/features.py
  - src/nba_data/api/schemas/common.py
  - src/nba_data/api/routers/player_stats.py
  - src/nba_data/api/services/player_stats.py
  - src/nba_data/api/services/readiness.py
  - tests/unit/test_player_stats_api.py
validation:
  - uv run pytest tests/unit/test_metrics_api.py tests/unit/test_player_metrics_api.py tests/unit/test_player_metrics_query_repository.py tests/unit/test_api_readiness.py tests/unit/test_api_foundation.py
  - uv run ruff check .
  - uv run mypy src/nba_data
  - uv run pytest -m "not integration and not live"
  - bash scripts/validate_database.sh
  - uv run python scripts/validate_tasks.py
critical_actions:
  - None. The routes read the database. Real rows need F8-030's revision and F8-031's build on the persistent nba database, both owner-approved data-track steps outside this card.
---

# Goal

Serve the generated player metrics the data track stores: the dictionary that
explains each metric, and one player-season's values with their percentiles,
ranks, cohort sizes, roles, category scores, and awards. This is the first
route that serves `features`, so it also amends the contract.

# Evidence and current state

- `API_CONTRACT.md` says the API computes nothing and names "never a generated
  metric from `features`" among its v1 non-promises.
- ADR 0023 (`F8-030`) decides that generated metrics are a served resource,
  stored with their definition version and read as stored.
- `F8-030` creates `features.metric_definitions`,
  `player_season_metric_values`, `player_season_metric_ranks`,
  `player_season_profiles`, and `player_season_awards`; `F8-031` fills them.
- The player routes key on the Basketball Reference player id and already
  answer `Player not found` and `Player season not found` with fixed strings;
  `ApiDecimal` serializes a `Decimal` as a JSON number.

# Human decisions or resources

- [x] **Contract amendment**: "the API computes nothing" stays word for word.
      The non-promise about `features` is replaced by: generated metrics are
      served exactly as stored, each response naming the definition version
      that produced them. The API never derives, aggregates, or re-ranks them.
- [x] **Routes**:
      - `GET /api/v1/metrics` — the stored dictionary, through the contract's
        collection envelope, ordered by `source`, category order, then
        `display_order`. Item: `key`, `definition_version`, `source`,
        `category`, `label`, `description`, `formula`, `unit`,
        `higher_is_better` (`null` = neutral), `weight`, `decimals`,
        `display_order`.
      - `GET /api/v1/players/{basketball_reference_player_id}/seasons/
        {season_year}/{season_type}/metrics` — one player-season.
- [x] **Body of the player-season route**: `basketball_reference_player_id`,
      `season_year`, `season_type`, `source`, `metrics_definition_version`,
      `roles_definition_version`, `computed_at`; `profile` (`games`, `minutes`,
      `qualified`, `qualification_minutes`, `position_estimate`,
      `position_source`, `position_group`, `offensive_role`, `defensive_role`,
      `category_scores`); `awards` (list of `award`, `vote_rank`,
      `team_number`; empty for `postseason`); `metrics` (list of `key`,
      `value`, `null_reason`, and `ranks` — a list of `cohort`, `percentile`,
      `rank`, `cohort_n`).
- [x] **Order**: metrics in dictionary order; ranks `league` first, then the
      group cohort. An unqualified player has values and empty `ranks`.
- [x] **Status codes**: unknown player → 404 `Player not found`; no such
      player-season → 404 `Player season not found`; a player-season with no
      stored metrics for that season type → 404 `Player metrics not found`.
      A season type outside `regular` and `postseason` → 422, as the stats
      routes do. Strings fixed, never interpolated.
- [x] **Which source**: when a season has rows from `official_tables`, those
      are served; otherwise the `box_scores` rows (`F8-038`). The two never
      coexist for one season, and `source` says which it is.
- [x] **Surrogate ids stay private.** Definitions are addressed by `key`.
- [x] **Readiness** adds the five `features` tables.

# Acceptance criteria

- `API_CONTRACT.md` gets the amendment, both routes, their bodies, the codes,
  and the readiness change first, in a new `## Generated metrics` section.
- `db/repositories/queries/player_metrics.py`: read-only queries that never
  mutate the Session and never issue one statement per metric — at most five
  statements for the player-season route.
- Offline `TestClient` tests: a qualified player (values, two cohorts); an
  unqualified player (values, no ranks); a null value with each reason; a
  neutral metric; a player with awards of each shape; a postseason request
  (no awards); each 404 and the 422; values asserted as JSON numbers equal to
  the stored `Decimal`; the dictionary's order and pagination; an empty
  dictionary → 200 with no items.
- Readiness: a missing `features` table → 503 `Database schema not ready`.
- `tests/integration/test_api_postgres.py` seeds definitions, one
  player-season of values, ranks, a profile, and awards on disposable
  PostgreSQL and reads them through both routes.
- If `web/` exists, its committed OpenAPI snapshot is refreshed.

# Scope

`src/nba_data/api/` (router, schemas, service, query), readiness, tests, and
`API_CONTRACT.md`.

# Out of scope

Leaders (`F6-024`). Computing or filtering metrics in the API. Career or
multi-season roll-ups. The web pages (`F7-006`).

# Impact

- Two new routes, five readiness tables, and an amended non-promise.

# Cross-track impact

- None. It consumes `F8-030` and `F8-031`; closing this card moves their
  entries in `tasks/CROSS_TRACK.md` to Log.

# Implementation notes

- The bodies follow `F8-030`'s merged revision; if a column differs, follow the
  revision and say so in review.
- `category_scores` is served as stored; do not reshape the JSON.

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
