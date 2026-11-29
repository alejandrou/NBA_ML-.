---
id: F6-024
title: Serve the season metric leaders route
track: app
areas:
  - api
  - database-read
  - testing
priority: 68
depends_on:
  - F6-023
read:
  - docs/architecture/API_CONTRACT.md
  - docs/architecture/API_ARCHITECTURE.md
  - docs/architecture/PLAYER_METRICS.md
  - src/nba_data/db/models/features.py
  - src/nba_data/db/models/core.py
  - src/nba_data/domain/team_codes.py
  - src/nba_data/api/routers/seasons.py
  - src/nba_data/api/schemas/common.py
validation:
  - uv run pytest tests/unit/test_metric_leaders_api.py tests/unit/test_metric_leaders_query_repository.py tests/unit/test_api_foundation.py
  - uv run ruff check .
  - uv run mypy src/nba_data
  - uv run pytest -m "not integration and not live"
  - bash scripts/validate_database.sh
  - uv run python scripts/validate_tasks.py
critical_actions:
  - None. The route reads the database.
---

# Goal

Serve "who leads the league in X this season": one season's ranked players for
one generated metric and one cohort, paginated in the database. It replaces
what Spreadsheet Sports does by shipping its whole dataset to the browser,
which cannot scale to 27 seasons.

# Evidence and current state

- `API_CONTRACT.md` names "no cross-player, season-wide stat collection or
  leaderboard" among its v1 non-promises.
- `features.player_season_metric_ranks` stores each qualified player's rank,
  percentile, and `cohort_n` per cohort (`F8-030`); the ranking is computed by
  the data track, not by this route.
- `F6-023` serves the dictionary and adds the `features` tables to readiness.
- The study found that the site's percentiles do not change when a filter is
  applied and that nothing on screen says so.

# Human decisions or resources

- [x] **Contract amendment**: leaders of stored generated metrics are served.
      Leaderboards of official statistic columns stay a non-promise.
- [x] **Route**: `GET /api/v1/seasons/{season_year}/{season_type}/leaders/
      {metric_key}`, with `cohort` (`league` default, `guards`, `wings`,
      `bigs`), `team` (optional), `order` (`asc` default, by rank; `desc`),
      `page`, `page_size`.
- [x] **Rows**: only ranked players — qualified, with a value, in a cohort of
      at least 20. Item: `basketball_reference_player_id`, the player's display
      name as the players routes serve it, `position_group`, `teams` (the
      real team abbreviations of his stints that season, never `TOT` or a
      multi-team marker), `value`, `percentile`, `rank`, `cohort_n`.
- [x] **Order**: `rank`, then `basketball_reference_player_id`; ties share a
      rank and stay in a stable order.
- [x] **`team` filters rows, not ranks.** A player matches when he has a stint
      with that team that season. Rank, percentile, and `cohort_n` stay the
      cohort's, and the response says so with a top-level `rank_scope` equal to
      the cohort, so a client can state it on screen.
- [x] **No minimum-minutes parameter and no sort by another column.** The
      qualification is the stored rule; sorting by another metric is that
      metric's own leaders.
- [x] **Top-level fields** beside the envelope: `season_year`, `season_type`,
      `metric_key`, `definition_version`, `source`, `cohort`, `rank_scope`.
- [x] **Status codes**: unknown season → 404 `Season not found`; unknown metric
      key → 404 `Metric not found`; unknown team for that season → 404 `Team
      not found`; invalid `cohort`, `order`, or season type → 422. A known
      metric with no ranked row → 200 with no items.
- [x] **No new index yet.** If the route measures above 100 ms on real data,
      that is a `data` handoff, as `F6-019` decided for search.

# Acceptance criteria

- `API_CONTRACT.md` gets the amendment, the route, parameters, body, and codes
  first, in `## Generated metrics`.
- `db/repositories/queries/metric_leaders.py`: one count and one page query,
  read-only, paginated in SQL, plus one query for the page's team
  abbreviations — no statement per row.
- Offline tests: default cohort and each named cohort; `order=desc`; ties at a
  page boundary keep a stable order across pages; the `team` filter keeps
  league ranks and returns `rank_scope`; a traded player lists both teams and
  matches either filter; an unqualified player never appears; a
  lower-is-better metric (rank 1 is the lowest value); each 404 and 422; an
  empty result.
- `tests/integration/test_api_postgres.py` seeds a season of at least 40 ranked
  players and reads two pages on disposable PostgreSQL; review records the
  query plan and timing for one metric on a database restored from `nba`.
- If `web/` exists, its committed OpenAPI snapshot is refreshed.

# Scope

`src/nba_data/api/` (route, schema, service, query), tests, and
`API_CONTRACT.md`.

# Out of scope

Leaders of official statistics. Comparisons between players. Multi-season
leaders. The web page (`F7-007`).

# Impact

- One new route and an amended non-promise.

# Cross-track impact

- None, unless the timing rule above fires; then a handoff card asks the data
  track for an index.

# Implementation notes

- Team abbreviations come from `core.team_seasons` through
  `core.player_team_seasons`; reject synthetic codes with
  `domain/team_codes.py` rather than a string comparison.
- For a `box_scores` season there are no stints; take the teams from the
  season's game lines instead, and cover it with a test.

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
