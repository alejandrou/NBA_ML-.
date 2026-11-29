---
id: F7-007
title: Serve the metric leaders page
track: app
areas:
  - web
  - testing
priority: 58
depends_on:
  - F7-003
  - F7-006
  - F6-024
read:
  - docs/decisions/0024-scope-the-frontend-v2.md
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

Serve `/leaders`: pick a season, a metric, and a cohort, and read who leads —
with every choice in the URL, so a view can be bookmarked and shared, and with
the paging done by the API rather than in the browser.

# Evidence and current state

- `F6-024` serves one season's ranked players for one metric and cohort,
  paginated, with `rank_scope` stating what the ranks are relative to.
- `F6-023` serves the dictionary the metric picker needs; `F7-006` built the
  percentile bar and the glossary this page reuses.
- The Spreadsheet Sports explorer downloads its whole dataset and filters in
  the browser; its percentiles stay league-wide when a team filter is on, and
  the page does not say so. The study lists both as things to do differently.

# Human decisions or resources

- [x] **Route**: `/leaders?season=YYYY&type=T&metric=KEY&cohort=C&team=ABC&
      order=O&page=N`. `season` and `metric` are required; the navigation link
      points at the latest season the seasons route lists and at `bpm`.
- [x] **Controls are links and one GET form**: the season and cohort are link
      lists; the metric picker is a `<select>` grouped by category inside a
      form that submits with a button. Nothing needs JavaScript.
- [x] **Table**: rank, player (a link to his metrics page for that season),
      team or teams, position group, value, percentile bar. The heading states
      the metric's label, its direction, and the cohort size.
- [x] **The rank scope is stated on screen** whenever `team` is set: "Ranks
      are among all 187 qualified players, not within this team."
- [x] **Paging** uses the API's envelope; previous and next are plain links
      that keep every other parameter.
- [x] **Empty and invalid states**: a known metric with no ranked player shows
      an explanation (too few qualified players, or metrics not built for that
      season) and a link to the previous season; the API's 404 renders the web
      404; its 422 renders the web 404 as well, since the page built the link.
- [x] **No client-side sort, filter, or search box.** A different order is a
      different request.

# Acceptance criteria

- `WEB_ARCHITECTURE.md`'s route table and page contents gain `/leaders` with
  its API calls first; the page makes only those calls.
- Types come from the regenerated OpenAPI snapshot.
- Component tests: the first page; a middle page (both paging links keep the
  filters); the last page; each cohort; a lower-is-better metric (the heading
  says "lower is better" and rank 1 is the lowest value); a team filter (the
  scope notice appears); a traded player (both teams listed); a tie (both rows
  show the same rank); the empty state; an unknown metric and an unknown
  season → the web 404.
- Accessibility tests: the table has a caption and column headers; the form is
  labelled; the page is operable by keyboard alone.
- The page renders and navigates with JavaScript disabled.

# Scope

`web/` (one route, its components and tests), the site navigation, and
`WEB_ARCHITECTURE.md`.

# Out of scope

Leaders of official statistics. Comparing players. Multi-season views.
Remembering a user's last filters.

# Impact

- One new route and one navigation entry.

# Cross-track impact

- None.

# Implementation notes

- Reuse the percentile bar and the dictionary-driven formatter of `F7-006`; do
  not fork them.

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
