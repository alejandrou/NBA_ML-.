# Handover: bringing the persistent `nba` database to the migration head

**Applying a migration to `nba` requires the owner's direct, current instruction
naming the operation and the target. No task card authorizes it.** This document
is the procedure to follow once that instruction exists; it is not the
instruction.

The same four steps — back up, preflight, apply, verify — apply to any future
revision. The worked example is `0008_drop_raw_schema`, the gap
[the 2026-09-08 audit](PROJECT_DATABASE_AUDIT_2026-09-08.md) recorded as its
first finding.

## The gap, closed on 2027-01-01: `0013` and `0014`, applied together

`nba` is at `0014_game_event_feeds`, the repository head. The owner instructed the
merge, upgrade and load on 2027-01-01. The run used merged `origin/main` at `0a93c80`.

| Step | Observed |
|---|---|
| Target before | `0012_ml_predictions`, 505 MB, 14,435 games, 2,693 players, no connections |
| Backup before | `D:/nba-backups/nba-20270101T182444Z-8323bf0d`, verified. Dump 32,886,564 B, SHA-256 `758c716e93817e62d5645b639d3fa560b734c7c1a9f26ed5cba4ca5305922ea1` |
| Preflight | Exit 0 for both: 51 refusal counts, 82,027 pairs, 0 players without an id |
| `uv run alembic upgrade head` | `0012` → `0013` → `0014`, exit 0, 14 s. `alembic check` finds no difference. Row counts unchanged |
| `VACUUM (ANALYZE)` of `stats` | Done |
| Both data validators | Exit 0 after the upgrade and again after the loads |
| 2026–27 identity and games, as of 2026-12-31 | 30 team-seasons; 497 final, 734 scheduled, 0 refused; 77 players created; 167 s |
| `backfill games`, 2017, 2018, 2023, 2024 | The seven formerly refused games added, 4,914 unchanged; 1,036 s |
| `backfill play-by-play`, 2015 to 2027 | 14,838 feeds, 6,938,069 events; 890 s |
| `validate play-by-play` | Exit 0, 0 problems, identical to the rehearsal. Gate 5,607 of 315,654 (1.776 %), passed |
| Readiness | `200 {"status":"ready"}` |
| Target after | 3,279 MB, 14,939 final games, 2,770 players |
| Backup after | `D:/nba-backups/nba-20270101T190619Z-73ecfded`, verified. Dump 271,973,758 B, SHA-256 `2992870acee39000464472424d7c525ee92496b817394b2d5dd0a9526e0ad235` |

Reports: `reports/f8-046/nba-release/`.

One `alembic upgrade head` applies both in one transaction, so the steps under
`0013` below covered both with these additions:

- **Merge first.** F8-046 carries the readers that require `0014`. Between that
  merge and the upgrade, the API answers `503 Database schema not ready`.
- **Preflight both:** `--revision 0013_portable_lineage_checks --revision
  0014_game_event_feeds` must exit 0.
- **If either refuses, neither is applied** and `nba` stays at `0012`.

`0014` makes `core.players.basketball_reference_player_id` NOT NULL and creates
`stats.play_by_play_feeds`, `_events`, `_participants` and `_period_lineups`,
empty. It changes no existing row. It refuses, changing nothing, while a player
has no public id or one of the four tables already exists. Its downgrade drops
the four tables **with every event in them**; they are reloaded from the archive.

Rehearsed on 2027-01-01 on `nba_test_f8046_20270101`, restored from the
2026-12-31 off-disk backup: preflight passed (51 refusal counts, 82,027 pairs, 0
players without an id), `0012` → `0013` → `0014` took 15 seconds, and `alembic
check` found no difference from the models. Loading the events afterwards is a
separate step with its own instruction:
[Play-by-play archive](PLAY_BY_PLAY_ARCHIVE.md).

### `0013_portable_lineage_checks` (F8-024)

`0013` rewrites `cache_path` in place in all 35 lineage tables (832,616 rows in
`nba` on 2026-11-15), and adds 51 `CHECK` constraints. It runs in one
transaction under `ACCESS EXCLUSIVE` locks and refuses, changing nothing, if any
value cannot be reduced to a key or any row violates a new check.

Once `0013` is on `main`, the API answers `503 Database schema not ready` until
`nba` is upgraded, and a loader from before `0013` would write an absolute path
the new check rejects. So the writers stop first:

