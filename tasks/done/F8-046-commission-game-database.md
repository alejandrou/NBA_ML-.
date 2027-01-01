---
id: F8-046
title: Commission the game database and current-season refresh
track: shared
areas:
  - database-schema
  - data-quality
  - scraping
  - api
  - testing
  - documentation
priority: 100
depends_on:
  - F8-014
  - F8-018
  - F8-024
  - F8-041
read:
  - docs/validation/PLAY_BY_PLAY_ARCHIVE.md
  - docs/validation/PLAY_BY_PLAY_ACQUISITION.md
  - docs/validation/GAME_DATASET_ACQUISITION.md
  - docs/validation/CURRENT_SEASON_REFRESH.md
  - docs/validation/MIGRATION_HEAD_HANDOVER.md
  - docs/domain/BUSINESS_RULES.md
validation:
  - uv run ruff check .
  - uv run mypy src/nba_data
  - uv run pytest
  - uv run python scripts/validate_postgres_local.py
  - uv run python scripts/validate_tasks.py
  - uv run python scripts/validate_tasks.py --all-worktrees
critical_actions:
  - Back up nba off disk, rehearse a restore, and deploy from merged origin/main.
  - Acquire only on the owner's manifest and instruction for that run.
---

# Goal

Finish the historical event import, bring the current season up to date, prove recovery,
and leave the owner one repeatable daily workflow and one database readiness assessment.
Keep the existing Basketball Reference identities and official scores authoritative.

# Evidence and current state

The v5 rehearsal on a fresh restore passed the structural audit twice and the
lineup gate. The second pass left all 14,435 feeds unchanged.
The release steps below still need the owner's instructions.

## Readiness

| Area | Verdict | Evidence |
|---|---|---|
| Official data, 2000–2026 | **Ready** | On the upgraded copy, `validate official-stats` and `validate offline-database` pass with no issue |
| Historical events, 2014–15 to 2025–26 | **Loaded in `nba`** | v5 loaded 14,435 of 14,435 games in the rehearsal. Both audits passed. The second load wrote zero rows |
| Lineups, per game | **Filtered use** | v5 reconciled 12,907 games. Require a current reconciled feed and report the 1,528 exclusions |
| Impact features on all games | **Gate passes** | 5,423 of 306,773 published lines failed (1.768 % against a 2 % limit). 0.98 % from 2019–20 on, but 2.83 % in the five seasons before |
| Season in progress | **Loaded in `nba`** | 497 final games to 2026-12-30, nothing refused; 396 of them have play-by-play |
| Daily refresh | **Ready** | Rehearsed: 30 team-seasons, 1,231 games (497 final), zero writes on repeat |

Rules, per-season results and limits:
[Play-by-play archive](../../docs/validation/PLAY_BY_PLAY_ARCHIVE.md).

## What the review of the earlier draft changed

| Found | Result |
|---|---|
| Substitutions between periods were read as entries into play | Reconciled games went from 4,812 to 12,712 |
| A foul or basket after a completed change, on the same clock, was credited to the players before it | v5 credits the five on the floor at that play. Failures went from 6,251 to 5,423 |
| Half-logged substitutions stored the leaving player as "entering" | Roles corrected |
| Points: signed margins and values up to 220 stored as scores | `points` is 0–3; the source's value is kept apart |
| Contradicted games were left out of the 2 % gate | Every published line now counts (306,773 instead of 123,036) |
| Actor matching was too strict or ambiguous | Unresolved rows went from 4,563 to 2,325 |
| The source's own values were not stored | Kept in `source_*` columns |
| A driver error or a full disk could lose the load report | Reported per season; a live batch claims its report file before any request |
| Lock tests failed while another database was loading | They now look only at their own database |

## Databases and recovery copies

| Location | State |
|---|---|
| `nba_postgres` / `nba` | Released 2027-01-01: `0014`, 14,939 final games, 14,838 event feeds, 3,279 MB |
| `nba_postgres` / `nba_test_f8046_v5_20270101` | v5 rehearsal, `0014`, 3,251 MB: 12 historical seasons with the seven formerly refused games, and 2026–27 to 2026-12-30. The evidence for this card |
| `nba_espn_archive_20261219` / `espn_archive` | Source archive, read-only use. The dump's SHA-256 was recomputed and matches |
| `D:\nba-backups\nba-20261231T202757Z-58766774` | Pre-change backup; verified again and restored on 2027-01-01 |

