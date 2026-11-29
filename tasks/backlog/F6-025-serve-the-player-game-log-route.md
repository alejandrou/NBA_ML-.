---
id: F6-025
title: Serve the player game log route
track: app
areas:
  - api
  - database-read
  - testing
priority: 66
depends_on:
  - F6-012
  - F6-020
read:
  - docs/architecture/API_CONTRACT.md
  - docs/architecture/API_ARCHITECTURE.md
  - docs/architecture/SYSTEM_DESIGN.md
  - docs/domain/BUSINESS_RULES.md
  - src/nba_data/db/models/stats.py
  - src/nba_data/db/models/core.py
  - src/nba_data/api/routers/players.py
  - src/nba_data/api/schemas/common.py
validation:
  - uv run pytest tests/unit/test_player_game_log_api.py tests/unit/test_player_game_log_query_repository.py tests/unit/test_api_foundation.py
  - uv run ruff check .
  - uv run mypy src/nba_data
  - uv run pytest -m "not integration and not live"
  - bash scripts/validate_database.sh
  - uv run python scripts/validate_tasks.py
critical_actions:
  - None. The route reads the database.
---

# Goal

Serve one player's games in a season, newest first: the stored line of each
game with its date, opponent, and score. It is the descriptive half of what
Spreadsheet Sports sells as "Lines" — the record, without thresholds, hit
rates, or betting language.

# Evidence and current state

- `stats.player_game_totals` holds one line per player per game from 2014-15,
  absences included, keyed `(game_id, player_id)`.
- `F6-020` serves `GET /api/v1/games/{game_id}/players` — the same line, by
  game — and adds the game tables to readiness. Nothing serves the lines by
  player.
- `PREDICTOR_PLAN.md` fixes the product as win probabilities, not betting; the
  study records that the site's hit-rate score counts the same game in up to
  three overlapping windows and is not a probability.

# Human decisions or resources

- [x] **Game log yes, "Lines" no** (decided 2026-11-16). No threshold ladder,
      no hit rate, no streak, no score. If a player-statistic forecast is ever
      wanted, it is a new model with its own temporal evaluation, not a route.
- [x] **No averages or splits here.** They are computed aggregates; the API
      computes nothing. A later card may precompute them in `features`.
- [x] **Route**: `GET /api/v1/players/{basketball_reference_player_id}/games`,
      with `season_year` (required, so a response is bounded), `game_type`
      (optional: `regular_season`, `play_in`, `playoffs`, `cup_final`), `page`,
      `page_size`.
- [x] **Item**: `game_id`, `game_date`, `game_type`, `team` and `opponent`
      (code and abbreviation, as in `F6-020`), `is_home`, `team_pts`,
      `opponent_pts`, and the line under the same field names as `F6-020`'s
      player lines (participation, starter, seconds, the 15 counters,
      plus-minus). An inactive line is served with null statistics, never
      zeros.
- [x] **Order**: `game_date` descending, then `game_id`.
- [x] **Status codes**: unknown player → 404 `Player not found`; unknown season
      → 404 `Season not found`; missing `season_year` or an invalid `game_type`
      → 422; a known player with no line that season → 200 with no items.

# Acceptance criteria

- `API_CONTRACT.md` gets the route, parameters, body, and codes first, in its
  `## Games` section, with the two non-promises above named.
- `db/repositories/queries/player_game_log.py`: one count and one page query,
  read-only, joining the player's lines to `core.games` and both
  `stats.team_game_totals` rows; never mutates the Session.
- The line schema is `F6-020`'s, reused — not a second schema with the same
  fields.
- Offline tests: a played game, a start, an inactive line (nulls), a traded
  player (the team changes mid-season), a home and an away game, a
  neutral-site game, the `game_type` filter, pagination and order, each 404
  and 422, and the empty result.
- `tests/integration/test_api_postgres.py` seeds three games for one player on
  disposable PostgreSQL and reads them through the route.
- If `web/` exists, its committed OpenAPI snapshot is refreshed.

# Scope

`src/nba_data/api/` (route, service, query), tests, and `API_CONTRACT.md`.

# Out of scope

Averages, splits, hit rates, and any derived number. Play-by-play. Seasons
before 2014-15, which have no lines. The web page (`F7-009`).

# Impact

- One new route.

# Cross-track impact

- None.

# Implementation notes

- A player's team for a game comes from the team total the line references,
  not from `core.player_team_seasons`: current-season and inactive-only players
  have no player-season row.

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
