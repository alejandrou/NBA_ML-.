---
id: F8-029
title: Parse the awards column into player-season awards
track: data
areas:
  - database-read
  - data-quality
  - testing
  - documentation
priority: 79
depends_on: []
read:
  - docs/domain/BUSINESS_RULES.md
  - docs/architecture/PLAYER_PAGE_STATS_MAPPING.md
  - src/nba_data/db/models/stats.py
  - src/nba_data/scraping/loaders/team_season_stats.py
validation:
  - uv run pytest tests/unit/test_player_awards.py tests/unit/test_cli_features.py
  - uv run ruff check .
  - uv run mypy src/nba_data
  - uv run pytest
  - uv run nba-data features report-awards --output reports/features/f8-029
  - uv run python scripts/validate_tasks.py
critical_actions:
  - None. A pure parser and a read-only report over a column already loaded; no acquisition, no database write.
---

# Goal

Read the `awards` text every official stats row already carries and turn it into
structured player-season awards — MVP vote rank, All-NBA team, All-Star, and
the rest — without Wikipedia and without a request. This card delivers the pure
parser and a report; `F8-030` and `F8-031` store the result.

# Evidence and current state

- `awards` is a `String(200)` on all 32 player stats tables
  (`db/models/stats.py`) and is served verbatim by the API; nothing interprets
  it.
- Measured on 2026-11-16 over the 805 cached NBA team pages (read-only): 13,360
  non-empty cells, 390 distinct strings, longest 33 characters, comma-separated
  tokens of 13 kinds: `AS`, `MVP-N`, `DPOY-N`, `6MOY-N`, `ROY-N`, `CPOY-N`,
  `MIP-N`, `Finals MVP-N`, `NBA1`, `NBA2`, `NBA3`, `DEF1`, `DEF2`. Example:
  `MVP-13,DPOY-15,MIP-1,AS,NBA3,DEF1`.
- The aggregate rows come from player pages, which were not part of that
  measurement and may carry tokens the team pages do not. The parser must
  therefore report what it does not recognise rather than drop it.

# Human decisions or resources

- [x] **Version**: `PLAYER_AWARDS_DEFINITION_VERSION = "player-awards-v1"`.
- [x] **Source**: `stats.player_season_totals.awards`, the regular-season
      aggregate row. The other seven families are read only to check that they
      agree; a player-season whose families disagree yields no awards and is
      reported as `conflict`.
- [x] **Mapping**: `MVP-N` → `mvp`, `DPOY-N` → `dpoy`, `ROY-N` → `roy`,
      `6MOY-N` → `sixth_man`, `MIP-N` → `mip`, `CPOY-N` → `clutch_player`,
      `Finals MVP-N` → `finals_mvp`, each with `vote_rank = N`; `AS` →
      `all_star`; `NBA1` to `NBA3` → `all_nba` with `team_number`; `DEF1`,
      `DEF2` → `all_defensive` with `team_number`.
- [x] **Fail closed**: a token outside the vocabulary is never guessed or
      dropped silently. It is listed in the report with its player-season
      count, the report command exits non-zero, and the vocabulary is extended
      only by a code change with a test.
- [x] **Postseason tables** are read for the report's vocabulary section only;
      v1 parses no award from them.
- [x] **Blank is not "no award".** A null or empty cell yields no rows and is
      counted apart from a parsed cell.

# Acceptance criteria

- `src/nba_data/features/awards.py`: `parse_awards(text) -> ParsedAwards` with
  the recognised awards and the unrecognised tokens, pure and total (it never
  raises on input text).
- `nba-data features report-awards --output <dir>` is read-only and writes a
  JSON report: per season, player-seasons with awards, counts per award,
  conflicts between families, unrecognised tokens with counts, and the
  postseason vocabulary. Non-zero exit when any token is unrecognised or any
  conflict exists.
- Unit tests: each of the 13 token kinds; the longest observed string; order
  preserved; surrounding whitespace; a duplicated token (reported, one award);
  an unknown token next to known ones (known ones parsed, unknown listed);
  `None`, empty, and whitespace-only cells; a rank that is not a positive
  integer (unrecognised).
- Review records the report on `nba`: the vocabulary actually stored, and the
  decision taken for every token beyond the 13 above (mapped with a test, or
  left unrecognised with a reason).

# Scope

One new module under `src/nba_data/features/`, a CLI command, tests, and a
section of `PLAYER_METRICS.md`.

# Out of scope

Storage and serving (`F8-030`, `F8-031`, `F6-023`). Vote shares, which the
column does not carry. Any model of awards.

# Impact

- One report command; no existing behaviour changes.

# Cross-track impact

- None until stored and served.

# Implementation notes

- `Finals MVP-N` contains a space; split on commas only.
- If `F8-026` has not merged, this card creates the `features` package and CLI
  group; whichever lands second adopts the other's.

# Durable knowledge updates

- `docs/architecture/PLAYER_METRICS.md` — the awards vocabulary and its source.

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
