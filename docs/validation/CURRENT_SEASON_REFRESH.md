# Current-Season Refresh

One gated, bounded command refreshes the season in progress
(`CURRENT_SEASON_END_YEAR`, 2027): its schedule pages, its 30 team pages once,
and the box scores of games finished since the last refresh. Built in F8-013 and
commissioned in F8-046; every run needs the owner's direct instruction. A
backlog above 150 box scores has its own command, *Catch up a backlog* below.

## What a run fetches

A standing `current_season_refresh` manifest approves a **rule**, not a URL
list. One run, in this order, each phase planned from the snapshots the previous
phase just wrote:

| Phase | Pages | Written to |
|---|---|---|
| `season` | `/leagues/NBA_2027_games.html`, every run | `SnapshotCache` (`SCRAPER_SNAPSHOT_DIR`) |
| `month` | the months the latest season snapshot links: the month of `--as-of`, the next one, any earlier month whose latest snapshot shows a game dated before `--as-of` without a score, and any month never fetched | `SnapshotCache` |
| `team` | `/teams/<code>/2027.html` for the 30 teams the month snapshots list, only while a team has no snapshot | `SnapshotCache` |
| `box_score` | `/boxscores/<game_id>.html` of every game with a score in the latest month snapshots and no archived box score | `HtmlCache` (`SCRAPER_CACHE_DIR`) |

Ceilings per run: 20 schedule pages (season page included), 30 team pages, 150
box scores, 10 requests/minute. A phase whose plan is larger **stops the run**
(`plan_refused`); nothing is trimmed. A team count other than 30 also stops it.

`--as-of YYYY-MM-DD` is required and is the only date the rule uses: the
command never reads the clock. It must fall between 2026-08-01 and 2027-10-31.

A daily refresh is about 3 schedule pages and 10–15 box scores (~2 minutes at
six seconds a request); the first one also takes 7 month pages and 30 team
pages.

## Draft and approve the manifest (once per season)

1. Write the draft (offline; refuses to replace an existing file):

   ```bash
   uv run python -c "from datetime import UTC, datetime; from nba_data.scraping.current_season_manifest import write_draft_current_season_manifest as w; print(w(datetime.now(UTC)))"
   ```

   It lands at `reports/current-season/NBA_2027_current-season-refresh.draft.json`
   with the ceilings at their maximum, `status: draft` and
   `approved_by_owner: false`.

2. Review it offline:

   ```bash
   uv run nba-data acquisition dry-run-current-season reports/current-season/NBA_2027_current-season-refresh.draft.json --as-of 2026-11-07
   ```

3. The owner approves by copying it into `tasks/manifests/` with
   `status: approved`, `approved_by_owner: true`, a timezone-aware
   `approved_at`, and an `approval_basis`. Ceilings may be lowered, never raised.

The 2027 manifest is `tasks/manifests/F8-046-current-season-2027.json`.

The approval does not authorize a run. Each run needs both flags **and** the
owner's direct, current instruction (`AGENTS.md`, critical actions).

## One refresh

Offline plan first. The dry run shows the season page, the month and team pages
from the latest snapshots, and box scores only for scores already seen; the run
re-plans box scores from the month pages it fetches.

```bash
uv run nba-data acquisition dry-run-current-season tasks/manifests/<approved>.json --as-of YYYY-MM-DD
```

Then, on the owner's instruction:

```bash
uv run nba-data acquisition acquire-current-season tasks/manifests/<approved>.json --as-of YYYY-MM-DD --owner-approved --execute-approved-manifest --output reports/current-season/refresh-YYYY-MM-DD.json
```

`--max-fetches N` ends the run cleanly after N live requests.
It does not split a plan above a manifest ceiling. Every rerun fetches the
season and selected month pages again, so a budget spent entirely on those
pages cannot advance to team pages or box scores. Choose a budget larger than
that recurring schedule cost; check `completed` and `stopped_at_phase` in the
report even when the command exits 0.

Refusals, all before any request: either flag missing (exit 1, before the
manifest is read); a draft, another season, a ceiling above the maximum, the
placeholder `SCRAPER_USER_AGENT`, a pace above 10/minute or above the
manifest's, or a malformed `--as-of` (exit 2).

The two offline loads that follow a refresh (`backfill current-season-identity`
and `backfill current-season-games`) follow
[Every load: guard, lock, commits, ANALYZE, backup](OFFLINE_DATABASE_PREPARATION.md#every-load-guard-lock-commits-analyze-backup).

## The report

Like F8-004's, with a `phase` on every entry: `planned` per phase (`null` for a
phase the run did not reach), `fetched`, `live_request_count`, `completed`,
`stopped_reason` (`rate_limited`, `failed`, `plan_refused`, `max_fetches`),
`stopped_at_phase`, `stopped_at_url`, `retry_after_seconds` and
`error_details`. Exit code 1 on any stop except `max_fetches`.

## Resume

Rerun the same command. Box scores are cache-first, so the archived ones are not
requested again; team pages with a snapshot are skipped; schedule pages are
fetched again as new snapshots, which is the point of the rule.

