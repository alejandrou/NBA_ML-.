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

## Automated validation

- Command: `uv run pytest tests/unit/test_game_season_manifest.py tests/unit/test_game_season_planning.py tests/unit/test_game_season_acquisition.py tests/unit/test_rate_limited_client.py`
- Result: 133 passed.
- Command: `uv run nba-data acquisition plan-game-play-by-play --help`
- Result: shows `--season` (required) and `--output` ("Never overwrites").
- Command: `uv run nba-data acquisition plan-game-play-by-play --season 2026 --output reports/f8-041/NBA_2026_play-by-play.draft.json`
- Result: draft written from the cache; `selected_games` 1231, `cached_box_scores` 1231, `planned_pages` 1231, `cached_pages` 4. Rerunning the same command refuses: "already exists; move it away or pass another --output".
- Command: `uv run nba-data acquisition dry-run-game-season reports/f8-041/NBA_2026_play-by-play.draft.json --output reports/f8-041/NBA_2026_play-by-play.dry-run.json`
- Result: `page_type` play_by_play, 1231 entries, 4 cache hits, 1227 to fetch, 7356 s minimum. No client created.
- Offline plan of every season 2015-2026 (drafts to a temp dir, then deleted): 14,442 pages, 20 already cached; per-season counts in `docs/validation/PLAY_BY_PLAY_ACQUISITION.md`.
- Command: `uv run nba-data validate play-by-play-cache reports/f8-041/NBA_2026_play-by-play.draft.json --output reports/f8-041/NBA_2026_play-by-play-check.json`
- Result: exit 1; 1,231 pages, 4 parsed (the cached pilot pages, no issue), 1,227 `not_cached`, 0 unusable.
- Offline scope check on the real cache (`verify_play_by_play_manifest_scope` called directly, never through the acquire command): the 2026 draft is accepted; a 2024 plan with `202410220BOS` appended passes manifest validation and is refused: "1 not selected (202410220BOS), 0 missing".
- Command: `uv run ruff check .` — All checks passed.
- Command: `uv run mypy src/nba_data` — no issues in 119 source files.
- Command: `uv run pytest` — 2082 passed, 314 skipped (after all three rounds of review fixes below).
- Offline, second round (drafts and reports in a temp dir): `validate play-by-play-cache` on every season's draft finds all 20 cached pilot pages in scope (2015: 3, 2020: 3, 2021: 2, 2024: 5, 2025: 3, 2026: 4) parsed with a team play in each quarter; 0 unusable, 0 unreadable. `dry-run-game-season` on the 2026 draft passes the scope check: 1,231 entries, 4 hits, 1,227 to fetch.
- Command: `uv run python scripts/validate_tasks.py` and `--all-worktrees` — passed.

No live request was made. Nothing was written to the cache.

## Review findings addressed (2026-11-29)

1. **High — a game of another season could pass the gate.** The season date
   windows overlap, so `202410220BOS` (2024-25) loaded in a 2023-24 manifest.
   `verify_play_by_play_manifest_scope` (`game_season_planning.py`) now
   requires the manifest's game ids to be exactly the season's Stage 2
   selection, made again from the cache, and every selected box score to be
   cached. `acquire-game-season` runs it on every play-by-play manifest before
   creating a client (exit 2). Box-score manifests are not given this check:
   their acquisition (F8-006) is finished, and the same window overlap applies
   to them.
2. **Medium — batch reports were overwritten.** `acquire-game-season` now
   refuses an `--output` that already exists, before creating a client, for
   every page type. Both runbooks number each batch (`-batch-<n>`) and give
   the confirmation run its own `-confirm.json`.
3. **Medium — a zero-fetch rerun counted unusable pages as complete.** New
   offline command `nba-data validate play-by-play-cache <manifest>`
   (`validation/play_by_play_cache.py`) parses every page from the cache and
   exits 1 on any page that is missing, has no `#pbp` table, no events, fewer
   than four periods, or a parser issue. It is step 7 of the runbook and a
   validation command and acceptance criterion of F8-042.
4. **Medium — the report dropped `Retry-After`.** The entry result and the
   season report now carry `retry_after_seconds`, from the client's
   `RateLimitExceededError`. The runbook and F8-042 wait at least that long.