The copies of the v1–v4 rehearsals (`nba_test_f8046_20261231`, `nba_test_f8046_20270101`,
`nba_test_f8046_v4_20270101_142955`) were dropped on the owner's instruction on 2027-01-01.

Keep both dumps, the Docker volumes, the cached pages and `reports/f8-046/`. Never restore
the ESPN dump over `nba`.

# Human decisions or resources

- [x] The owner authorized the fresh, disposable v4 archive rehearsal and repeat load on 2027-01-01.
- [x] The owner requested one consolidated task, a branch, preservation of existing data, a backup and a final assessment of readiness for daily maintenance.
- [x] The owner approved the 2027 standing manifest and one refresh as of 2026-12-31. That run was used.
- [x] The owner instructed on 2027-01-01 to review the draft and finish the development.
- [x] **Commit, push and open the PR** (owner, 2027-01-01).
- [x] **Merge** (PR #79, `0a93c80`, 2027-01-01).
- [x] **Upgrade and load `nba`** (owner, 2027-01-01), with the seven older games. Evidence: [the handover](../../docs/validation/MIGRATION_HEAD_HANDOVER.md).
- [x] **Acquire the four catch-up batches** (owner, 2027-01-01, in two instructions): 497 requests, 497 pages, no failure.
- [x] **Small source errors load with a warning** (owner, 2027-01-01): a final score or a player counter off by up to 2, or a team's minutes by up to 2 minutes. `BUSINESS_RULES.md`, *Loading finished games*. First case: `202610280CHI`, 6 seconds short.
- [x] **Shared-clock points** (owner, 2027-01-01): asked for the best approach after a proposal to credit some free throws to the changed lineup. Adopted as one rule for all seasons, chosen on evidence that uses no plus-minus. The 2 % limit and its denominator did not change.

# Acceptance criteria

- [x] Preserve every source table and verify its manifest counts. Restore the pre-change database separately.
- [x] Apply portable lineage and the public player key constraint after checking every existing row (on the copy; `nba` is the owner's step).
- [x] Load source-versioned feeds, events, participants and period lineups for eligible core games. Keep unresolved actor ids and original source fields, measure score, period and plus-minus discrepancies, and prove a no-op rerun. Document the seven excluded core identities.
- [x] Rehearse v5 on a fresh restore. Record the structural audit, gate and rerun counts. Refresh the downstream feature cards with those figures.
- [x] Validate mutable team pages and immutable box scores before publishing them. Provide bounded catch-up with reviewed manifests, then run both guarded offline loaders. Verify rerun behavior. The catch-up acquired its first 497 pages on 2027-01-01.
- [x] Audit official stats, identity, game scope, database and API readiness, backups, freshness and the procedure for daily updates. Preserve published game totals and existing source data.

# Scope

The working tree consolidates eight cards. Their original specifications are available
with `git show 140d95b:tasks/<folder>/<original-filename>`.

| Former cards | Responsibility retained here |
|---|---|
| F8-042, F8-043, F8-044, F8-045 | Use the local archive for historical events, resolve actors, reconstruct lineups, version feeds, load and verify |
| F8-008, F8-020, F8-021 | Bootstrap 2027, guard page identity, catch up in explicit batches and document the daily refresh |
| F8-025 | Require public player keys and adapt the API queries, tests and acquisition selection together |

Out of scope: predictive models, derived player metrics, forecasts, web pages, API routes
for events, and a repeatable play-by-play source for the season in progress.

# Cross-track impact

- The public player identifier is mandatory from revision `0014`. This card includes the API readers and fixtures, so no app card has to adapt. Recorded in `tasks/CROSS_TRACK.md`.

# Implementation notes

## Release, in order

Done on 2027-01-01, every step including 5. The v5 rehearsal is recorded below.

1. Commit, push and merge. Until `nba` is upgraded, the API answers 503 from merged code.
2. Stop writers and the API. Take and verify a fresh backup.
3. Preflight `0013` and `0014`, then `uv run alembic upgrade head`, following
   [the handover](../../docs/validation/MIGRATION_HEAD_HANDOVER.md).
4. Load 2026–27: steps 4 and 5 of the daily procedure in
   [the refresh guide](../../docs/validation/CURRENT_SEASON_REFRESH.md#daily-procedure),
   with `--as-of 2026-12-31`. The box scores are archived, so this makes no request.
5. Optional: `backfill games` for 2017, 2018, 2023 and 2024 adds the seven games
   the old limits refused. About 12 minutes.
6. Load the events of 2015 to 2027 and audit them, following
   [the archive guide](../../docs/validation/PLAY_BY_PLAY_ARCHIVE.md#load-or-reload).
   About 15 minutes; `nba` grows to about 3.3 GB. After step 5, never before it:
   the audit reports a stored game without a feed.
7. Back up again. From then on, run the daily procedure.

## Catch-up batches

Acquired on 2027-01-01 at 10 requests a minute. No rate limit, failed download or
wrong page. Each manifest is `tasks/manifests/F8-046-NBA_2027-box-scores-batch-<n>-20270101.json`
and each report `reports/current-season/catch-up-batch-<n>-20270101.json`.

| Batch | First game | Last game | Requests | Archived |
|---|---|---|---:|---:|
| 1 | 202610200DET | 202611090DET | 150 | 150 |
| 2 | 202611090GSW | 202611300DET | 150 | 150 |
| 3 | 202611300HOU | 202612230PHI | 150 | 150 |
| 4 | 202612230PHO | 202612300UTA | 47 | 47 |

`plan-current-season-catch-up` now answers "Every scored game has an archived box score"
for the schedule of 2026-12-31.

# Durable knowledge updates

- `docs/validation/PLAY_BY_PLAY_ARCHIVE.md` — new: source, rules, results, limits, loading.
- `docs/validation/CURRENT_SEASON_REFRESH.md` — page identity, catch-up, daily procedure.
- `docs/validation/MIGRATION_HEAD_HANDOVER.md` — `0013` and `0014` pending together.
- `docs/decisions/0020-…md` — second amendment: events come from the archive.
- `docs/domain/BUSINESS_RULES.md`, `docs/architecture/IMPACT_MAP.md`, `docs/ml/PREDICTOR_PLAN.md`, `docs/validation/PLAY_BY_PLAY_ACQUISITION.md`, `docs/validation/OFFLINE_DATABASE_PREPARATION.md`.

# Review evidence

## Branch review

- The v3 adapter credited missing points to the closing lineup based on the final total alone.
  Since v4 they need clock evidence, and any residual score difference is flagged.
- v5 dates each point by the play that earned it. The evidence, the alternatives turned down
  and the seasons that get worse are in the archive guide.
- Feed identity now includes both team-season ids. A changed link rebuilds
  the stored period lineups.
- The audit checks missing starting fives on otherwise valid feeds and the
  comparison count for each published box. Structural defects block the gate.
- The refresh checks the season canonical and selected month, and uses the
  identity loader's team parser. All 38 latest local snapshots passed offline.
- Batch reports retain request counts after a snapshot read failure. Dry-run
  reports refuse an existing path, including the input manifest.

## Automated validation

Branch review used offline dependencies and local test databases.

| Check | Result |
|---|---|
| Unit tests, eight parallel shards, after the looser limits | 2,229 passed, 0 failed |
| `uv run ruff check .` | Passed |
| `uv run mypy src/nba_data` | Passed, 125 files |
| `uv run python scripts/validate_postgres_local.py` | 339 passed, including upgrade, downgrade, schema check, the new feed version and audit cases |
| `uv run python scripts/validate_tasks.py`, with and without `--all-worktrees` | Passed |
| Catch-up dry runs on the four local drafts | 150 + 150 + 150 + 47 distinct games in order, 0 live requests |

## Fresh v5 rehearsal on `nba_test_f8046_v5_20270101`

On 2027-01-01 the CLI read the same local archive read-only. The target was restored from
the 2026-12-31 backup, whose dump matched its manifest hash.

| Step | Observed |
|---|---|
| Fresh restore | Revision `0012`, 14,435 games |
| Upgrade to `0014`, `alembic check` | Schema matches the models |
| Offline replay of v4 before any change | Same status and counts as the stored v4 feed in 14,435 of 14,435 games |
| First CLI load, seasons ending 2015–2026 | 865 s. 14,435 added. 6,738,923 events, 8,249,740 participants, 585,150 period starters |
| Structural audit | Exit 0, 0 problems |
| Status | 12,907 reconciled, 1,051 mismatches, 468 contradicted, 9 unverified |
| Lineup gate | All 306,773 lines compared, 5,423 failures (1.768 %). **Passed** |
| Against v4 | 2,152 lines fixed, 1,324 broken. 563 games gained `reconciled`, 368 lost it |
| Same CLI load again | 203 s. 14,435 unchanged. Identical write counters and feed digest |
| Second audit | Exit 0, equal to the first |
| Offline replay of v5 against the stored feeds | Equal in 14,435 of 14,435 games |

Reports: `reports/f8-046/rehearsal-v5-20270101-*.json`.

With the looser limits and the acquired box scores, on the same copy:

| Step | Observed |
|---|---|
| `backfill games`, 2017, 2018, 2023, 2024 | The seven refused games load with a warning; the other 4,914 are unchanged |
| `backfill current-season-games`, as of 2026-12-31 | 497 final, 734 scheduled, 0 refused, 0 missing. Repeat: no change |
| Events of those seven games and of 2026–27 | 7 and 396 feeds added |
| Structural audit | Exit 0, 0 problems |
| Lineup gate | 5,607 of 315,654 lines fail (1.776 %). **Passed** |
| `/api/v1/health/ready` | 200 |

## Earlier v4 rehearsal on `nba_test_f8046_v4_20270101_142955`

Backup verified over 33,124 assets. Preflight passed: 51 refusal counts, 82,027 lineage
pairs, 0 missing player ids. 14,435 games loaded in 799.9 s and rerun unchanged in 264.6 s.
12,712 reconciled; 6,251 lines failed (2.038 %). `validate official-stats` and
`validate offline-database` passed.

## Earlier v3 rehearsal on `nba_test_f8046_20270101`

| Step | Observed |
|---|---|
| Restore of the off-disk backup | `0012`, 14,435 games, 474,309 player lines |
| Preflight `0013`, `0014` | Passed: 51 counts, 82,027 pairs, 0 players without an id |
| `alembic upgrade head`, `alembic check` | 15 seconds; no difference from the models |
| Load of twelve seasons through the CLI | 12 min 21 s: 14,435 games, 6,738,923 events |
| Same command again | 0 added, no row touched, 4 min 15 s |
| Load killed half way | Nothing visible, lock released; the next run completed the season |
| One corrected game | 1 added, 1,229 unchanged |
| `validate play-by-play` | Exit 0, no problem; gate reported as not passed |
| 2027 identity and games, twice | 30 team-seasons, 1,231 scheduled games; second run writes nothing |
| API on the copy | `/health/ready` 200; players, seasons and teams answer |

## Manual happy path

PowerShell, from this folder. Everything is offline and uses the disposable copy.

1. `$env:DATABASE_URL = "postgresql+psycopg://nba:nba@127.0.0.1:5432/nba_test_f8046_v5_20270101"`
2. `uv run nba-data validate play-by-play --output reports/f8-046/my-audit.json`
3. `uv run nba-data acquisition dry-run-current-season-catch-up reports/f8-046/batch-1.draft.json`
4. `uv run nba-data serve`, then open `http://127.0.0.1:8000/api/v1/health/ready`

Expected result: step 2 exits 0 with `passed: true`, `impact_gate.passed: true` and
`impact_gate.failing_share: 0.01776`. Step 3 reports 0 planned fetches and 0 live requests.
Step 4 answers `{"status":"ready"}`.

## Manual sad path

1. `uv run nba-data acquisition acquire-current-season-catch-up reports/f8-046/batch-1.draft.json` (no approval flags)
2. `uv run nba-data acquisition acquire-current-season-catch-up reports/f8-046/batch-1.draft.json --owner-approved --execute-approved-manifest` (still a draft)
3. `$env:DATABASE_URL = "postgresql+psycopg://nba:nba@127.0.0.1:5432/nba"`, then `uv run nba-data backfill play-by-play --season 2026 --source-container nba_espn_archive_20261219 --archive-sha256 063315fd3cd27c3e3dbfdaa19b1e6788773188a4091722ef2386e1c4ae7b5b0b --execute-approved-play-by-play-backfill`

Expected result: 1 exits 1 and 2 exits 2, both before any request. 3 exited 1 without
connecting while this code was unmerged. Since the merge it runs: do not repeat it as a test.

Afterwards run `Remove-Item Env:DATABASE_URL`.

## Known limitations

- The lineup gate passes overall, not in every season: 2014–15, 2015–16, 2017–18 and 2018–19 are above 2 % on their own.
- In 32 games of 2015–16, missing points are dated to the wrong quarter. Official quarter scores could correct them.
- Eight games filled from NBA Stats stay contradicted; some of their events are filed under the wrong period.
- In 754 games event totals disagree with the official score. They fall short in 731 (654 in 2015–16) and exceed it in 23.
- 2026–27 events stop on 2026-12-16. Later games need a new export.
- The load records the archive's SHA-256 as given; it does not compute it.
