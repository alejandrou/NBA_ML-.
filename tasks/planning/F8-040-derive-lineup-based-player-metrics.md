---
id: F8-040
title: Derive lineup-based player metrics
track: data
areas:
  - planning
  - ml
  - data-quality
priority: 55
depends_on:
  - F8-046
  - F8-031
read:
  - docs/ml/PREDICTOR_PLAN.md
  - docs/architecture/PLAYER_METRICS.md
  - docs/validation/PER_GAME_ACQUISITION_PILOT.md
  - src/nba_data/scraping/parsers/play_by_play.py
validation: []
critical_actions:
  - None of its own. It reads play-by-play that F8-046 loads under the owner's instruction; this card acquires nothing.
---

# Goal

Once play-by-play and reconstructed lineups are in `nba`, add the player metrics
that season tables cannot give: rim deterrence, opponent accuracy at the rim,
and a regularized on-court impact. They complete `player-season-metrics` (the
three rim metrics left out of v1) and feed the "Rim Protector" role.

# Evidence and current state

- F8-046 loads play-by-play for 2014-15 to 2025-26 whatever any model result,
  with event types and participant roles, period-start lineups, and a per-game
  reconciliation status. The v5 rehearsal reconciled 12,907 of 14,435 games.
  Use only current reconciled feeds for per-game lineups and report the 1,528 exclusions.
  Across all games, 5,423 of 306,773 lines failed (1.768 %), so the 2 % gate
  passes. From 2019–20 on 0.98 % fail, before it 2.83 %
  (`docs/validation/PLAY_BY_PLAY_ARCHIVE.md`).
- The events come from an ESPN archive, so the shot distance below has to be
  measured again on their text; `source_x` and `source_y` hold shot coordinates.
- `parsers/play_by_play.py` keeps each event's `description` text but extracts
  no shot distance. `F8-015` measured that all 4,670 field-goal attempts in the
  pilot's games from 2014-15 on state a distance or "at rim", so the distance
  is recoverable from the text.
- Spreadsheet Sports' rim-protection metric is a ridge regression on ten-man
  units with a prior from block rate. Its own page reports that the prior
  improved out-of-sample prediction (0.061 against 0.057 for deterrence, 0.069
  against 0.059 for accuracy), a year-to-year stability of 0.86 combined and
  0.59 for deterrence, and an R² of 0.85 against block rate. The study also
  found a constant that differs between its page and its dataset, and no team
  term in the model.

# Human decisions or resources

- [x] **The schema** (built in F8-046): `stats.play_by_play_feeds`,
      `_events`, `_participants`, and `_period_lineups`. Lineup stints are not
      stored; this card derives them from events and period-start lineups.
- [x] **Ideas adopted**: shrink toward what box-score statistics predict (block
      rate for the rim metrics, `bpm` for impact) rather than toward zero;
      validate on lineups of a later season the fit never saw; publish
      year-to-year stability beside each metric; pool two seasons only if the
      validation supports it.
- [x] **Mistakes not inherited**: constants come from the data and are stored
      with the definition version; a team-season term is evaluated so scheme is
      not credited to players; intervals come from a bootstrap over games, not
      from the shrinkage formula.
- [x] **A gate before building**: first measure how much a lineup-based rim
      number adds to block rate and `dbpm` in predicting later-season lineups.
      The threshold is fixed when the card is prepared, before the number is
      seen; if it adds too little, the metric is not built and the finding is
      recorded.
- [x] **Games that fail lineup reconciliation are excluded and counted**, by
      F8-046's status.

# Acceptance criteria

To write in `prepare-task` once `F8-015`'s schema piece is merged.

# Impact

- A shot-distance extraction from event text, new metric definitions under a
  new definition version, and a revised "Rim Protector" rule (`player-roles-v2`).

# Cross-track impact

- Additive: new metric keys in the `features` tables the metrics routes already
  serve.

# Implementation notes

Proposed pieces, in order (IDs minted by `prepare-task`):

1. **Shot distance and rim attempts** — parse distance from the event
   description; define a rim attempt; validate counts against the official
   `shooting` shares per player-season.
2. **Information gate** — the measurement above, with its pre-registered
   threshold.
3. **Rim metrics** — deterrence and accuracy saved, with the block-rate prior,
   unseen-lineup validation, stability, and bootstrap intervals.
4. **Regularized impact** — shared with `F8-015`'s model part where it overlaps;
   one implementation, not two.

# Durable knowledge updates

- `docs/architecture/PLAYER_METRICS.md`.
- `docs/ml/PREDICTOR_PLAN.md`.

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
