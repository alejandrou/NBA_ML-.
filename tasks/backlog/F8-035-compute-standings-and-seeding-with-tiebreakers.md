---
id: F8-035
title: Compute standings and seeding with tiebreakers
track: data
areas:
  - ml
  - database-read
  - data-quality
  - testing
  - documentation
priority: 67
depends_on:
  - F8-034
read:
  - docs/ml/PREDICTOR_PLAN.md
  - docs/domain/BUSINESS_RULES.md
  - src/nba_data/domain/team_alignment.py
  - src/nba_data/ml/team_games.py
  - src/nba_data/db/models/core.py
  - src/nba_data/scraping/parsers/team_season.py
validation:
  - uv run pytest tests/unit/test_standings.py tests/unit/test_cli_ml.py
  - uv run pytest tests/integration/test_team_game_history_postgres.py
  - uv run ruff check .
  - uv run mypy src/nba_data
  - uv run pytest
  - uv run nba-data ml check-standings --output reports/ml/f8-035
  - uv run python scripts/validate_tasks.py
critical_actions:
  - None. A pure function and a read-only check over loaded games and cached pages; no acquisition, no database write.
---

# Goal

Turn a list of game results into conference standings and seeds 1 to 15, with
the league's tiebreakers. The season simulation (`F8-036`) calls it ten thousand
times per run, and it is checked first against what really happened from
2015-16 to 2025-26.

# Evidence and current state

- `core.games` and `stats.team_game_totals` hold every game from 2014-15 to
  2025-26 with its `game_type`; nothing computes a standing.
- `F8-034` provides conference and division per team-season and parses each
  cached team page's finishing position, which names the conference rank from
  2016 on.
- Whether Basketball Reference's "Finished Nth" is the playoff seed or a
  ranking by record is not documented; the check below is written so that
  either reading is handled.

# Human decisions or resources

- [x] **Input**: final games with `game_type = 'regular_season'` only. Play-in,
      playoff, and cup-final games never count toward the record; the cup's
      earlier rounds are regular-season games and do.
- [x] **Order**: by winning percentage, so seasons with unequal games played
      (2019-20) need no special case.
- [x] **Two-team tie**: (1) head-to-head winning percentage; (2) a division
      leader over a team that is not one; (3) division record, when both are
      in the same division; (4) conference record; (5) point differential over
      all games; (6) a seeded draw.
- [x] **Tie of three or more**: (1) division leader; (2) winning percentage in
      the games among the tied teams; (3) division record, when all share a
      division; (4) conference record; (5) point differential; (6) a seeded
      draw. After one team is placed, the procedure restarts for the rest.
- [x] **Known deviation**: the league's steps on records against
      playoff-eligible teams are left out — they depend on the standings being
      computed. It is documented, and its effect is what the check measures.
- [x] **The draw is deterministic**: seeded by the season and the tied teams,
      and every use is flagged `tie_broken_by_draw` in the output.
- [x] **Check, pre-registered**: against the conference rank on cached team
      pages for 2016 to 2026. Pass when at least 95 % of team-seasons match and
      every mismatch involves teams level on wins and losses. A mismatch
      between teams with different records is a defect and fails the card.
- [x] **Division winners get no seeding privilege** beyond the tiebreak, as the
      league has done since 2015-16.

# Acceptance criteria

- `src/nba_data/ml/standings.py`, pure and free of `numpy` and `sklearn`:
  `compute_standings(results, alignment, season_year) -> Standings`, giving per
  team wins, losses, percentage, conference and division records, point
  differential, conference rank, and the tiebreak step that placed it.
- `nba-data ml check-standings [--season ...] [--output <dir>]` is read-only:
  it computes standings from the database and compares them with the cached
  pages through `F8-034`'s parser. The report lists, per season, matches,
  mismatches with both ranks and the teams' records, and draws used. Non-zero
  exit when the rule above fails.
- Unit tests: a season with no ties; each two-team step deciding alone; each
  multi-team step deciding alone; the restart after one team is placed; a
  division leader with a worse record than a non-leader (no privilege); unequal
  games played; a draw, identical across runs; a non-regular game ignored; a
  team with no games.
- Review records the check's report for 2016 to 2026 and the rule's outcome.
- `PREDICTOR_PLAN.md` gains the tiebreak procedure and its known deviation.

# Scope

`src/nba_data/ml/standings.py`, one CLI command, tests, and `PREDICTOR_PLAN.md`.

# Out of scope

Simulation (`F8-036`). Play-in and playoff brackets. Storing standings. The
API.

# Impact

- A new pure module and a read-only command.

# Cross-track impact

- None.

# Implementation notes

- The simulation calls this per simulated season: keep it allocation-light and
  accept results as plain tuples, not ORM rows.
- Read games through the existing read-only history query
  (`ml/team_games.py`); do not write a second query for the same rows.

# Durable knowledge updates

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
