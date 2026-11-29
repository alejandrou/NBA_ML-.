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
  - uv run nba-data acquisition acquire-game-season tasks/manifests/F8-042-NBA_2026-play-by-play-<date>.json --owner-approved --execute-approved-manifest --output reports/f8-042/NBA_2026_play-by-play.acquire.json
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
  run, an acquisition report with no failure, and a rerun dry run showing zero
  pages to fetch.
- A 429 or failure stops the batch; it resumes from the cache only on a new
  instruction, after `Retry-After`.
- `PLAY_BY_PLAY_ACQUISITION.md` records, per season: pages planned, fetched,
  already cached, duration, bytes, and any page with a parser issue (counted,
  not fixed here).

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
- The validation commands show season 2026; repeat the same three for 2025 down
  to 2015, one season per batch. Replace `<date>` with each manifest's approval
  date.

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