- **429:** wait at least `retry_after_seconds`, then rerun on a new instruction.
- **`plan_refused`:** read `error_details`. A ceiling exceeded means the backlog
  of box scores is larger than one run allows; see *Catch up a backlog*.
- **`failed`:** fix the cause in `error_details`; a snapshot write killed half
  way is listed by `SnapshotCache.incomplete_writes` (ADR 0022).

## Page identity

Before a page is published, the run checks that it is the page requested:

- **Season, team and box score pages:** the canonical link matches the request.
- **Monthly pages:** the canonical link points to the season schedule and the
  active month link points to the requested month.
- **Schedule pages:** the page parses without issues and lists only dates inside
  the season window.
- **Team pages:** the identity loader can parse the team name from the heading.
- **Box scores:** the scorebox names the scheduled visitor and home team.

A page that fails is not written, and the run stops as `failed`. An earlier
snapshot stays usable. Checked offline on 2027-01-01 against pages already held:
1,209 archived box scores and the 30 team snapshots all pass.

Pages cached before this check existed are not rechecked by a run, because a
cached file is never requested again. To look for a bad one without changing
anything, run `backfill current-season-games` on a disposable database: it
parses every box score it loads and names the one it refuses. Then follow the
`unreadable` recovery in
[Play-by-play acquisition](PLAY_BY_PLAY_ACQUISITION.md#per-season-procedure),
step 7: restore the file from a verified backup, or move it with its sidecar
out of the cache on the owner's approval naming it. Never delete it.

## Catch up a backlog

When more than 150 scored games have no archived box score, the refresh stops
with `plan_refused`. The ceiling stays; the backlog is taken in explicit batches
instead. A batch lists its URLs, is approved on its own, and is at most 150
pages and 150 requests, retries included.

1. **Draft (offline).** The oldest missing games first, from the latest
   snapshots. Never replaces a file.

   ```powershell
   uv run nba-data acquisition plan-current-season-catch-up --output reports/current-season/catch-up-1.draft.json
   ```

2. **Review (offline).** Every game must still be scored on the latest
   schedule. `planned_fetches` is the number of requests to expect.

   ```powershell
   uv run nba-data acquisition dry-run-current-season-catch-up reports/current-season/catch-up-1.draft.json
   ```

3. **Approve (owner).** Copy it into `tasks/manifests/` with `status: approved`,
   `approved_by_owner: true`, `approved_at` with a timezone and
   `approval_basis`. Change nothing else.

4. **Acquire (live, on the owner's instruction naming the batch).**

   ```powershell
   uv run nba-data acquisition acquire-current-season-catch-up tasks/manifests/<batch>.json --owner-approved --execute-approved-manifest --output reports/current-season/catch-up-1.json
   ```

   Live runs claim the report path before the first request. Both live and
   dry runs require a fresh output path.
   Any failure, and the first 429, ends the batch with exit 1; a spent request
   budget ends it with exit 0. Rerunning the same batch skips what is archived.

5. **Repeat** from step 1 until the draft is refused with "Every scored game has
   an archived box score". Drafting after each batch picks up games scored
   meanwhile, so do not approve several drafts of the same snapshot unless they
   are disjoint.

`coverage` in the report counts scored games, archived and missing, before and
after the batch. `null` means the coverage could not be read, never zero.

## Daily procedure

One pass, in this order. Steps 2 and 7 need the owner's instruction for that day.

| Step | Command | Expect |
|---|---|---|
| 1. Plan | `acquisition dry-run-current-season <manifest> --as-of <date>` | No refusal |
| 2. Acquire | `acquisition acquire-current-season <manifest> --as-of <date> --owner-approved --execute-approved-manifest --output reports/current-season/refresh-<date>.json` | `completed: true` |
| 3. Rehearse | Steps 4–6 with `DATABASE_URL` set to a restored `nba_test_*` copy; only after a code change or a failed day | The same results |
| 4. Identity | `backfill current-season-identity --season 2027 --execute-approved-current-season-load` | 30 team-seasons |
| 5. Games | `backfill current-season-games --season 2027 --as-of <date> --execute-approved-current-season-load --output reports/current-season/games-<date>.json` | No conflict, no quarantine, no missing box score. Warnings such as `minutes_differ` are small source errors and need no action |
| 6. Validate | `validate play-by-play`, and `/api/v1/health/ready` answers 200 | See below |
| 7. Back up | `uv run python scripts/backup_database.py create --database nba --destination D:/nba-backups` | `Verified backup:` |

Every command except the last starts with `uv run nba-data`. Rerunning steps 4
and 5 on the same snapshots writes nothing. If a step fails, stop there: each
load is one transaction or keeps only whole games, so the database stays
consistent and the day is rerun from the failed step.

**Play-by-play is not part of the daily refresh.** It comes from an export of the
ESPN archive ([Play-by-play archive](PLAY_BY_PLAY_ARCHIVE.md)). Games of the
season in progress without a feed are counted by `validate play-by-play` and are
not an error.

## Known limitations

- Postponed rows without a score keep their month refetched on every run until
  the page drops or scores them.
