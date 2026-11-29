---
id: F8-043
title: Reconstruct period lineups and reconcile play-by-play
track: data
areas:
  - scraping
  - data-quality
  - testing
  - documentation
priority: 97
depends_on: []
read:
  - docs/validation/PER_GAME_ACQUISITION_PILOT.md
  - docs/ml/PREDICTOR_PLAN.md
  - src/nba_data/scraping/parsers/play_by_play.py
  - src/nba_data/scraping/parsers/box_score.py
  - src/nba_data/scraping/game_pilot_manifest.py
  - src/nba_data/scraping/cache.py
  - tests/unit/test_play_by_play_parser.py
  - tests/unit/test_box_score_parser.py
validation:
  - uv run pytest tests/unit/test_play_by_play_parser.py tests/unit/test_play_by_play_events.py tests/unit/test_box_score_period_lines.py tests/unit/test_play_by_play_lineups.py tests/unit/test_box_score_parser.py
  - uv run nba-data validate play-by-play-reconciliation --manifest tasks/manifests/F8-001-game-pilot-games-20260923.json --output reports/f8-043/pilot.json
  - uv run ruff check .
  - uv run mypy src/nba_data
  - uv run pytest
  - uv run python scripts/validate_tasks.py
critical_actions:
  - None. Offline over cached pages; no request, no database write.
---

# Goal

Turn a cached play-by-play page and its box score into classified events,
participants with roles, the five players of each team at every period start,
and a reconciliation status per game against published plus-minus — pure code
with tests, measured on the pilot and reusable on every acquired game.

# Evidence and current state

- `parse_play_by_play_page` returns ordered events with period, clock, side,
  description, points, score, and the player ids linked in the cell; it does not
  classify events or roles (`parsers/play_by_play.py`).
- `parse_box_score_page` reads only each period's points
  (`parsers/box_score.py:225`); the quarter and overtime boxes
  (`box-<CODE>-q<n>-basic`, `box-<CODE>-ot<n>-basic`) carry per-player seconds.
  Published plus-minus is `BoxScorePlayerLine.plus_minus` (`box_score.py:107`).
- The 2026-11-06 probe (not in the repository) measured the method on the
  pilot: 178 of 178 in-scope period starts resolve, 0 contradictions, 392 of 394
  plus-minus lines exact with scoring before substitutions at equal clock, 153
  in feed order (`PER_GAME_ACQUISITION_PILOT.md`, period-start lineup probe).
- Pilot quirks to honour: fouls sit in the column of the team that drew them;
  some team events name no player; an inactive player can appear (finding 11).

# Human decisions or resources

- [x] **Method** (2026-11-06): a player with seconds in a period's box started
      it unless their first logged substitution in it brings them in; at equal
      clock, scoring applies before substitutions.
- [x] **Status per game** (owner, 2026-11-29, stored by F8-044):
      `reconciled` — every period start resolves to five per team, no
      substitution or event contradicts the lineup, every published plus-minus
      line reproduces exactly; `plus_minus_mismatch` — resolved and
      uncontradicted, some lines differ (counted); `contradicted` — a period
      start does not resolve to five or a substitution's leaving player is off
      the floor; `unverified` — no real published plus-minus (all blank, or all
      zero as in the 2023 Cup final), never counted as a pass.
- [x] **Gate for impact features**: at most 2 % of published plus-minus lines
      fail to reproduce, on the pilot's 20 in-scope games here and on every
      acquired game in F8-045.

# Acceptance criteria

- `parse_box_score_period_lines(html)` in `parsers/box_score.py`: per team and
  period, each player's seconds; `parse_box_score_page` and the game loader's
  results do not change.
- An event classifier (pure, beside the parser) gives each event a type and
  subtype — made/missed field goal with distance or "at rim", free throw,
  rebound, turnover, foul, violation, substitution, timeout, jump ball, period
  start/end, other — keeps the original description, and assigns participant
  roles (shooter, assister, blocker, rebounder, fouler, fouled, stealer,
  entering, leaving, other). Unknown text is `other`, never dropped.
- `play_by_play_lineups.py` (pure): period-start lineups by the method above,
  the game walk, each player's reconstructed plus-minus, and the status.
- `nba-data validate play-by-play-reconciliation --manifest <path> [--output]`
  reads the play-by-play entries of a game or season manifest from the cache,
  reports per game and in total (period starts resolved, contradictions,
  plus-minus lines exact, status counts, share of failing lines), and exits 1
  if a listed page or its box score is not cached or does not parse.
- Tests: scoring before a same-clock substitution changes plus-minus as
  measured; a player who enters by his first substitution is not a starter; a
  period start with four or six candidates is `contradicted`; all-zero and blank
  plus-minus are `unverified`; a foul in the drawing team's column keeps the
  fouler's team; an event naming no player has no participant; unknown text is
  `other`.
- On the pilot: the in-scope figures equal or beat the probe's (178 of 178, 0
  contradictions, at least 392 of 394 lines); any difference is recorded.

# Scope

`parsers/box_score.py` (one added reader), `parsers/play_by_play.py` or a sibling
classifier module, `scraping/play_by_play_lineups.py`, the CLI command, their
tests, the pilot record.

# Out of scope

Schema, loader, acquisition. Possessions and stints as stored tables. Features
and models.

# Impact

- One new CLI command; two new pure modules; one added reader.

# Cross-track impact

- None.

# Implementation notes

- Keep the period reader apart from `parse_box_score_page`, so the loader cannot
  change and pays no extra parse.
- Build the fixtures from cached pilot pages, trimmed, as the existing parser
  tests do.
- Read many pages with a process pool when the command runs on a full season.

# Durable knowledge updates

- `docs/validation/PER_GAME_ACQUISITION_PILOT.md` — the gate measured by real
  code, replacing the probe's caveat.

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
