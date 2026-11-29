---
id: F8-032
title: Store the feature contributions of each forecast
track: data
areas:
  - ml
  - database-read
  - testing
  - documentation
priority: 84
depends_on:
  - F8-010
read:
  - docs/ml/PREDICTOR_PLAN.md
  - docs/architecture/SYSTEM_DESIGN.md
  - src/nba_data/ml/models.py
  - src/nba_data/ml/predict.py
  - src/nba_data/ml/team_features.py
  - src/nba_data/db/models/ml.py
  - tests/unit/test_ml_models.py
  - tests/unit/test_ml_predict.py
validation:
  - uv run pytest tests/unit/test_ml_models.py tests/unit/test_ml_predict.py tests/unit/test_ml_dependency_boundary.py
  - uv run pytest tests/integration/test_ml_predict_postgres.py
  - uv run ruff check .
  - uv run mypy src/nba_data
  - uv run pytest
  - bash scripts/validate_database.sh
  - uv run python scripts/validate_tasks.py
critical_actions:
  - None. No revision and no acquisition. New forecasts carry contributions only after the owner next runs ml predict on the persistent nba database, which this card does not do.
---

# Goal

Make every new forecast explain itself. When `ml predict` writes a row for a
calibrated logistic model, it also stores how much each variable moved the
forecast, in log-odds, so the API and the web can show "Elo +0.42 · rest +0.11
· recent shooting −0.08" without loading a model.

# Evidence and current state

- `ml.predictions.inputs` is JSONB and already holds each row's feature values
  and history diagnostics (`ml/predict.py`, `build_prediction_rows`).
- The served family is a pipeline of median imputer, `StandardScaler`, and
  `LogisticRegression`, wrapped by `CalibratedModel`, which applies
  `sigmoid(slope × logit(p) + intercept)` (`ml/models.py`).
- That calibration is linear in log-odds, so the decomposition is exact:
  `logit(p_home) = slope × b0 + intercept + Σ slope × coef_i × z_i`, with `z_i`
  the imputed, standardized value of feature `i`.
- `ml.predictions` rows are written once and never updated; the API reads them
  and has no ML dependency (`tests/unit/test_ml_dependency_boundary.py`).
- Spreadsheet Sports explains its forecasts only by comparing model versions;
  an exact per-forecast decomposition is something it does not have.

# Human decisions or resources

- [x] **Where**: `inputs["contributions"]`, no new column and no revision:
      `{"unit": "log_odds_home", "baseline": <float>, "terms": {<feature>:
      <float>, ...}, "imputed": [<feature>, ...]}`. Positive favours the home
      team.
- [x] **Exact, not approximate**: `terms[i] = slope × coef_i × z_i`,
      `baseline = slope × b0 + intercept`. A test asserts
      `baseline + Σ terms = logit(p_home)` within `1e-9`, before the stored
      probability is rounded to six decimals.
- [x] **Only where it is true**: calibrated or plain logistic models. Home
      rate, Elo, and boosting rows have no `contributions` key at all — absent,
      never an empty object or an approximation.
- [x] **Imputed values are named**: a feature whose value was blank and filled
      with the training median appears in `imputed`; its term is still exact.
- [x] **Unavailable rows carry none.**
- [x] **Existing rows are not rewritten** and no model is re-registered: the
      terms come from the attributes of the already fitted pipeline, so the
      artifact and its hash are unchanged.
- [x] **Every term is stored**, not a top five; choosing what to show is the
      reader's concern (`F6-026`, `F7-008`).

# Acceptance criteria

- `ml/models.py`: `SklearnModel` and `CalibratedModel` gain
  `explain(rows) -> list[Contributions | None]`; a model that cannot decompose
  returns `None` per row. The `WinProbabilityModel` protocol documents it.
- `ml/predict.py` writes `contributions` into `inputs` for available rows of a
  model that explains, and leaves every other key of `inputs` as it is today.
- Unit tests: the identity above on a fitted model with and without
  calibration; a row with a blank feature (imputed, listed, identity holds);
  Elo, home rate, and boosting give no key; an unavailable row gives no key;
  the feature names equal `FEATURE_NAMES` in order.
- `tests/integration/test_ml_predict_postgres.py`: a predicted row round-trips
  the JSON through PostgreSQL with the identity intact; a rerun writes nothing.
- `PREDICTOR_PLAN.md` Stage 5 and `SYSTEM_DESIGN.md`'s `ml` section describe
  the key and its meaning, including that it explains the model, not the game.

# Scope

`src/nba_data/ml/models.py`, `src/nba_data/ml/predict.py`, their tests, and the
two documents.

# Out of scope

Backfilling contributions into stored rows. Any schema change. SHAP or any
approximation for non-linear models. The API and the web.

# Impact

- New forecasts gain one JSON key; nothing else in a row changes.

# Cross-track impact

- Additive: `ml.predictions.inputs.contributions`, consumed by `F6-026`, which
  already exists in backlog. Record the Open entry in `tasks/CROSS_TRACK.md`
  pointing at `F6-026` when this card moves to review.

# Implementation notes

- Read the imputer's `statistics_`, the scaler's `mean_` and `scale_`, and the
  regression's `coef_` and `intercept_`; index the home class as
  `predict_proba` does.
- `_has_complete_history` reads keys of `inputs`; keep `contributions` nested
  so no existing key moves.

# Durable knowledge updates

- `docs/ml/PREDICTOR_PLAN.md`.
- `docs/architecture/SYSTEM_DESIGN.md`.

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
