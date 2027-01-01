# Play-by-Play Archive

How historical game events get into `stats.play_by_play_*`, what they can be
trusted for, and how to reload or extend them. Built in F8-046. The source
decision is ADR 0020, amendment of 2027-01-01.

Official scores, minutes and plus-minus stay Basketball Reference's. The events
are measured against them and never correct them.

## Source

A local PostgreSQL archive of ESPN play-by-play that the owner exported on
2026-12-19.

| | |
|---|---|
| Dump | `nba_20261219.dump`, SHA-256 `063315fd3cd27c3e3dbfdaa19b1e6788773188a4091722ef2386e1c4ae7b5b0b` |
| Restored in | container `nba_espn_archive_20261219` (PostgreSQL 18, no network), database `espn_archive` |
| Holds | 41,768 games and 17,722,682 plays, checked against the export's own counts |
| Loaded | 2014–15 to 2025–26: every final regular-season and Cup-final game in `core.games` |

The loader reads it through `docker exec` in a read-only session. Never restore
that dump over `nba`.

## What is stored

| Table | One row is |
|---|---|
| `play_by_play_feeds` | one version of one game's feed: provider, external id, archive hash, adapter version, content hash, counts and reconciliation |
| `play_by_play_events` | one event in playing order, with this project's reading and, in `source_*`, the provider's own values |
| `play_by_play_participants` | one athlete of one event, with a role. `player_id` is NULL when the athlete could not be identified; `external_actor_id` is always kept |
| `play_by_play_period_lineups` | one inferred starter of one team in one period |

- **Read only current feeds.** Join on `feed_id` and filter `f.is_current`. A
  game has exactly one; replaced versions stay as history.
- **Provenance is per feed.** These four tables have no `cache_path`, unlike the
  35 tables built from cached pages.
- **`points` is the score; `source_score_value` is not.** ESPN writes zero on many
  made free throws, and the NBA Stats fill writes the signed margin there.
- **Not stored:** ESPN's `home_win_pct`. It is their model's output, not an
  observation. It remains in the archive.

## How a game is matched

- **Game:** Eastern date, both teams and both final scores, allowing 2 points if the
  winner is the same. Four games of February
  2020 are dated one day late in the archive and are listed by id in the loader.
  A finished season must match completely or nothing of it is loaded.
- **Excluded:** seven games have no `core.games` row, because the loads before
  2027-01-01 refused small source errors in their box scores: `201703250LAC`, `201711110UTA`, `201711240DEN`, `201712040NOP`,
  `202212250DEN`, `202303020GSW`, `202311210PHI`.
- **Player:** an identical, non-empty box line in the same game and team, plus a
  matching name (accents and suffixes ignored) or the same surname and initial. A
  line under another name needs two games and at least three shots. A name alone
  never identifies anyone. Contrary evidence leaves the athlete unresolved.

## How lineups are inferred and checked

The source does not list who starts a period. A player with minutes in a period's
box score started it, unless a substitution first brings them in. From 2017–18 the
source also logs the changes made between periods, at the opening clock: those
describe how the last five became the next five and are not entries.

**Which five get the points.** Several plays often share one stopped clock. Points go
to the players on the floor at the play that earned them: the shot, or the foul behind
the free throws. A completed substitution counts as earlier than that play only when
the feed's order and its wall clock (`source_wallclock`) both say so. Otherwise the
points go to the players before the change. Most changes at the free-throw line come
after the foul, so they do not move the points.

Walking the game with those lineups gives every player a plus-minus, compared with
the published one. Each feed gets a status:

| Status | Meaning |
|---|---|
| `reconciled` | nothing contradicts, and every published plus-minus is reproduced |
| `plus_minus_mismatch` | nothing contradicts, but at least one line differs |
| `contradicted` | the feed disagrees with itself or with the official score; `contradictions` says how |
| `unverified` | the published plus-minus is blank or all zero, so there is nothing to compare |

`contradictions` lists codes: `period_set`, `final_score_missing`, `scoring_team`,
`score_total`, `starters` (a period without exactly five), `substitution_unresolved`,
`substitution_illegal`, `floor_size`.

If any published plus-minus in a game is nonzero, every published line
counts toward the gate, including lines from contradicted games.