1. Merge F8-024 to `main`; work from `origin/main`.
2. Stop `nba-data serve` and any load or current-season refresh.
3. Step 1 — verified backup.
4. Step 2 — `--revision 0013_portable_lineage_checks` must exit 0. On
   2026-11-15 (read-only, before merge) it reported `51 refusal counts checked`,
   `82027 distinct (source_url, cache_path) pairs compared`, and passed.
5. Step 3 — `uv run alembic upgrade head`.
6. `uv run nba-data validate offline-database` and
   `uv run nba-data validate official-stats`.
7. `VACUUM (ANALYZE)` the 35 rewritten `stats` tables: the rewrite leaves one
   dead version of every row.
8. Restart the API and expect `200` from `/api/v1/health/ready`.

Recovery: a failed upgrade rolls back and leaves `nba` at `0012`. A bad result
after commit is restored from the step 3 backup. `downgrade()` restores the
schema but keeps the keys; the original absolute paths are gone by design.

## The gap, closed on 2026-11-11: `0010`–`0012` (F8-022)

| | |
|---|---|
| `nba` at | `0012_ml_predictions`, the repository head, applied under the owner's instruction on 2026-11-11 |
| `nba` was at | `0009_games_and_box_scores`, from 2026-10-24 until that upgrade. The head moved through `0010` (F4E-033), `0011` (F4E-021) and `0012` (F8-010) |
| Consequence while behind | `GET /api/v1/health/ready` answered `503`, and the `ml` schema was missing, so `nba-data ml` could not run against `nba` (finding H-01 of [the 2026-11-10 audit](DATABASE_AUDIT_2026-11-10.md)) |

The run used code identical to `origin/main` at `b094613`.

