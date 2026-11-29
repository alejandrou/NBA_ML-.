---
id: F8-042
title: Acquire the play-by-play pages
track: data
areas:
  - scraping
  - data-quality
  - documentation
priority: 98
depends_on:
  - F8-041
read:
  - docs/validation/PLAY_BY_PLAY_ACQUISITION.md
  - docs/validation/GAME_DATASET_ACQUISITION.md
validation:
  - uv run nba-data acquisition plan-game-play-by-play --season 2026 --output reports/f8-042/NBA_2026_play-by-play.draft.json
  - uv run nba-data acquisition dry-run-game-season tasks/manifests/F8-042-NBA_2026-play-by-play-<date>.json --output reports/f8-042/NBA_2026_play-by-play.dry-run.json
  - uv run nba-data acquisition acquire-game-season tasks/manifests/F8-042-NBA_2026-play-by-play-<date>.json --owner-approved --execute-approved-manifest --max-fetches 550 --output reports/f8-042/NBA_2026_play-by-play-batch-<n>.json
  - uv run nba-data acquisition dry-run-game-season tasks/manifests/F8-042-NBA_2026-play-by-play-<date>.json --output reports/f8-042/NBA_2026_play-by-play-confirm.json
  - uv run nba-data validate play-by-play-cache tasks/manifests/F8-042-NBA_2026-play-by-play-<date>.json --output reports/f8-042/NBA_2026_play-by-play-check.json
  - uv run python scripts/validate_tasks.py
critical_actions:
  - Approving each season's play-by-play manifest — the owner's decision, recorded in the manifest.
  - Every live acquisition batch (about 1,200 pages and 2 hours per season; about 14,440 pages and 25 hours for the 12 seasons) — the owner's direct instruction naming the batch.
---

# Goal

Cache the Basketball Reference play-by-play page of every game Stage 2 selected
from 2014-15 to 2025-26, through F8-041's gate, and record what was fetched.

# Evidence and current state

- F8-041 adds play-by-play to the per-season manifest and the procedure in
  `docs/validation/PLAY_BY_PLAY_ACQUISITION.md`.
- 30 pilot pages are already cached; cached pages are skipped.
- F8-006 ran the same gate at 6.29 s per page with no 429.

# Human decisions or resources

- [x] **Seasons and order** (owner, 2026-11-16): 2026 down to 2015, one season
      per batch.
- [x] **Each batch** runs only on the owner's instruction naming it; the agent
      prepares the draft, the owner approves it into `tasks/manifests/`.

# Acceptance criteria

- For each season 2015–2026: an approved manifest in `tasks/manifests/`, a dry
  run, one acquisition report per batch (`batch-<n>`, never overwritten), an
  offline confirmation dry run (`-confirm.json`) reporting
  `estimated_fetch_count: 0`, and an offline `validate play-by-play-cache`
  report over every page of the manifest. The confirmation never reruns the
  live command.
- A batch that stopped on a failure is allowed when its report is kept and a
  later batch recovered the pages: the season's record lists every stopped
  batch and its `stopped_reason`. A report left as `"report_status":
  "reserved"` is recorded as a run that died before writing it.
- A failure stops the batch; it resumes from the cache only on a new
  instruction. After a 429, the next batch also waits at least the report's
  `retry_after_seconds`; other failures carry no wait and are investigated
  first.
- `PLAY_BY_PLAY_ACQUISITION.md` records, per season: pages planned, fetched,
  already cached, duration, bytes, and the cache check's problem pages by issue
  code (counted, not fixed here). A season is not handed off while its check
  lists a page as `not_cached` or `unreadable`.
- Every `unusable` page has an explicit disposition in the season's record
  (game id, issue codes, what the loader should expect), so F8-044/F8-045 have
  a stated expectation for it.
- An `unreadable` page is recovered only as `PLAY_BY_PLAY_ACQUISITION.md` step 7
  describes: restored from a verified backup, or its file and `.meta.json`
  sidecar moved to a quarantine folder on the owner's approval naming the file,
  then fetched again in a separately approved batch. A plain rerun does not
  recover it.
- The seven F8-018 quarantined games (no `core.games` row, box score cached)
  are acquired like the rest; the record names them as the loader's documented
  exceptions.

# Scope

Running the commands, the manifests, and the acquisition record.

# Out of scope

Code changes (a defect found here goes to a new card). Parsing for the database,
lineups, schema, loading.

# Impact

- About 14,440 new cache files, about 0.7 GB (0.4 GB measured-rate estimate for
  the seven newest seasons).

# Cross-track impact

- None.

# Implementation notes

- The slot stays taken while batches run; batches may span several days.
- The validation commands show season 2026; repeat them for 2025 down to 2015,
  one season per batch series. Replace `<date>` with each manifest's approval
  date and `<n>` with the batch number; the offline confirmation dry run
  writes `-confirm.json` (`PLAY_BY_PLAY_ACQUISITION.md`, steps 5-7).

# Durable knowledge updates

- `docs/validation/PLAY_BY_PLAY_ACQUISITION.md` — per-season results.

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