Tests added: the scope check (exact plan accepted; next-season game, missing
game, uncached box score, and box-score manifest refused; CLI refuses the
widened manifest without creating a client and runs the exact one with zero
requests), no-clobber `--output` for both page types, `retry_after_seconds` on a
429 and its absence on a completed run, and the cache check (clean, no table,
empty table, missing page, wrong page type, CLI exit codes). One existing test,
the CLI batch test, now stubs the scope check, because its fixture manifest has
no cached season, and asserts that the check ran on every batch.

## Review findings addressed, second round (2026-11-29)

1. **Medium — a batch could fetch and then fail to save its report.**
   `acquire-game-season` now creates the `--output` file exclusively (`open
   "x"`) after validation and before the client, holding the
   `{"report_status": "reserved", "completed": false}` placeholder until the
   report replaces it (published atomically since the third round). A path that already exists, including one created after the
   first existence check, or one that cannot be created (its parent is a
   file), is refused with exit 2 and no client. A placeholder left behind
   marks a run that died before writing its report.
2. **Medium — the cache check passed partial pages and aborted on a corrupt
   file.** A page now needs a visitor or home play in each of quarters 1-4
   (`quarter_without_team_play`, with `quarters_without_team_play` listed); a
   bare "Start of 4th quarter" marker no longer counts. This replaces
   `fewer_than_regulation_periods`. A cache file that cannot be read (bad or
   truncated gzip, bad UTF-8) is reported as `unreadable` with
   `cache_file_unreadable` and a `detail`, and the scan continues, so the JSON
   report is always written. The trimmed fixture (periods 1, 4, 5 only) is now
   caught, and the clean-page tests use a synthetic four-quarter page.
3. **Medium — the confirmation step could fetch.** Step 6 of the runbook and
   F8-042 now confirm with a fresh offline `dry-run-game-season` to
   `-confirm.json` that must report `estimated_fetch_count: 0`, then the page
   check. The live command is never rerun to confirm.
4. **Low — dry run did not apply the scope check.** `dry-run-game-season` runs
   `verify_play_by_play_manifest_scope` on play-by-play manifests and refuses
   with exit 2, so the next season's opener is caught before approval.

Owner decisions recorded: the exact-selection check stays scoped to
play-by-play (all 12 historical box-score manifests matched the plans); the
CLI batch test keeps its stub. F8-042 now allows stopped batches whose reports
are kept and a later batch recovered, and applies the `retry_after_seconds`
wait to 429s only.

Tests added: output parent is a file; a report created after the first check
is never overwritten; the placeholder exists when the client is created and is
replaced by the report; a bare Q4 marker and a page missing Q4 plays are
unusable; corrupt and truncated gzip files are `unreadable` while the rest are
parsed; the CLI writes the report with an unreadable file; the dry run refuses
the widened manifest and accepts the exact one with zero fetches. The CLI
batch test now expects the stubbed scope check three times (dry run plus two
batches).

## Review findings addressed, third round (2026-11-29)

1. **High — seven planned games would fail the downstream load.** Verified
   offline: the twelve play-by-play plans (14,442 games) include all seven
   F8-018 quarantines (2017: 1, 2018: 3, 2023: 2, 2024: 1), whose box scores
   are cached but which have no `core.games` row. No code change here: the
   archive keeps all 14,442. `PLAY_BY_PLAY_ACQUISITION.md` (*Which games*) now
   states the guarantee as box-score cache coverage and lists the seven.
   F8-044's loader contract now treats them as one named constant of
   documented exceptions, reported and never failing `--require-complete`,
   while any other missing game still fails, and coverage is required for the
   other 14,435. F8-045 expects 14,435 loaded plus exactly those seven reported.
2. **Medium — an unreadable cache entry survives a normal rerun.** The handoff
   block stays. Runbook step 7 and F8-042 now give the recovery: restore the
   file and its `.meta.json` sidecar from a verified backup, or move both to a
   quarantine folder on the owner's approval naming the file, then refetch in a
   separately approved batch. A plain rerun counts the damaged file as a cache
   hit and never refetches it.
