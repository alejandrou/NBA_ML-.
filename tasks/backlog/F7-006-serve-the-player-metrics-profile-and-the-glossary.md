---
id: F7-006
title: Serve the player metrics profile and the glossary
track: app
areas:
  - web
  - testing
  - documentation
priority: 62
depends_on:
  - F7-004
  - F6-023
read:
  - docs/decisions/0019-scope-the-frontend-v1.md
  - docs/decisions/0023-serve-generated-player-metrics-from-features.md
  - docs/architecture/WEB_ARCHITECTURE.md
  - docs/architecture/API_CONTRACT.md
  - docs/architecture/PLAYER_METRICS.md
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

Show what a player is good at, in plain language. A profile page lays one
player-season's generated metrics out by category — value, percentile bar, rank
among how many — with his roles and awards, and a glossary page explains every
metric and its formula. This is the first page beyond v1, so it also records
the scope of v2.

# Evidence and current state

- ADR 0019 and `WEB_ARCHITECTURE.md` scope v1 to five routes and exclude
  generated metrics, rankings, leaderboards, and charts.
- `F6-023` serves `GET /api/v1/metrics` and the player-season metrics route,
  each naming its definition version and source.
- `F7-004` serves `/players/[pid]/seasons/[year]`, the official statistics of
  the same player-season.
- The Spreadsheet Sports study singles out its plain-language dictionary and
  its collapsible categories as what sets the site apart, and records three
  weaknesses to avoid: its cohort switch lives in `localStorage` and cannot be
  shared, its percentiles do not say against whom, and its colour bands carry
  meaning that nothing else conveys.

# Human decisions or resources

- [x] **ADR 0024 scopes v2** (decided 2026-11-16): the frontend may show
      generated metrics, leaders, the forecast's explanation and track record,
      a player's game log, and data freshness — each only as the API serves it.
      Still excluded: comparisons, career totals, charts drawn by a charting
      library, authentication, deployment. The frontend still computes nothing.
- [x] **Routes**: `/players/[pid]/seasons/[year]/metrics?type=T&cohort=C`
      (`type` `regular` default or `postseason`; `cohort` `league` default or
      `group`) and `/metrics` (the glossary).
- [x] **Page**: a header with the season, the source, the roles, and the
      awards; then six category blocks in dictionary order — scoring, shooting,
      creation, defense, interior, impact — and the box block. Each metric row
      shows its label, the value formatted by the dictionary's `decimals` and
      `unit`, a percentile bar, and "12th of 187".
- [x] **A percentile bar is a styled element, not a chart**: its width is the
      percentile, and its band (90, 70, 40, 20) is also written as text, so
      colour is never the only signal. A neutral metric shows the bar without
      a good-or-bad band and the words "style, not quality".
- [x] **Missing is said, not hidden**: a null value shows an em dash and the
      reason in words; an unqualified player shows values without bars and a
      notice with the minutes required; a category score that is null shows
      nothing in its place.
- [x] **The cohort switch is a pair of links** that change the URL. `group`
      shows the player's own group and names it ("among wings"); it is plain
      text, not a link, when he has none.
- [x] **Every label links to its glossary entry** (`/metrics#<key>`), and the
      glossary shows the sentence, the formula, the direction, the definition
      version, and the weight in its category.
- [x] **Box-derived seasons** say so in the header and show only the metrics
      served.
- [x] **Order and wording come from the API**: the page never sorts, ranks,
      rounds a percentile into a rank, or supplies a formula of its own.

# Acceptance criteria

- `docs/decisions/0024-scope-the-frontend-v2.md` and `WEB_ARCHITECTURE.md`
  (scope, route table, page contents, status table, display rules) are written
  first; each page makes only the calls listed there.
- Types come from the regenerated OpenAPI snapshot; no hand-written response
  type.
- The season page of `F7-004` gains one link to the metrics page.
- Component tests: a qualified player in both cohorts; an unqualified player;
  each null reason; a neutral metric; a lower-is-better metric (a low value
  with a high percentile reads as good); a player with no group; a
  box-derived season; awards of each shape; a null category score; the API's
  `Player metrics not found` → the web 404 through `notFound()`; any other
  non-2xx → `error.tsx`.
- Accessibility tests: every bar has a text equivalent a screen reader
  announces; the page is operable by keyboard alone; anchors move focus to the
  glossary entry.
- The pages render and navigate with JavaScript disabled.

# Scope

`web/` (two routes, their components and tests), ADR 0024, and
`WEB_ARCHITECTURE.md`.

# Out of scope

Leaders (`F7-007`). Career evolution across seasons. Player comparison. Any
client-side computation or charting dependency.

# Impact

- Two new routes and a widened frontend scope.

# Cross-track impact

- None.

# Implementation notes

- Unit formatting (a rate as a percentage, a per-75 value with one decimal) is
  driven by the dictionary fields; a metric key never appears in a `switch`.
- Server components only; nothing here needs client state.

# Durable knowledge updates

- `docs/decisions/0024-scope-the-frontend-v2.md` (new).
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
