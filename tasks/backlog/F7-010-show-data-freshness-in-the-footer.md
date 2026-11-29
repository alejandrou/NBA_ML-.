---
id: F7-010
title: Show data freshness in the footer
track: app
areas:
  - web
  - testing
priority: 40
depends_on:
  - F7-002
  - F7-006
  - F6-027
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

Say on every page how current the data is: the date of the last game loaded,
the model in service, and the version of the metrics. A reader should never
have to guess whether last night's games are in.

# Evidence and current state

- The footer `F7-002` builds shows only whether the API is ready.
- `F6-027` serves `GET /api/v1/data/freshness`: the two game dates, the active
  model and its last forecast date, and the metrics version and time, each
  `null` when nothing is stored.

# Human decisions or resources

- [x] **Footer line**: "Games through {date} · Next game {date} · Model
      {version} · Metrics {version}". A `null` field drops its segment; when
      every field is `null`, the line reads "No data loaded yet".
- [x] **The footer never breaks a page.** A failed or slow freshness call
      shows "Data status unavailable" and the page renders normally; the call
      follows the fetch and timeout rules `WEB_ARCHITECTURE.md` sets for the
      readiness check.
- [x] **No staleness verdict**: the footer states dates. It does not compare
      them with today or colour them.
- [x] **Dates are formatted as dates**, in the site's one date format, with no
      time zone conversion of a date-only value.

# Acceptance criteria

- `WEB_ARCHITECTURE.md` records the footer's call and its failure rule first.
- Types come from the regenerated OpenAPI snapshot.
- Component tests: every field present; each field `null` in turn; every field
  `null`; the call failing (the fallback text, no error boundary); the call
  timing out.
- A page test proves a failing freshness call leaves the page's own content
  rendered.

# Scope

`web/` (the footer component and its tests) and `WEB_ARCHITECTURE.md`.

# Out of scope

A status page. Per-season or per-table freshness. Any lineage detail.

# Impact

- One more API call per page render, isolated from the page's own.

# Cross-track impact

- None.

# Implementation notes

- Fetch it beside the readiness check, not in each page.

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
