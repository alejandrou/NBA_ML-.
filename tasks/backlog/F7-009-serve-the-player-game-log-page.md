---
id: F7-009
title: Serve the player game log page
track: app
areas:
  - web
  - testing
priority: 54
depends_on:
  - F7-003
  - F7-005
  - F6-025
read:
  - docs/decisions/0024-scope-the-frontend-v2.md
  - docs/architecture/WEB_ARCHITECTURE.md
  - docs/architecture/API_CONTRACT.md
validation:
  - npm --prefix web ci
  - npm --prefix web run lint
  - npm --prefix web run typecheck
  - npm --prefix web test
  - npm --prefix web run build
  - uv run python scripts/export_openapi.py --check web/src/lib/api/openapi.json
  - uv run pytest tests/unit/test_web_openapi_snapshot.py
  - uv run pytest -m "not integration and not live"
  - uv run python scripts/validate_tasks.py
critical_actions: []
---

# Goal

Serve `/players/[pid]/games`: one player's games in a season, newest first,
each row linking to its box score.

# Evidence and current state

- `F6-025` serves the player's lines for a season with the game's date, type,
  opponent, and both scores.
- `F7-003` serves the player profile and `F7-005` the game page a row links
  to; `F7-005` already renders a player line, inactive lines included.
- ADR 0024 (`F7-006`) admits the game log into the frontend's scope.

# Human decisions or resources

- [x] **Route**: `/players/[pid]/games?season=YYYY&type=T&page=N`; `season`
      required; `type` optional (`regular_season`, `play_in`, `playoffs`,
      `cup_final`). The player profile links here once per season that has
      games.
- [x] **Row**: date (a link to the game), "vs" or "@" and the opponent (a team
      link with that season's abbreviation), the score as "W 112–104" or
      "L 98–101", started or not, minutes, and the counters in the same order
      as the game page's player table.
- [x] **The result letter is formatting, not a statistic**: it is read off the
      two scores the API serves, and `WEB_ARCHITECTURE.md` records it among the
      allowed formatting.
- [x] **Inactive and did-not-play rows** show the participation in words and an
      em dash for every statistic.
- [x] **No totals row, no averages, no splits.** The official season line is
      one link away, on the page of `F7-004`.
- [x] **Type filter** is a list of links; paging links keep the season and the
      type.

# Acceptance criteria

- `WEB_ARCHITECTURE.md`'s route table and page contents gain the page with its
  API call first.
- Types come from the regenerated OpenAPI snapshot.
- The player-line cells are the components of `F7-005`, reused.
- Component tests: a win and a loss, home and away; a neutral-site game; a
  start; an inactive line; a traded player (the team column changes); each
  type filter; paging; a season with no line (an explanation, not an empty
  table); an unknown player or season → the web 404.
- Accessibility tests: the table has a caption and headers; the page is
  operable by keyboard alone.

# Scope

`web/` (one route, its components and tests), one link on the player profile,
and `WEB_ARCHITECTURE.md`.

# Out of scope

Averages, splits, streaks, hit rates, thresholds. Charts. Seasons before
2014-15, which have no lines.

# Impact

- One new route and one link.

# Cross-track impact

- None.

# Implementation notes

- Minutes come from stored seconds; reuse the formatter `F7-005` wrote.

# Durable knowledge updates

- `docs/architecture/WEB_ARCHITECTURE.md`.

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
