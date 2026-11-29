---
id: F8-037
title: Evaluate a roster-based early-season prior
track: data
areas:
  - ml
  - database-read
  - testing
  - documentation
priority: 60
depends_on:
  - F8-009
read:
  - docs/ml/PREDICTOR_PLAN.md
  - docs/ml/TEAM_PREDICTOR_EVALUATION.md
  - src/nba_data/ml/team_features.py
  - src/nba_data/ml/evaluation.py
  - src/nba_data/ml/splits.py
  - src/nba_data/ml/elo.py
  - src/nba_data/ml/predict.py
  - src/nba_data/db/models/stats.py
validation:
  - uv run pytest tests/unit/test_roster_prior_features.py tests/unit/test_ml_evaluation.py tests/unit/test_ml_dependency_boundary.py
  - uv run ruff check .
  - uv run mypy src/nba_data
  - uv run pytest
  - uv run nba-data ml evaluate --feature-set team-roster-prior-v1 --output reports/ml/f8-037/evaluation.json --artifact-dir data/models
  - bash scripts/validate_database.sh
  - uv run python scripts/validate_tasks.py
critical_actions:
  - None. Read-only features and evaluation over loaded tables; no acquisition, no database write, and the served model does not change.
---

# Goal

Find out whether knowing who is on a team helps early in a season. Elo carries
75 % of last season's rating whoever left or arrived, and the predictor answers
`insufficient_history` until each team has five games. This card measures one
variable — the roster's strength by last season's published impact — against
the incumbent, by the plan's rule.

# Evidence and current state

- `ml/elo.py` regresses each rating to 1505 between seasons with a carry of
  0.75; nothing looks at the roster.
- `ml/predict.py` withholds a forecast while either team has fewer than five
  complete recent games.
- Spreadsheet Sports starts its ratings from last season's net rating adjusted
  for roster change by minutes and impact, and reports that roster continuity
  and coaching experience, tried alone, made its backtest worse.
- `stats.player_season_advanced` holds `bpm` and `mp` for every player-season
  from 2000; `stats.player_game_totals` holds every line from 2014-15,
  inactive lines included.
- `F8-009` adds the per-game player history query and each team's expected
  minutes; this card reuses them.

# Human decisions or resources

- [x] **No October roster source** (decided 2026-11-16). The roster is the set
      of players with a line, active or inactive, in the team's games of the
      season before the cutoff. A team's first game has none, so the variable
      is blank there. A roster page or a second provider is not acquired for
      this.
- [x] **Prior per player**: last regular season's `bpm`, shrunk toward
      replacement level, `bpm × mp / (mp + 500) + (−2.0) × 500 / (mp + 500)`.
      A player with no row last season (a rookie, or back from a year out)
      gets −2.0.
- [x] **Team value**: the expected-minutes-weighted mean of the priors over
      `F8-009`'s rotation, and the share of those minutes held by players
      without a row last season. Two variables, as home − away differences.
- [x] **Feature set** `team-roster-prior-v1` = the incumbent selected by
      `F8-009` plus those two.
- [x] **No leakage**: last season's published values are final before the
      first game; the roster and minutes come from lines dated by the same
      cutoff as `F8-009`.
- [x] **Comparison**: the incumbent's family, window, and regularization
      refitted with the new set, against the incumbent on 2025 by `F8-007`'s
      selection rule; 2026 is scored once for the record.
- [x] **Early-season slice, descriptive only**: the same comparison restricted
      to games where either team has played fewer than ten is reported and
      decides nothing.
- [x] **Second question, pre-registered**: on games now answered
      `insufficient_history` where both teams have at least one game, a
      logistic model on the carried Elo difference, the two roster variables,
      and rest is compared with the home-rate baseline on 2025. If the 95 %
      block-bootstrap interval of the log-loss difference lies entirely below
      0, the report recommends a follow-up card to serve early forecasts;
      otherwise `insufficient_history` stays as it is.
- [x] **The served model does not change here.**

# Acceptance criteria

- `src/nba_data/ml/roster_prior.py` (pure) and a read-only query for last
  season's `bpm` and `mp` per player; `ml evaluate --feature-set` accepts
  `team-roster-prior-v1`.
- Leakage test: changing any line dated after the cutoff, any line of the
  target game, or any value of the current season's `advanced` table leaves the
  target's roster variables unchanged.
- Tests: a rookie; a player traded in the off-season counts for the new team
  from his first line there; a player with last season's row on two teams (the
  aggregate row is used); a team's first game (blank, not zero); a rotation
  made only of players without a prior row.
- The report compares both sets on identical game ids, gives the early-season
  slice, answers the second question by its rule, and states each outcome in
  one sentence. `TEAM_PREDICTOR_EVALUATION.md` and `PREDICTOR_PLAN.md` record
  it, dated.

# Scope

`src/nba_data/ml/` (one new module, one query, the feature-set option), tests,
and `docs/ml/`.

# Out of scope

Roster continuity and coaching variables as stand-alone features. Injuries and
availability. Promoting a model. Any table or revision. Acquiring rosters.

# Impact

- A third feature set in the harness.

# Cross-track impact

- None.

# Implementation notes

- Keep the roster variables in their own module so `team-pregame-v1` and
  `team-player-pregame-v1` stay byte-identical.
- If `F8-009` records a no-go, the incumbent is `team-pregame-v1` and the
  rotation code is still reused from it.

# Durable knowledge updates

- `docs/ml/PREDICTOR_PLAN.md`.
- `docs/ml/TEAM_PREDICTOR_EVALUATION.md`.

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
