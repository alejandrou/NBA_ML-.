---
id: F7-008
title: Show the forecast explanation and the track record
track: app
areas:
  - web
  - testing
priority: 56
depends_on:
  - F7-005
  - F6-026
read:
  - docs/decisions/0024-scope-the-frontend-v2.md
  - docs/architecture/WEB_ARCHITECTURE.md
  - docs/architecture/API_CONTRACT.md
  - docs/ml/PREDICTOR_PLAN.md
  - docs/ml/TEAM_PREDICTOR_EVALUATION.md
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

Make the forecast accountable. The game page shows why the model leans the way
it does, and a new page shows how its forecasts, issued before tip-off, have
fared against the results and against a home-advantage baseline.

# Evidence and current state

- `F7-005` serves `/games/[gameId]` with the forecast block.
- `F6-026` adds `contributions` to the prediction body and serves
  `GET /api/v1/predictions/track-record`.
- Spreadsheet Sports publishes a method page per model with a section on what
  the model cannot see; the study recommends that mould, and recommends against
  its habit of showing old odds beside current data without a date.

# Human decisions or resources

- [x] **"Why" block** on the game page, under the forecast: the five terms with
      the largest absolute value, each as a label, which side it favours, and
      its value in log-odds to two decimals; then "and N smaller factors". An
      imputed variable is marked "estimated from typical values".
- [x] **Labels live in the web**: a map from the model's feature names to plain
      labels. A feature the map does not know is shown under its stored name —
      a new model version must never break the page.
- [x] **One honest sentence** under the block: the numbers explain the model's
      arithmetic, not the game, and injuries are not in the model.
- [x] **No block when there is nothing to show**: `contributions` null, or the
      forecast unavailable.
- [x] **Route** `/predictions/track-record`: per scope — all, then each season
      — games, forecasts scored, accuracy, log loss beside the baseline's, and
      Brier score beside the baseline's; then the calibration table (forecast
      range, games, mean forecast, observed home-win rate).
- [x] **Calibration is a table, not a chart.**
- [x] **Wording**: "forecasts issued before tip-off"; late and unavailable
      forecasts are shown as counts with what they mean. No betting language
      anywhere.
- [x] **Nothing is computed**: no difference from the baseline, no "better"
      badge derived in the browser; the two numbers sit side by side.
- [x] **Empty state**: `n_scored` of 0, or the API's 404, shows "No scored
      forecasts yet" and how a forecast gets scored.

# Acceptance criteria

- `WEB_ARCHITECTURE.md`'s route table, page contents, and status table gain the
  block and the page with their API calls first.
- Types come from the regenerated OpenAPI snapshot.
- Component tests: more than five terms (five shown, the rest counted);
  fewer than five; a term favouring each side; an imputed term; an unknown
  feature name (shown raw); null contributions (no block); an unavailable
  forecast (no block); the track record with several seasons; a scope with no
  scored forecast; the 404 → the empty state, not the web 404; any other
  non-2xx → `error.tsx`.
- The game page links to the track record; the track record links to the
  method summary in the page's footer text.
- Accessibility tests: both tables have captions and headers; the direction of
  a term is text, never colour or sign alone.

# Scope

`web/` (the game page's new block, one new route, components, tests) and
`WEB_ARCHITECTURE.md`.

# Out of scope

A method page per model. Charts. Forecast history for a game. Any season-long
projection (`F8-039`).

# Impact

- One new block on an existing page, one new route.

# Cross-track impact

- None.

# Implementation notes

- Sort nothing: the API already orders the terms; the page takes the first
  five.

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