3. **Medium — a failed report write could erase the reservation marker.** The
   reservation is now written and closed at once. The finished report is
   written to a temporary file beside it, fsynced, and moved over the
   placeholder with `os.replace`. If that fails, the temporary file is removed,
   the placeholder stays readable, the full report is printed to stdout, and
   the command exits 1. Test: a simulated `ENOSPC` during publish, after the
   batch made requests, leaves exactly the readable placeholder and no temp
   file.

Owner decisions recorded: scope check stays play-by-play only; the batch test
keeps its stub and three-call assertion; F8-042 now also requires an explicit
disposition for every `unusable` page, which F8-045 checks against the load.

## Changes

- `game_season_manifest.py`: `play_by_play` is a third `SEASON_PAGE_TYPES` value
  (the pilot's `PAGE_TYPE_PLAY_BY_PLAY` constant). `_box_score_entry` became
  `_game_entry`, which checks the URL path against the page type
  (`/boxscores/<id>.html` or `/boxscores/pbp/<id>.html`) and applies the same
  game-id, marker-team, and season-window checks to both. One page type per
  manifest, the 1,400-URL ceiling, and the rate rules are unchanged.
- `game_season_planning.py`: `plan_game_play_by_play` (draft kind
  `play-by-play`, manifest id prefix `F8-041-`) reuses `select_season_games` and
  refuses, before writing anything, if any selected box score is not cached.
- `cli/main.py`: `nba-data acquisition plan-game-play-by-play` and
  `nba-data validate play-by-play-cache`. The dry-run and acquire commands
  gained the checks under both *Review findings addressed* sections.
- One existing test changed: `test_an_unsafe_manifest_is_refused` used
  `play_by_play` as its example of an unknown scope page type. The card makes
  that type valid, so the case now uses `shot_chart`. The unknown-type refusal
  is still tested; no other guard test was changed.
- New doc `docs/validation/PLAY_BY_PLAY_ACQUISITION.md`, linked from
  `GAME_DATASET_ACQUISITION.md`.

## Manual happy path

1. `uv run nba-data acquisition plan-game-play-by-play --season 2025 --output reports/f8-041/NBA_2025_play-by-play.draft.json`
2. Open the draft: `status: draft`, `approved_by_owner: false`, `scope.page_type: play_by_play`, 1,231 entries, each URL `https://www.basketball-reference.com/boxscores/pbp/<game_id>.html`.
3. `uv run nba-data acquisition dry-run-game-season reports/f8-041/NBA_2025_play-by-play.draft.json`

Expected result: the plan summary shows 1,231 selected games and 3 cached pages; the dry run reports 1,228 to fetch and makes no request.

## Manual sad path

1. Rerun step 1 above with the same `--output`: it refuses because the file already exists, and the file is unchanged.
2. `uv run nba-data acquisition acquire-game-season reports/f8-041/NBA_2025_play-by-play.draft.json` (no flags): refuses with "Refusing acquisition without --owner-approved and --execute-approved-manifest", exit 1.
3. `uv run nba-data acquisition plan-game-play-by-play --season 2027`: refuses with "not a Stage 2 season".

4. `uv run nba-data acquisition acquire-game-season reports/f8-041/NBA_2025_play-by-play.draft.json --owner-approved --execute-approved-manifest --output reports/f8-041/NBA_2026_play-by-play.dry-run.json` (that report already exists from validation): refuses with "already exists; give each batch its own --output", exit 2, and the file is unchanged. It is safe twice over: the existing output is refused before the manifest is read, and the manifest is a draft, which is refused before any client.
5. `uv run nba-data validate play-by-play-cache reports/f8-041/NBA_2025_play-by-play.draft.json`: exit 1, 3 parsed, 1,228 `not_cached`.

Expected result: every command refuses or fails; no request is made and nothing is written. Do not add both approval flags to an acquire command except in step 4, whose existing `--output` stops it first: otherwise that would start a live run, which belongs to F8-042.

## Known limitations

- The missing-box-score refusal is tested offline with a fixture cache. On the real cache every season's box scores are present, so it cannot be seen there.
- The scope check covers play-by-play manifests only; a box-score manifest is still bounded by the overlapping date window alone.
- The cache check's usability rules (a readable file, a `#pbp` table, at least one event, a team play in each regulation quarter) are structural; it does not reconcile the play-by-play score with the box score (F8-043).
