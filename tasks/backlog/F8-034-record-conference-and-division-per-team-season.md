---
id: F8-034
title: Record conference and division per team-season
track: data
areas:
  - scraping
  - data-quality
  - testing
  - documentation
priority: 68
depends_on: []
read:
  - docs/domain/BUSINESS_RULES.md
  - docs/architecture/SYSTEM_DESIGN.md
  - src/nba_data/domain/team_codes.py
  - src/nba_data/db/models/core.py
  - src/nba_data/scraping/parsers/team_season.py
  - src/nba_data/scraping/team_season_pages.py
  - src/nba_data/scraping/snapshot_cache.py
validation:
  - uv run pytest tests/unit/test_team_alignment.py tests/unit/test_team_season_parser.py
  - uv run ruff check .
  - uv run mypy src/nba_data
  - uv run pytest
  - uv run nba-data validate team-alignment --output reports/validation/f8-034
  - uv run python scripts/validate_tasks.py
critical_actions:
  - None. A constant in code checked against pages already in the cache; no request, no revision, no database write.
---

# Goal

Know which conference and division every team plays in, from 2004-05 on.
Standings, seeding, and the season simulation (`F8-035`, `F8-036`) need it, and
`core.teams` does not hold it. It is written once as reference data in code and
verified against the cached team pages.

# Evidence and current state

- `core.teams` and `core.team_seasons` carry codes and names only
  (`db/models/core.py`); neither `parsers/team_season.py` nor the normalizer
  reads a conference or division.
- Measured on 2026-11-16 (read-only) on cached team pages: the record line
  reads `Finished 5th in NBA Southeast Division` for 2005 and `Finished 4th in
  NBA Eastern Conference` for 2016 and 2026. So the cache names the division in
  earlier seasons and only the conference in later ones; no cached page gives
  every team's division for every season.
- The league's alignment has not changed since 2004-05: six divisions of five.
  Franchise moves kept their division (`SEA`/`OKC` Northwest; `NOH`/`NOK`/`NOP`
  Southwest; `CHA`/`CHO` Southeast; `NJN`/`BRK` Atlantic).

# Human decisions or resources

- [x] **Reference data in code, not a table**: `src/nba_data/domain/
      team_alignment.py`, `alignment_for(team_abbreviation, season_year) ->
      Alignment(conference, division)`, keyed by the era abbreviation stored in
      `core.team_seasons.team_abbreviation`. No consumer needs it in SQL yet;
      `F8-039` decides whether simulation rows carry it.
- [x] **Coverage starts at season year 2005.** An earlier season raises a
      named error; nothing is guessed for the 29-team alignment.
- [x] **No acquisition.** Standings pages are not fetched; the constant is
      checked against what the cache already says.
- [x] **The check is a command, not a test**: tests stay offline and never read
      `data/`. `nba-data validate team-alignment` reads cached pages only,
      constructs no HTTP client, and fails on any disagreement.
- [x] **The finishing position is parsed too** (`Finished Nth in NBA <group>`),
      because `F8-035` uses the conference rank of 2016 onward to check its
      seeding.

# Acceptance criteria

- `domain/team_alignment.py` with the 30-team mapping, its two enums, and the
  named error; a synthetic code (`TOT`, `2TM`) is rejected through
  `domain/team_codes.py`.
- `parsers/team_season.py` gains a pure `parse_standing_line(html) ->
  StandingLine | None` (rank, group name, group kind `division` or
  `conference`), tolerant of a season in progress (no `Finished`).
- `nba-data validate team-alignment [--output <dir>]`: for every cached NBA
  team-season page from 2005 on (archive cache, and the latest snapshot for the
  current season), compares the page's group with the constant. The JSON report
  lists pages checked, by kind, matches, mismatches, and pages whose line did
  not parse. Non-zero exit on a mismatch or an unparsed line.
- Unit tests: every season from 2005 to 2027 has 30 teams, 15 per conference,
  5 per division; each renamed franchise resolves under both abbreviations; a
  season before 2005 raises; a synthetic code raises; the parser on inline HTML
  for the division form, the conference form, an in-progress form, and a page
  without the line.
- Review records the command's report over the real cache with zero mismatches,
  or each mismatch explained and the constant corrected.
- `BUSINESS_RULES.md` records the alignment's coverage and that it is reference
  data, not scraped.

# Scope

One new domain module, one parser function, one validation command, tests, and
`BUSINESS_RULES.md`.

# Out of scope

Any table or revision. Seasons before 2004-05. Standings themselves
(`F8-035`). Fetching anything.

# Impact

- A new domain module and a validation command; no existing behaviour changes.

# Cross-track impact

- None. If the app later needs conference or division, that is a handoff from
  `F8-039`.

# Implementation notes

- Reuse the readers in `scraping/team_season_pages.py` and the snapshot cache's
  latest-snapshot rule; do not walk `data/` by hand.
- The record line sits in the page's meta block, sometimes inside an HTML
  comment; the existing parser already uncomments tables — check before
  writing a second pass.

# Durable knowledge updates

- `docs/domain/BUSINESS_RULES.md`.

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
