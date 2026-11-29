---
id: F8-033
title: Score issued forecasts against results
track: data
areas:
  - ml
  - database-schema
  - database-read
  - testing
  - documentation
priority: 83
depends_on:
  - F8-010
read:
  - docs/ml/PREDICTOR_PLAN.md
  - docs/ml/TEAM_PREDICTOR_EVALUATION.md
  - docs/architecture/SYSTEM_DESIGN.md
  - docs/validation/MIGRATION_HEAD_HANDOVER.md
  - src/nba_data/db/models/ml.py
  - src/nba_data/ml/evaluation.py
  - src/nba_data/ml/predict.py
  - src/nba_data/ml/register.py
  - alembic/versions/0012_ml_predictions.py
validation:
  - uv run pytest tests/unit/test_ml_track_record.py tests/unit/test_ml_db_models.py tests/unit/test_migration_snapshots.py tests/unit/test_cli_ml.py
  - uv run pytest tests/integration/test_ml_track_record_postgres.py tests/integration/test_ml_schema_postgres.py
  - uv run ruff check .
  - uv run mypy src/nba_data
  - uv run pytest
  - bash scripts/validate_database.sh
  - uv run python scripts/validate_tasks.py
critical_actions:
  - Applying the ml.prediction_scores revision to the persistent nba database — from merged origin/main, after a verified backup, with the owner's direct instruction.
  - Running ml score-predictions against the persistent nba database — the owner's direct instruction.
---

# Goal

Keep a public scoreboard of the predictor. `ml.predictions` stores every
forecast as it was issued and `stats.team_game_totals` stores what happened;
this card scores one against the other and stores the summary — log loss,
Brier score, accuracy, and calibration against a home-advantage baseline — so
it can be served. Forecasts issued before tip-off are a truer test than any
backtest.

# Evidence and current state

- `ml.predictions` holds one row per `(game, model, cutoff)`, written once,
  with `created_at`, `status`, and both probabilities (`db/models/ml.py`).
- The offline evaluation (`TEAM_PREDICTOR_EVALUATION.md`) reports a test log
  loss of 0.6012 against 0.6874 for the home-rate baseline; nothing measures
  the forecasts actually issued.
- The API computes nothing, so a track record must be stored to be served.
- Spreadsheet Sports publishes backtests counted as "champion in the top
  three"; it stores no issued forecast to score.

# Human decisions or resources

- [x] **What is scored**: per model version, each regular-season game now
      `final`, using that model's row with the latest `cutoff_date`.
- [x] **Only genuine pre-game forecasts.** A row counts when its `created_at`,
      in US Eastern time, is on a date before `game_date`, or on `game_date`
      and before a known `start_time_et`. Anything else is `issued_late`:
      counted, never scored.
- [x] **Unavailable rows** count toward coverage and are never scored as 50–50.
- [x] **Metrics**: `n_scored`, log loss, Brier score, accuracy (the favourite
      won; a row with no favourite is left out of accuracy and counted), and a
      ten-bin calibration table (`[0, 0.1)` … `[0.9, 1]`: count, mean forecast,
      observed home-win rate).
- [x] **Baseline**: for each scored game, the home-win rate of the previous
      regular season, a number known before the season starts; 0.5 at a neutral
      site. Its log loss and Brier score are stored beside the model's, on the
      same games.
- [x] **Scopes**: one row per model and season, and one `all` row per model.
- [x] **No vacuous numbers**: with `n_scored = 0` every metric is null.
- [x] **Storage**: `ml.prediction_scores` — `model_version_id`, `scope`
      (`season`, `all`), `season_year` (null exactly when `scope` is `all`),
      `games_final`, `forecasts_available`, `forecasts_unavailable`,
      `forecasts_late`, `n_scored`, `log_loss`, `brier`, `accuracy`,
      `baseline_log_loss`, `baseline_brier`, `calibration` JSONB,
      `through_game_date`, `computed_at`. One row per `(model, scope, season)`.
      Unlike `ml.predictions`, this summary is replaced on each run.
- [x] **Command**: `nba-data ml score-predictions [--model <name>] [--output
      <dir>]`, guarded by the same load-target guard as `ml predict`; it also
      writes the JSON report.

# Acceptance criteria

- `src/nba_data/ml/track_record.py`: a read-only query for the candidate rows
  and results, pure scoring functions, and the upsert.
- One revision (the next free number) adding `ml.prediction_scores` with its
  checks frozen as literal text; `tests/unit/test_ml_db_models.py` and
  `test_migration_snapshots.py` cover it.
- Unit tests: metrics on a hand-computed set; the three timing cases (day
  before, same day before the start, same day with no start time → late);
  latest cutoff wins; an unavailable row; a postponed game (not scored); a
  play-in or playoff game (not scored); a neutral-site baseline of 0.5; a
  forecast at exactly 0.5; `n_scored = 0`; bins at the edges 0, 0.1, and 1.
- `tests/integration/test_ml_track_record_postgres.py` on disposable
  PostgreSQL: seed games, results, and forecasts, run the command, assert the
  stored rows, rerun with one more final game and assert the rows are replaced,
  not duplicated.
- `SYSTEM_DESIGN.md`'s `ml` section, `PREDICTOR_PLAN.md` Stage 5, and
  `MIGRATION_HEAD_HANDOVER.md` describe the table and the command.

# Scope

`src/nba_data/ml/track_record.py`, `db/models/ml.py`, one revision, the CLI
command, tests, and three documents.

# Out of scope

Scoring player or season forecasts. Changing how forecasts are issued.
Significance tests on the live record. The API route (`F6-026`).

# Impact

- A new table, a new Alembic head, and a fourth `ml` writer.

# Cross-track impact

- Additive: `ml.prediction_scores`, consumed by `F6-026`, which already exists
  in backlog. Record the Open entry in `tasks/CROSS_TRACK.md` when this card
  moves to review.

# Implementation notes

- Reuse the log-loss and Brier functions of `ml/evaluation.py`; do not write a
  second implementation.
- Convert `created_at` to `America/New_York` explicitly; never compare a
  timestamp with a date in the server's zone.

# Durable knowledge updates

- `docs/architecture/SYSTEM_DESIGN.md`.
- `docs/ml/PREDICTOR_PLAN.md`.
- `docs/validation/MIGRATION_HEAD_HANDOVER.md`.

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