| Step | Observed |
|---|---|
| Target before | `0009_games_and_box_scores`, 502 MB, 27 seasons, 14,435 games, 474,309 player lines |
| Backup | `pg_dump -U nba -Fc` written inside the container, then copied to `Projects/nba-backups/nba-before-0010.dump`: 32,801,355 bytes, md5 `af0c75e2e9297858df3161945780364e` on both sides. `pg_restore -l` lists 407 entries, including `TABLE DATA` for `core.games`, `stats.team_game_totals` and `stats.player_game_totals` |
| Off-disk copy | `D:\nba-backups\` (physical disk 1; the project is on disk 0) now holds all four dumps, plus `data/raw/` (32,806 files, 1,215,350,451 bytes) and `data/models/` (2 files). File count and byte total match the source. The md5 of the copied dump also matches |
| Preflight | Exit 0. `0007` and `0008` pass. The preconditions of `0010`–`0012` were checked by hand: `ix_core_teams_bref_id` exists next to `uq_core_teams_bref_id`, 0 rows have a non-null `core.players.slug`, and the `ml` schema is absent |
| Readiness before | `503 {"detail":"Database schema not ready"}`, logged as `Database is at Alembic revision(s) ['0009_games_and_box_scores'], not the migration head(s) ['0012_ml_predictions']` |
| `uv run alembic upgrade head` | `0009 -> 0010 -> 0011 -> 0012`, exit 0. The 2 min 11 s were spent mostly on the `localhost` connection that H-03 describes. `alembic/env.py` does not apply `database_connect_timeout_seconds` |
| `uv run alembic current` | `0012_ml_predictions (head)` |
| Readiness after | `200 {"status":"ready"}` |
| Target after | `ml.model_versions` and `ml.predictions` exist. `core.players.slug` and `ix_core_teams_bref_id` are gone. Row counts are unchanged |

The same session also dropped `nba_f8006_tmp`, the leftover F8-006 rehearsal
database (354 MB, no connections; finding H-14). It moved `DATABASE_URL` from
`localhost` to `127.0.0.1` (H-03). The cold connect now takes 7–11 ms instead
of about 5 s, and readiness answers in 121 ms instead of 5.2 s.

### Review follow-up — 2026-11-11

The owner then instructed implementation of all six review findings and closure
of F8-022. [Backup and recovery](BACKUP_AND_RESTORE.md#first-recovery-evidence--2026-11-11)
records successful restores of both the off-disk pre-upgrade dump (rehearsing
`0009` → `0012`) and the new current-head dump. All 43 existing core/stats
table counts were preserved; both scratch targets reported readiness `ready`
and were dropped. Persistent `nba` was checked afterwards: `0012`, unchanged
counts, readiness HTTP 200.

The new dated snapshot is
`D:/nba-backups/nba-20261111T200805Z-1cde3c08/`, with 33,120 asset files
(3,101,161,270 B) and a 32,809,173 B dump. The saved manifest records SHA-256
for every asset and the dump; source/destination relative paths and hashes match.
The runbook now requires backups after approved acquisitions, loads and
model/prediction writes. No scheduler was installed.

`alembic/env.py` now passes the configured connection timeout through the shared
driver helper (including libpq's whole-second minimum). The focused offline
tests execute that online-engine path without PostgreSQL. Preflight now has
explicit revision selection and checks for `0010`–`0012`, exercised on the
restored pre-upgrade database; default coverage remains `0007`/`0008` only.
The two original audits are retained as dated evidence with follow-up notes.

## The gap, closed on 2026-10-24: `0009_games_and_box_scores`

| | |
|---|---|
| `nba` at | `0009_games_and_box_scores` — the repository head, applied by the owner on 2026-10-24 |
| `nba` was at | `0008_drop_raw_schema`, from 2026-09-12 until that upgrade; the head moved to `0009` when F8-002 merged (#56) |
| Consequence while behind | `GET /api/v1/health/ready` answered `503 {"detail":"Database schema not ready"}` against `nba`, logged as `Database is at Alembic revision(s) ['0008_drop_raw_schema'], not the migration head(s) ['0009_games_and_box_scores']` (observed 2026-10-24) |

`0009` is additive: it creates `core.games`, `stats.team_game_totals`, and
`stats.player_game_totals` with their indexes, and adds the unique constraint
`uq_core_team_seasons_id_season` on `core.team_seasons (id, season_id)`, which
`id` being the primary key guarantees. Its downgrade drops those objects.

The four steps were run on 2026-10-24, after F8-003 loaded season 2026, from
merged `origin/main`. The agent ran steps 1, 2 and 4; its permission check
refused step 3 on the persistent database, so the owner ran it.

| Step | Observed |
|---|---|
| Target before | `0008_drop_raw_schema`; 321 MB; `core` 7 tables, `stats` 33 |
| Backup | `Projects/nba-backups/nba-before-0009.dump`, 22,114,760 bytes, md5 `6e65164833b0bd7d53a762fdccee937a` on both sides; `pg_restore -l` lists 384 entries |
| Preflight | Exit 0; both verdicts pass, `schema raw is absent` |
| Readiness before | `503`, as above |
| `uv run alembic upgrade head` | Run by the owner |
| `uv run alembic current` | `0009_games_and_box_scores (head)` |
| Readiness after | `200 {"status":"ready"}` |
| Target after | `core` 8 tables, `stats` 35; 27 seasons intact; `core.games` empty |

## The gap, closed on 2026-09-12

| | |
|---|---|
| `nba` at | `0008_drop_raw_schema` — the repository head, since [the 2026-09-12 run](#2026-09-12--0008_drop_raw_schema) |
| `nba` was at | `0007_team_bref_id_not_null`, from the F4E-031 run of 2026-09-05 until that upgrade |
| Consequence while behind | `GET /api/v1/health/ready` answered 503 against `nba`, because [the readiness probe](../../src/nba_data/api/services/readiness.py) compares the applied revision set with the repository head |

`0008` drops `raw.scraper_requests`, `raw.scraper_runs`, and `raw.raw_pages`,
then runs `DROP SCHEMA IF EXISTS raw`. The three tables are superseded by the
HTML cache — [ADR 0003](../decisions/0003-cache-raw-html.md) — and the audit
observed all three empty in `nba`.

Two properties of `0008` shape the whole procedure:

- The `DROP SCHEMA` carries **no `CASCADE`**. Any object left in `raw` that the
  revision does not drop by name aborts the upgrade instead of being deleted.
  `scripts/validate_postgres_local.py` proves that refusal on a disposable
  database, and proves the object survives it.
- Its `downgrade()` recreates the three tables' **structure, never their
  contents**. A backup is the only way back to the rows.

## Step 1 — Back up

Take the backup before anything else. Follow
[Backup and recovery](BACKUP_AND_RESTORE.md) to keep a dated snapshot outside
the worktree on a separate physical disk, including raw data, models and reports.

```powershell
uv run python scripts/backup_database.py create --database nba --destination D:/nba-backups
```

Require exit 0, recheck the saved manifest, and record the dump hash and the
snapshot path. Rehearse restoration as described in that runbook. **Never** run
`docker compose down -v`: that destroys the archive.

## Step 2 — Preflight

`scripts/preflight_migration_data.py` answers, read-only, whether the target is
in the shape the explicitly selected revisions require. It opens the database with
`postgresql_readonly=True`, runs count and catalog queries only, and never
applies a revision, repairs a row, or creates an object.

```bash
uv run python scripts/preflight_migration_data.py \
  --database-url postgresql+psycopg://nba:nba@127.0.0.1:5432/nba
