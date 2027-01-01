---
id: F8-015
title: Evaluate play-by-play features in the predictor
track: data
areas:
  - planning
  - ml
  - database-read
priority: 89
depends_on:
  - F8-009
  - F8-046
read:
  - docs/ml/PREDICTOR_PLAN.md
  - docs/ml/TEAM_PREDICTOR_EVALUATION.md
  - docs/validation/PLAY_BY_PLAY_ARCHIVE.md
  - docs/validation/PER_GAME_ACQUISITION_PILOT.md
  - src/nba_data/ml/splits.py
  - src/nba_data/ml/evaluation.py
  - src/nba_data/ml/team_features.py
validation: []
critical_actions:
  - Only if features are kept, a later card adds `features.possessions` and `features.lineup_stints*`; applying that schema to nba needs the owner's direct instruction.
---

# Goal

Stage 4, step two, model part: possessions, team profiles, and regularized
impact from the play-by-play loaded in `nba`, kept in the predictor only if they
beat the best model that needs no play-by-play, on the same games.

# Evidence and current state

- **Split on 2026-11-29**, and the data part consolidated in F8-046. This card
  keeps only the model.
- **The lineup gate passes** (F8-046, 2027-01-01). In v5, 5,423 of 306,773
  published plus-minus lines failed (1.768 % against a 2 % limit). From 2019–20
  on, 0.98 % fail. The five seasons before fail 2.83 %, so a fit span that
  reaches them needs its own justification. Fit on `reconciled` games.
  See `docs/validation/PLAY_BY_PLAY_ARCHIVE.md`.
- Flag or exclude all 754 games with score gaps for possession counts. In 731
  games the events undershoot the official score, including 654 in 2015–16.
  In 23 games they overshoot it.
- Possessions are never counted as independent wins (plan Stage 4).
- Period minutes are noisier in 2014-15 and 2015-16 (1,582 of the 1,885 games
  with a minutes gap); 2014-15 produces no training row (`ml/splits.py`).

# Human decisions or resources

- [x] **Play-by-play is a data product** (owner, 2026-11-16): acquisition and
      loading no longer wait on any model result.
- [x] **F8-019 deleted** (owner, 2026-11-29): with play-by-play loaded, this
      card's evaluation covers what the quarter-box test would have measured.
- [x] **Comparison** (2026-11-06): the incumbent is `team-player-pregame-v1` if
      F8-009 records a go, otherwise `team-pregame-v1`. Its family, window, and
      regularization stay fixed; no grid or folds. Each new set faces the set
      selected before it by F8-007's rule on 2025, and 2026 is scored once for
      the record. If reconciliation removes games, the incumbent is also
      reported on that reduced set.
- [x] **Lineup-free first, impact last** (2026-11-06): lineup-free features test
      a different signal, so their loss does not cancel impact; impact needs the
      lineup gate. A loss without availability is an expected outcome, not a
      reason to tune.
- [x] **Injuries stay out.**
- [ ] **Feature definitions**, fixed before any result, once F8-009 records its
      outcome: the lineup-free set (possession-based ratings, shot-profile and
      pace profiles over F8-011's windows) and the impact fit (ridge over
      lineup stints, penalty and fit span fixed in advance).

# Acceptance criteria

To write in `prepare-task` once the feature definitions are fixed: two pieces,
lineup-free features and impact, each with its leakage test and report.

# Impact

- New feature sets in the harness; `features.*` tables only through a later card
  if features are kept.

# Cross-track impact

- None until Stage 5 exposes player availability in the prediction response.

# Implementation notes

- Read events, lineups, and statuses from `nba` (F8-046), only current feeds.
- Nothing refreshes play-by-play for the season in progress: it arrives in archive
  exports. Serving a play-by-play model needs a repeatable source first; a
  promotion card has to weigh that cost.

# Durable knowledge updates

- `docs/ml/PREDICTOR_PLAN.md` — the Stage 4 play-by-play result, dated.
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
