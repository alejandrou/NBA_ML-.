---
id: F6-026
title: Serve forecast contributions and the track record
track: app
areas:
  - api
  - database-read
  - testing
priority: 64
depends_on:
  - F6-021
  - F8-032
  - F8-033
read:
  - docs/architecture/API_CONTRACT.md
  - docs/architecture/API_ARCHITECTURE.md
  - docs/ml/PREDICTOR_PLAN.md
  - docs/architecture/SYSTEM_DESIGN.md
  - src/nba_data/db/models/ml.py
  - src/nba_data/api/schemas/common.py
  - src/nba_data/api/services/readiness.py
  - tests/unit/test_ml_dependency_boundary.py
validation:
  - uv run pytest tests/unit/test_game_prediction_api.py tests/unit/test_prediction_track_record_api.py tests/unit/test_prediction_track_record_query_repository.py tests/unit/test_api_readiness.py tests/unit/test_ml_dependency_boundary.py
  - uv run ruff check .
  - uv run mypy src/nba_data
  - uv run pytest -m "not integration and not live"
  - bash scripts/validate_database.sh
  - uv run python scripts/validate_tasks.py
critical_actions:
  - None. The routes read the database. Real rows need F8-033's revision, a scoring run, and a prediction run on the persistent nba database, all owner-approved data-track steps outside this card.
---

# Goal

Let a reader see why the model favours a team and how well the model has done.
The prediction route gains the stored contribution of each variable, and a new
route serves the stored track record of forecasts issued before tip-off.

# Evidence and current state

- `F6-021` serves `GET /api/v1/games/{game_id}/prediction` from
  `ml.predictions`.
- `F8-032` stores, for logistic models, `inputs.contributions`: a unit, a
  baseline, one term per feature, and the features whose value was imputed.
  Other model families store no such key.
- `F8-033` stores `ml.prediction_scores`: per model, per season and overall —
  counts, log loss, Brier score, accuracy, the home-rate baseline on the same
  games, and a ten-bin calibration table.
- The API loads no model and has no ML dependency.

# Human decisions or resources

- [x] **Prediction body gains `contributions`** — additive. `null` when the
      stored row has none (another model family, an unavailable forecast, or a
      row written before `F8-032`). Otherwise `unit`, `baseline`, `terms` (a
      list of `feature` and `value`, ordered by absolute value descending, then
      by feature name), and `imputed` (a list of feature names).
- [x] **Every stored term is served**, with the stored feature names. Choosing
      how many to show and how to word them is the web's concern (`F7-008`).
- [x] **No recomputation**: the route never checks or re-derives the sum; it
      reads JSON and orders it.
- [x] **Track record route**: `GET /api/v1/predictions/track-record`, optional
      `model_version` (a model name; default the active model). Body:
      `model_version`, `computed_at`, and `scopes` — the `all` row first, then
      seasons newest first — each with `scope`, `season_year`, `games_final`,
      `forecasts_available`, `forecasts_unavailable`, `forecasts_late`,
      `n_scored`, `log_loss`, `brier`, `accuracy`, `baseline_log_loss`,
      `baseline_brier`, `through_game_date`, and `calibration` as stored.
      Metrics are `null` when `n_scored` is 0.
- [x] **Status codes**: unknown `model_version` → 404 `Model not found`; no
      active model, or a model with no stored score → 404 `Prediction track
      record not found`.
- [x] **Readiness** adds `ml.prediction_scores`.

# Acceptance criteria

- `API_CONTRACT.md` gets the new field, the new route, its body, the codes, and
  the readiness change first, in its `## Games` section, with one sentence on
  what a contribution means: it explains the model's arithmetic, not the game.
- Offline tests for the prediction route: a row with contributions (order by
  absolute value, ties by name); a row without the key → `null`; an
  unavailable row → `null`; a malformed stored object (a missing `terms`) →
  `null`, not a 500; numbers asserted equal to the stored values.
- Offline tests for the track record: the active model by default; a named
  model; scope order; a scope with `n_scored = 0` (null metrics); each 404;
  the calibration table passed through unchanged.
- Readiness: missing `ml.prediction_scores` → 503 `Database schema not ready`.
- `tests/integration/test_api_postgres.py` seeds one prediction with
  contributions and two score rows on disposable PostgreSQL and reads both
  routes.
- `tests/unit/test_ml_dependency_boundary.py` still passes: the API imports
  nothing from `nba_data.ml`.
- If `web/` exists, its committed OpenAPI snapshot is refreshed.

# Scope

`src/nba_data/api/` (the prediction schema and service, one new route, schema,
and query), readiness, tests, and `API_CONTRACT.md`.

# Out of scope

Computing contributions or scores. Prediction history per game. Human labels
for features. The web (`F7-008`).

# Impact

- One additive field, one new route, one readiness table.

# Cross-track impact

- None. It consumes `F8-032` and `F8-033`; closing this card moves their
  entries in `tasks/CROSS_TRACK.md` to Log.

# Implementation notes

- Validate the stored JSON with a Pydantic model and fall back to `null` on a
  shape it does not recognise; a forecast must stay servable when its
  explanation is not.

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