```

With no `--revision`, it checks **only `0007` and `0008`**, preserving the
historical procedure below. It prints its exact coverage; all omitted revisions
are unassessed. It does not discover the target's pending revision list. Read
`alembic current` and `alembic heads`, inspect the pending revisions, and select
the supported ones explicitly. Unknown selections are rejected before connecting.
For a target restored at `0009`, use:

```powershell
uv run python scripts/preflight_migration_data.py --database-url <scratch-target-url> --revision 0010_drop_redundant_team_index --revision 0011_drop_player_slug --revision 0012_ml_predictions
```

`0010` requires the index it drops and the replacement unique constraint;
`0011` requires the existing `slug` column to contain no values; `0012` requires
the `ml` schema to be absent. `0013` runs the revision's own refusal counts and
compares each Basketball Reference `source_url` with the key `0013` would store. `0014` requires every
player to have a public id and the four event tables to be absent. It reports one verdict per selected revision and
exits nonzero if any check blocks. `0001`–`0006` and `0009` have no checks in this
script. Any unsupported pending revision needs manual inspection/rehearsal;
a pass for selected revisions is not whole-upgrade certification or approval.

Historical checks:

`0007_team_bref_id_not_null` — no `core.teams` row may have a NULL
`basketball_reference_team_id`.

`0008_drop_raw_schema` — the `raw` schema must either be absent, or hold exactly
`raw_pages`, `scraper_runs`, and `scraper_requests`, all empty. The relation
inventory is read from `pg_class` rather than assumed, so an object nobody
expected is found rather than discovered mid-upgrade. Indexes, constraint
indexes, owned sequences, and TOAST tables are excluded, because PostgreSQL drops
those with their parent table.

Historical output on `nba` before the `0008` upgrade (now preceded by the coverage line):

```text
0007_team_bref_id_not_null: core.teams.basketball_reference_team_id NULL count: 0
Preflight passed for 0007_team_bref_id_not_null: the data precondition holds.
0008_drop_raw_schema: schema raw holds 3 relation(s) and 0 routine(s): raw_pages, scraper_requests, scraper_runs
0008_drop_raw_schema: raw.raw_pages row count: 0
0008_drop_raw_schema: raw.scraper_runs row count: 0
0008_drop_raw_schema: raw.scraper_requests row count: 0
Preflight passed for 0008_drop_raw_schema: the data precondition holds.
```

Each blocker means something different, and the command keeps them apart:

| Blocker | What it means | What to do |
|---|---|---|
| `raw.<table> has N row(s)` | The upgrade would discard real rows | Stop. Deciding what those rows are worth is a separate decision, not part of this procedure |
| `raw contains an unrecognized <kind> 'raw.<name>'` | The `DROP SCHEMA` would abort | Stop. Identify the object first; the upgrade cannot succeed while it exists |
| `raw.<table> is missing` | The revision drops it by name and would abort | Stop. The schema is in a state no revision produced |
| `N row(s) have NULL core.teams...` | `0007`'s own precondition is broken | Stop. Unrelated to `0008` |

**Do not proceed past a nonzero exit code.** Remediation is a separate decision.

## Step 3 — Apply

Only with the owner's instruction, and only after steps 1 and 2:

```bash
uv run alembic upgrade head
```

## Step 4 — Verify

```bash
uv run alembic current
```

Expect the current repository head (`0014_game_event_feeds` since 2027-01-01),
matching `uv run alembic heads`. The examples below retain the `0008` history.

```bash
uv run python scripts/preflight_migration_data.py \
  --database-url postgresql+psycopg://nba:nba@127.0.0.1:5432/nba
