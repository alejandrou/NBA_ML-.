---
id: F8-041
title: Gate the play-by-play acquisition
track: data
areas:
  - scraping
  - testing
  - documentation
priority: 99
depends_on: []
read:
  - docs/validation/GAME_DATASET_ACQUISITION.md
  - docs/validation/PER_GAME_ACQUISITION_PILOT.md
  - src/nba_data/scraping/game_season_manifest.py
  - src/nba_data/scraping/game_season_planning.py
  - src/nba_data/scraping/game_season_acquisition.py
  - src/nba_data/scraping/game_pilot_manifest.py
  - src/nba_data/cli/main.py
  - tests/unit/test_game_season_manifest.py
  - tests/unit/test_game_season_planning.py
  - tests/unit/test_game_season_acquisition.py
validation:
  - uv run pytest tests/unit/test_game_season_manifest.py tests/unit/test_game_season_planning.py tests/unit/test_game_season_acquisition.py tests/unit/test_rate_limited_client.py
  - uv run nba-data acquisition plan-game-play-by-play --help
  - uv run nba-data acquisition plan-game-play-by-play --season 2026 --output reports/f8-041/NBA_2026_play-by-play.draft.json
  - uv run nba-data acquisition dry-run-game-season reports/f8-041/NBA_2026_play-by-play.draft.json --output reports/f8-041/NBA_2026_play-by-play.dry-run.json
  - uv run ruff check .
  - uv run mypy src/nba_data
  - uv run pytest
  - uv run python scripts/validate_tasks.py
critical_actions:
  - None during implementation. Planning and dry runs read the cache only. Approving any play-by-play manifest and every live batch belong to F8-042, on the owner's direct instruction.
---

# Goal

Let the existing per-season acquisition gate fetch Basketball Reference
play-by-play pages (`/boxscores/pbp/<game_id>.html`) for exactly the games whose
box scores Stage 2 selected, one season per manifest, with the same approval
flags, pacing, ceilings, and cache rules.

# Evidence and current state

- `game_season_manifest.py:38` allows two page types, league schedule and box
  score; `MAX_SEASON_URLS = 1400`, 10 requests per minute by default, never above
  20.
- `game_pilot_manifest.py:29,58,116` already defines
  `PAGE_TYPE_PLAY_BY_PLAY`, its path pattern, and its URL builder; the pilot
  fetched 30 such pages.
- `select_season_games` (`game_season_planning.py:178`) picks each season's games
  from cached month pages and checks the reviewed count; `plan_game_box_scores`
  turns that selection into a draft. Play-by-play needs the same selection.
- `acquire-game-season` (`cli/main.py:1426`) refuses without `--owner-approved`
  and `--execute-approved-manifest`, accepts `--max-fetches` to resume from the
  cache, stops on 429 with no retry, and follows no redirect.
- Stage 2 cached 14,442 selected box scores for 2014-15 to 2025-26 (F8-018).
  At F8-006's 6.29 s per page, all seasons take about 25 hours, about 2 hours
  per season.

# Human decisions or resources

- [x] **Seasons** (owner, 2026-11-16): 2014-15 to 2025-26 (end years 2015 to
      2026), newest first, one season per manifest and batch. 2026-27 is out.
- [x] **Reuse, do not fork, the gate**: play-by-play becomes a third page type
      of the Stage 2 season manifest, so `dry-run-game-season` and
      `acquire-game-season` run it unchanged.

# Acceptance criteria

- `game_season_manifest.py` accepts a play-by-play entry whose URL matches
  `/boxscores/pbp/<game_id>.html` and whose game id belongs to the manifest's
  season; a manifest still holds one page type, and the 1,400-URL ceiling and
  rate rules are unchanged.
- `plan_game_play_by_play(season, cache, planned_at)` selects games with
  `select_season_games` and writes one entry per selected game. It fails closed,
  writing nothing, if any selected game's box score is not cached, so
  play-by-play never covers a game the database lacks.
- `nba-data acquisition plan-game-play-by-play --season N [--output]` writes a
  draft (kind `play-by-play`) from the cache only and refuses to overwrite a file.
- `dry-run-game-season` and `acquire-game-season` handle a play-by-play manifest
  with no new flag; without both approval flags the acquisition still refuses.
- Tests: a draft for a season lists one entry per selected game; a missing box
  score stops planning; a play-by-play URL of another season is rejected; a
  mixed-type manifest is rejected; an approved play-by-play manifest is acquired
  through a fake client, skips cached pages, stops on 429, and resumes after
  `--max-fetches`.
- `docs/validation/PLAY_BY_PLAY_ACQUISITION.md` gives the per-season procedure
  (plan, review, approve into `tasks/manifests/F8-042-NBA_<season>-play-by-play-<date>.json`,
  dry run, acquire, rerun to confirm zero fetches) and the expected page counts.

# Scope

`game_season_manifest.py`, `game_season_planning.py`, the CLI command, their
tests, the new acquisition document.

# Out of scope

Any live request. Parsing beyond what planning needs. Schema, loader, lineups.
The pilot gate and the current-season gate.

# Impact

- One new CLI command; one new page type in the Stage 2 season manifest.

# Cross-track impact

- None.

# Implementation notes

- The `--owner-approved` flags, the manifest schema, the acquisition guards, and
  their tests are a runtime safety interlock (`AGENTS.md`): extend them, never
  weaken them.
- Reuse the pilot's `PAGE_TYPE_PLAY_BY_PLAY` constant and URL builder rather than
  defining a second one.

# Durable knowledge updates

- `docs/validation/PLAY_BY_PLAY_ACQUISITION.md` (new).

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