**Missing points.** Many 2015–16 feeds omit scoring rows while the running score
includes them. The adapter dates a gap to its first visible clock reading.
Later scoring rows and the official final cap how many points it can assign.
The stored events contain only logged scores. The fields
`home_event_points` and `visitor_event_points` hold what the events themselves add
up to, and differ from the official total in those games.

The adapter leaves points with no supporting clock reading
unassigned. A residual gap raises `score_total`. The feed hash includes both
team-season ids so a corrected team link also rebuilds the lineups.

## Measured result for v5

On 2027-01-01 a fresh restore of the 2026-12-31 backup, `nba_test_f8046_v5_20270101`,
loaded all twelve seasons with `espn-archive-v5` in 14 minutes 25 seconds: 14,435 games,
6,738,923 events and 8,249,740 participants. The structural audit found no problem.
A second load took 3 minutes 23 seconds and changed no row.

A first v5 load on a database that holds v4 or older feeds supersedes them and keeps
both, so allow space for two versions.

| Season | Games | Reconciled | Mismatch | Contradicted | Unverified | Score gaps | Failed / compared | Failure rate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 2014–15 | 1,230 | 1,064 | 139 | 27 | 0 | 33 | 749 / 25,976 | 2.88 % |
| 2015–16 | 1,230 | 1,035 | 169 | 26 | 0 | 654 | 951 / 26,075 | 3.65 % |
| 2016–17 | 1,229 | 1,084 | 118 | 27 | 0 | 27 | 468 / 26,115 | 1.79 % |
| 2017–18 | 1,227 | 975 | 112 | 140 | 0 | 16 | 993 / 26,040 | 3.81 % |
| 2018–19 | 1,230 | 1,027 | 102 | 101 | 0 | 4 | 531 / 26,097 | 2.03 % |
| 2019–20 | 1,059 | 929 | 58 | 72 | 0 | 1 | 280 / 22,376 | 1.25 % |
| 2020–21 | 1,080 | 1,028 | 48 | 4 | 0 | 0 | 193 / 23,052 | 0.84 % |
| 2021–22 | 1,230 | 1,159 | 54 | 17 | 0 | 3 | 223 / 26,029 | 0.86 % |
| 2022–23 | 1,228 | 1,106 | 104 | 11 | 7 | 5 | 347 / 25,693 | 1.35 % |
| 2023–24 | 1,230 | 1,165 | 54 | 10 | 1 | 7 | 294 / 26,363 | 1.12 % |
| 2024–25 | 1,231 | 1,164 | 49 | 18 | 0 | 2 | 196 / 26,317 | 0.74 % |
| 2025–26 | 1,231 | 1,171 | 44 | 15 | 1 | 2 | 198 / 26,640 | 0.74 % |
| **Total** | **14,435** | **12,907** | **1,051** | **468** | **9** | **754** | **5,423 / 306,773** | **1.77 %** |

- **Score gaps** count games where the event points differ from either official
  team total. In 731 games the feed falls short and in 23 it exceeds the score.
- **Lineups:** 117,030 of 117,278 team-periods have five starters. All 248 missing
  groups belong to 178 contradicted games.
- **Players:** 2,325 participant rows (0.03 %) have an unresolved actor.
- **Clock evidence:** 33 games carry `score_total`, and all are contradicted. In 10
  the running score cannot place the full difference. The other 23 have excess points.

### The lineup gate passes, and recent seasons carry it

All 306,773 published plus-minus lines were compared, contradicted games included.
**5,423 failed (1.768 %)**, against the 6,135 the 2 % limit allows. v4 failed 6,251
(2.038 %). The new rule fixes 2,152 lines and breaks 1,324. It reconciles 563 more
games and loses 368, a net gain of 195.

| Seasons | v4 | v5 | Reconciled in v5 |
|---|---:|---:|---:|
| 2014–15 to 2018–19 | 2.38 % | **2.83 %** | 5,185 of 6,146 |
| 2019–20 to 2025–26 | 1.78 % | **0.98 %** | 7,722 of 8,289 |

**The older seasons do not meet 2 % on their own.** An impact fit that reaches back
before 2019–20 has to account for that.

### Why this rule, and not one fitted to the result

The published plus-minus is only the check. The rule rests on who takes part in the
play. A player who already left cannot commit the foul, take the free throws or make
the basket, and a player who has not come on cannot either. Where a substitution
shares the clock with a later scoring play and the play names one of its two players:

| Play after the substitution | Feed and wall clock agree: change came first | They disagree: change came first |
|---|---:|---:|
| Personal foul and its free throws | 224 of 234 | 1 of 38 |
| Technical free throw, by shooter | 35 of 38 | 0 of 2 |
| Made field goal | 39 of 40 | 1 of 11 |

For personal fouls the agreement holds in each of the twelve seasons. The rule has no
season or foul-type exception.

**Why older seasons get worse.** The order of play is just as clear there, but the
published number follows another accounting. These are the team-quarters the rule
changes, by the order their published plus-minus fits better:

| Seasons | New order | Old order | Equal |
|---|---:|---:|---:|
| 2014–15 to 2017–18 | 229 | 393 | 14 |
| 2018–19 | 90 | 12 | 9 |
| 2019–20 to 2025–26 | 572 | 68 | 64 |

In 2018–19 the published quarters already follow the new order while the published
game totals still follow the old one, which is why that season loses lines. Switching
rule by season would lower the failures further, but only by fitting the check, so it
was not done.

**What is left.** 1,527 of the 5,423 failures are in published values that disagree
with their own source: every quarter is reproduced but the game total is not their sum
(816 lines), or the game's values do not add up to the official margin (782 lines); 71
are both. They stay in the count. In 2015–16, 32 games also have missing points dated
to the wrong quarter (312 failing lines under v4). Official quarter scores could
correct those.

### What each use can rely on

| Use | Ready | Condition |
|---|---|---|
| Event counts, shot locations, event text | Yes | Flag all 754 games with a score gap, including the 23 with excess points |
| Player actions | Yes | Keep unresolved rows visible; never drop them silently |
| Lineup and on-court analysis | Per game | `reconciled` games only, and report how many were left out |
| Impact features across all games | Yes | The gate passes. Fit on `reconciled` games, and measure separately any season before 2019–20 |

## Load or reload

Loading into `nba` needs the owner's instruction naming it, merged `origin/main`,
and a verified backup. Rehearse on a restored `nba_test_*` copy first. About a
minute per season; each season is one transaction.

```powershell
uv run nba-data backfill play-by-play --season 2015 --season 2016 --season 2017 --season 2018 --season 2019 --season 2020 --season 2021 --season 2022 --season 2023 --season 2024 --season 2025 --season 2026 --source-container nba_espn_archive_20261219 --archive-sha256 063315fd3cd27c3e3dbfdaa19b1e6788773188a4091722ef2386e1c4ae7b5b0b --execute-approved-play-by-play-backfill --output reports/play-by-play/load-<date>.json
uv run nba-data validate play-by-play --output reports/play-by-play/audit-<date>.json
```

- The command does not hash the dump: it records the hash it is given. Check the
  dump with `Get-FileHash` before restoring it.
- A season that fails rolls back whole, the earlier ones stay, and the command
  exits 1. Run it again: unchanged games are skipped and cost no write.
- Changed source content adds a feed and keeps the old one. If the old content
  comes back, its feed is made current again.
- Changing a rule in `espn_events.py` or the player matching requires raising
  `ADAPTER` in `loaders/espn_play_by_play.py`. Otherwise a rerun skips every game.

`validate play-by-play` counts the stored rows itself. It exits 1 if a finished
season lacks a feed, a feed is from an older adapter, or stored rows disagree with
the feed's declared counts. It checks both starting fives per period for
feeds marked `reconciled` or `plus_minus_mismatch`. For each game with a nonzero
published plus-minus, the comparison count must equal the number of published
lines. Blank and all-zero games have zero comparisons. Structural defects block
the impact gate. A failure of the 2 % threshold alone leaves the exit code at 0.

## New games

The archive is a snapshot; nothing updates it. Its 2026–27 games stop on
2026-12-16. Load them with `--season 2027` once their games are stored as `final`.
On the rehearsal copy all 396 loaded in 28 seconds: 320 reconciled, 36 mismatched,
39 contradicted, 1 unverified, and 1.99 % of their plus-minus lines failed. The
other 101 games finished by 2026-12-30 have no feed.

To add games, the owner supplies a newer export. Restore it in its own container,
check its counts and hash, rehearse, then run the load with the new container and
hash. Until then, games of the season in progress simply have no feed.
