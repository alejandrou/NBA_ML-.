# Play-by-Play Acquisition

How to plan, approve, batch, and resume the acquisition of Basketball Reference
play-by-play pages (`/boxscores/pbp/<game_id>.html`) for 2014-15 to 2025-26. The
tooling is F8-041.

> **Not in use since 2027-01-01.** Historical events come from a local archive
> instead ([Play-by-play archive](PLAY_BY_PLAY_ARCHIVE.md); ADR 0020, second
> amendment). This route stays built and tested as the alternative. Running it
> would need a new owner decision, and its pages have no loader. Paths below that
> say `F8-042` name the card that would have run it.

Play-by-play reuses the Stage 2 season gate (`GAME_DATASET_ACQUISITION.md`)
unchanged: `play_by_play` is a third page type of the season manifest, next to
`league_schedule` and `box_score`. `dry-run-game-season` and
`acquire-game-season` run it with no new flag, and with the same approval
flags, pace, ceiling, cache, 429, redirect, and resume rules.

Every live run needs the owner's direct instruction naming it. A manifest's
approval records what may be fetched; it never authorizes a run by itself.

## Which games

Exactly the games whose box scores Stage 2 selected: `plan-game-play-by-play`
selects them with the same rule and the same reviewed per-season counts as
`plan-game-box-scores` (`GAME_DATASET_ACQUISITION.md`, *Which games are
selected*). It refuses, writing nothing, while any selected game's box score is
not cached. The guarantee is **box-score cache coverage**: every planned game
has its box score in the cache. It is not `core.games` coverage.

Seven planned games have a cached box score but no `core.games` row: F8-018
quarantined them as source errors (`GAME_DATASET_ACQUISITION.md`,
*Quarantines — source errors*): `201703250LAC` (2016-17); `201711110UTA`,
`201711240DEN`, `201712040NOP` (2017-18); `202212250DEN`, `202303020GSW`
(2022-23); `202311210PHI` (2023-24). Their play-by-play is acquired with the
rest, so the cache would hold all 14,442 pages. A loader would report these seven
as documented exceptions and require the other 14,435 in `core.games`.

`dry-run-game-season` and `acquire-game-season` repeat both checks on a
play-by-play manifest, the dry run before it reports and the acquisition before
it creates a client: the manifest's game ids must be exactly the season's
selection, made again from the cache, and every selected box score must be
cached. The manifest's own date check cannot do this alone, because the date
windows of consecutive seasons overlap: 2024-25's opener, `202410220BOS`, is
inside the 2023-24 window.

## The approval unit

One manifest is one season of play-by-play pages, at most 1,400 URLs. Seasons
run newest first, one manifest and one batch series per season. 2026-27 is out.

Expected counts, from the cache on 2026-11-29 (F8-041). The pages already
cached are the F8-001 pilot's; the time assumes F8-006's 6.29 s per page.

| Season | End year | Pages | Already cached | To fetch | Time |
|---|---:|---:|---:|---:|---:|
| 2025-26 | 2026 | 1,231 | 4 | 1,227 | 2.1 h |
| 2024-25 | 2025 | 1,231 | 3 | 1,228 | 2.1 h |
| 2023-24 | 2024 | 1,231 | 5 | 1,226 | 2.1 h |
| 2022-23 | 2023 | 1,230 | 0 | 1,230 | 2.1 h |
| 2021-22 | 2022 | 1,230 | 0 | 1,230 | 2.1 h |
| 2020-21 | 2021 | 1,080 | 2 | 1,078 | 1.9 h |
| 2019-20 | 2020 | 1,059 | 3 | 1,056 | 1.8 h |
| 2018-19 | 2019 | 1,230 | 0 | 1,230 | 2.1 h |
| 2017-18 | 2018 | 1,230 | 0 | 1,230 | 2.1 h |
| 2016-17 | 2017 | 1,230 | 0 | 1,230 | 2.1 h |
| 2015-16 | 2016 | 1,230 | 0 | 1,230 | 2.1 h |
| 2014-15 | 2015 | 1,230 | 3 | 1,227 | 2.1 h |
| **Total** | | **14,442** | **20** | **14,422** | **25.2 h** |

A plan whose page count differs from this table is a finding to investigate,
not a draft to approve.

## Per-season procedure

For each season, newest first (`<season>` is the end year, e.g. `2026`):

1. **Plan (offline).** Reads the cache only; never overwrites a file.

   ```powershell
   uv run nba-data acquisition plan-game-play-by-play --season <season> --output reports/f8-042/NBA_<season>_play-by-play.draft.json
   ```

   Without `--output` the draft goes to
   `reports/game-season/NBA_<season>_play-by-play.draft.json`. The draft
   carries `status: draft`, `approved_by_owner: false`, `scope.page_type:
   play_by_play`, and one entry per selected game.

2. **Review.** Check `selected_games` and `planned_pages` against the table,
   `cached_box_scores` equals `selected_games`, and spot-check entries: each URL
   is `https://www.basketball-reference.com/boxscores/pbp/<game_id>.html` and
   its reason names the matchup.