```

Expect `schema raw is absent; the revision has nothing left to drop.` and a pass
for both migrations. The absent schema is the post-upgrade shape, not a failure.

Then confirm readiness answers, which is the user-visible point of the whole
exercise:

```bash
uv run nba-data serve
curl -i http://127.0.0.1:8000/api/v1/health/ready
```

Expect `200` with `{"status":"ready"}`, where the same request answered
`503 Database schema not ready` before the upgrade.

## Record the run

Add a dated subsection below when the procedure is actually run: the revision
applied, where the backup went, the preflight output, `alembic current` after,
and the readiness status code. Preserve audits as dated snapshots, recording
subsequent changes separately. Update
[`IMPACT_MAP.md`](../architecture/IMPACT_MAP.md) if the recorded head changes.

### Applied runs

#### 2026-09-12 — `0008_drop_raw_schema`

Run against the persistent `nba` database under the owner's direct instruction,
following the four steps above in order.

| Step | Observed |
|---|---|
| Target before | `0007_team_bref_id_not_null`; 310 MB; `core` 7 tables, `stats` 33, `raw` 3 |
| Backup | `pg_dump -U nba -Fc` written inside the container, then copied to `Projects/nba-backups/nba-before-0008.dump` outside the repository — 20,948,597 bytes, 2.5 s |
| Backup verified | The host copy was read back into the container: md5 `3a8ad0c45478a56c0bf4e00bbcfade41` on both sides, and `pg_restore -l` listed 409 entries including the `raw` schema, all three tables, and their `TABLE DATA` entries |
| Preflight | Exit 0, matching the expected output above verbatim — `schema raw holds 3 relation(s) and 0 routine(s)`, all three at row count 0 |
| Readiness before | `503 {"detail": "Database schema not ready"}`, logged as `Database is at Alembic revision(s) ['0007_team_bref_id_not_null'], not the migration head(s) ['0008_drop_raw_schema']` |
| `uv run alembic upgrade head` | `0007_team_bref_id_not_null -> 0008_drop_raw_schema`, exit 0, 0.8 s |
| `uv run alembic current` | `0008_drop_raw_schema (head)` |
| Preflight after | Exit 0; `schema raw is absent; the revision has nothing left to drop.` |
| Readiness after | `200 {"status": "ready"}` |
| Target after | `core` 7 tables, `stats` 33, no `raw` schema; 41 application tables, the count the audit predicted |

The container-side dump copies under `/tmp` were removed afterwards. The backup
outside the repository is the only archive of the pre-`0008` `raw` rows — all
three tables were empty, so it preserves nothing the upgrade discarded, but it is
also the route back for everything else in the database.

Readiness was read through an in-process `TestClient` against the configured
target rather than a started server; it is the same application and the same
probe, and it reports the same status code.

### Rehearsed on a disposable database — 2026-09-11 (F6-015)

The four steps above were run end to end against a scratch database on the same
server, created and dropped for the rehearsal. `nba` was not touched, and was
still at `0007_team_bref_id_not_null` when the rehearsal finished; it was
upgraded the next day, under the owner's instruction, in the run recorded above.

| Step | Observed |
|---|---|
| Readiness at `0007` | `503 {"detail": "Database schema not ready"}`, logged as `Database is at Alembic revision(s) ['0007_team_bref_id_not_null'], not the migration head(s) ['0008_drop_raw_schema']` |
| Preflight at `0007` | Exit 0; `schema raw holds 3 relation(s) and 0 routine(s)`, all three tables at row count 0 — the output quoted above, verbatim |
| Preflight with a seeded row, an extra table, and a view in `raw` | Exit 1; three separate blockers — the unrecognized view, the unrecognized table, and `raw.raw_pages has 1 row(s)` |
| `alembic upgrade head` | `0007_team_bref_id_not_null -> 0008_drop_raw_schema` |
| Preflight after the upgrade | Exit 0; `schema raw is absent; the revision has nothing left to drop.` |
| Readiness at head | `200 {"status": "ready"}` |

The audit inferred the 503 from the code without starting a server; this
rehearsal observed it, and observed the 200 that replaces it.

Note what the relation inventory did **not** report at `0007`: three relations,
not the three tables plus the primary-key and unique indexes, the
`ix_raw_scraper_requests_url` index, and the owned sequences that sit in the same
schema. That is the `pg_depend` filter working against a real catalog — without
it, every one of those would be shown to an owner as an unrecognized object.