3. **Approve (owner).** Copy the draft to
   `tasks/manifests/F8-042-NBA_<season>-play-by-play-<yyyymmdd>.json` and set:

   ```json
   "manifest_id": "F8-042-NBA_<season>-play-by-play-<yyyymmdd>",
   "status": "approved",
   "approved_by_owner": true,
   "approved_at": "<ISO-8601 timestamp with a timezone>",
   "approval_basis": "<who approved what, and when>"
   ```

   Nothing else changes.

4. **Dry run (offline).**

   ```powershell
   uv run nba-data acquisition dry-run-game-season tasks/manifests/F8-042-NBA_<season>-play-by-play-<yyyymmdd>.json --output reports/f8-042/NBA_<season>_play-by-play.dry-run.json
   ```

   `estimated_fetch_count` should match the table's *To fetch*. A manifest that
   is not exactly the season's selection, or whose selected box scores are not
   all cached, is refused here with exit 2, before anyone schedules a batch.

5. **Acquire (live, on the owner's instruction naming the run).** With a real
   contact in `SCRAPER_USER_AGENT`, batch `<n>` = 1, 2, 3, ...:

   ```powershell
   uv run nba-data acquisition acquire-game-season tasks/manifests/F8-042-NBA_<season>-play-by-play-<yyyymmdd>.json --owner-approved --execute-approved-manifest --max-fetches 550 --output reports/f8-042/NBA_<season>_play-by-play-batch-<n>.json
   ```

   - Without both flags the command refuses before reading the manifest. A
     draft, a faster pace than the manifest approves, more than 10
     requests/minute, a manifest that is not exactly the season's selection,
     or an uncached selected box score are refused before any client is
     created.
   - `--output` never overwrites: the report file is created exclusively
     before any client is created, so an existing path, or one that cannot be
     created, is refused with no request made. Each batch gets the next `<n>`,
     so every batch's requests, timings, and failures are kept. A report that
     still reads `"report_status": "reserved"` belongs to a run that died
     before writing it.
   - `--max-fetches 550` is about an hour; the run stops cleanly with
     `stopped_reason: max_fetches`, exit 0. Run the next batch with the next
     `<n>`: cached pages cost nothing.
   - A 429 or any other failure stops at once with a partial report and exit 1.
     After a 429 the report's `retry_after_seconds` is the wait the server
     asked for; the next batch waits at least that long, and runs only on a
     new instruction. Redirects are refused.

6. **Confirm (offline).** Never rerun the live command to confirm: a missing
   page would be fetched. Run a fresh dry run instead:

   ```powershell
   uv run nba-data acquisition dry-run-game-season tasks/manifests/F8-042-NBA_<season>-play-by-play-<yyyymmdd>.json --output reports/f8-042/NBA_<season>_play-by-play-confirm.json
   ```

   It must report `estimated_fetch_count: 0` and `cache_hits` equal to
   `total_entries`. Otherwise the season is not done: the missing pages need a
   new batch, on a new instruction.

7. **Check the pages (offline).** A cache hit only means a file exists, so the
   confirmation passes even for a cached page with no play-by-play in it. Parse
   every page:

   ```powershell
   uv run nba-data validate play-by-play-cache tasks/manifests/F8-042-NBA_<season>-play-by-play-<yyyymmdd>.json --output reports/f8-042/NBA_<season>_play-by-play-check.json
   ```

   It exits 0 only when every page is cached, readable, and parses with no
   issue, at least one event, and a visitor or home play in each of the four
   quarters. A period marker alone does not count: a page holding only "Start
   of 4th quarter" fails. Otherwise it exits 1 and lists each problem page
   with its status (`not_cached`, `unreadable`, `unusable`), its issue codes
   (`cache_file_unreadable`, `play_by_play_table_missing`, `no_events`,
   `quarter_without_team_play`, or a parser issue), and the quarters with no
   team play. An unreadable file, such as a corrupt gzip, is reported for its
   game and the scan goes on, so the report always covers the whole season.
   Record the counts in the season's record; the pages are not fixed here.

   - **`unusable`** pages do not block the handoff, but each one gets an
     explicit disposition in the season's record: its game id, issue codes,
     and what the loader should expect (for example "kept as cached; the
     loader reports it unreconciled"). The loader is never left to discover
     one.
   - **`unreadable`** pages block the handoff, and a normal rerun does not fix
     them. The damaged file still exists, so the dry run counts it as a cache
     hit (`estimated_fetch_count: 0`) and the acquisition never refetches it.
     Recovery needs the owner, one file at a time:
     1. Restore that file and its `.meta.json` sidecar from a verified backup,
        if one holds it; then rerun this check. Or:
     2. On the owner's approval naming the file, move the damaged `.html.gz`
        and its `.meta.json` sidecar out of the cache into a quarantine
        folder (move, never delete), and record the move. The page is then
        `not_cached`.
     3. Fetch it again in a new batch, on its own owner instruction, then rerun
        steps 6 and 7.

     The cache path of each page is in the dry-run report's `cache_path`.

   On 2026-11-29 all 20 cached pilot pages in scope passed this check.

## Rerunning it from the cache

Once a season is acquired, a dry run of its approved manifest reports
`estimated_fetch_count: 0`, and planning it again reports `cached_pages` equal
to `planned_pages`.

## Out of scope here

A loader for these pages, and the schema, lineups and reconciliation of the
archive route (`PLAY_BY_PLAY_ARCHIVE.md`). The pilot gate and the current-season gate are unchanged.
