"""Check the data preconditions for the unapplied migrations on one named target.

The target must be supplied explicitly so this safety check cannot silently
inspect a different database from the one an owner intends to migrate. The
check opens that target read-only where the database driver supports it and
executes count and catalog queries only; it never runs a migration, creates an
object, or changes data.

Coverage is explicit, not inferred from the database's Alembic version. By
default only the historical 0007/0008 checks below run. Repeat --revision to
select pending revisions. Unsupported revisions are rejected before connecting;
omitted revisions are NOT assessed. A pass never authorizes a migration.

Supported preconditions, each reported with its own verdict:

* ``0007_team_bref_id_not_null`` — no ``core.teams`` row may carry a NULL
  Basketball Reference team code, because the revision makes that column
  ``NOT NULL``.
* ``0008_drop_raw_schema`` — the ``raw`` schema must be absent, or hold exactly
  the three superseded tables and no rows. The revision drops those tables by
  name and then runs ``DROP SCHEMA IF EXISTS raw`` *without* ``CASCADE``, so any
  other object aborts the upgrade, a missing one aborts it too, and any row
  present is discarded by it.
* ``0010_drop_redundant_team_index`` — the index to drop and its replacement
  unique constraint must both exist.
* ``0011_drop_player_slug`` — the column to drop exists and holds no values.
* ``0012_ml_predictions`` — the new ml schema must not exist.
* ``0013_portable_lineage_checks`` — every count the revision itself refuses on
  must be zero (each ``cache_path`` reducible to a cache key and no row violating
  a new totals check), using the revision's own queries; and,
  for every Basketball Reference ``source_url``, the key the revision would
  store must equal the canonical cache key of that URL, so a path that names a
  different file than its URL is caught before it becomes a valid-looking key.

Usage:
    uv run python scripts/preflight_migration_data.py \
        --database-url postgresql+psycopg://user:password@host:5432/database
"""

from __future__ import annotations

import argparse
import importlib.util
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

_MIGRATION_0007 = "0007_team_bref_id_not_null"
_TARGET_COLUMN = "core.teams.basketball_reference_team_id"
_COUNT_NULL_TEAM_CODES_SQL = (
    "SELECT count(*) FROM core.teams WHERE basketball_reference_team_id IS NULL"
)

_MIGRATION_0008 = "0008_drop_raw_schema"
_RAW_SCHEMA = "raw"

#: The only relations `0008` drops. Their indexes, constraint indexes, identity
#: sequences, and TOAST tables are deliberately absent from this list: those go
#: with their parent table, and the inventory query below excludes them for the
#: same reason.
_EXPECTED_RAW_TABLES: tuple[str, ...] = ("raw_pages", "scraper_runs", "scraper_requests")

_RAW_SCHEMA_EXISTS_SQL = (
    "SELECT count(*) FROM information_schema.schemata WHERE schema_name = :schema"
)

#: Every relation standing in `raw` on its own account. The `pg_depend` filter
#: removes exactly what PostgreSQL drops alongside a parent relation — an index,
#: a serial or identity sequence, a TOAST table — so what survives it is the set
#: of objects that would still be in the schema when 0008 reaches its
#: `DROP SCHEMA`. Read from the catalog rather than assumed from a list of three
#: names, because the object this check exists to find is the one nobody
#: expected to be there.
_RAW_RELATION_INVENTORY_SQL = """
SELECT c.relname, c.relkind
FROM pg_class AS c
JOIN pg_namespace AS n ON n.oid = c.relnamespace
WHERE n.nspname = :schema
  AND NOT EXISTS (
      SELECT 1
      FROM pg_depend AS d
      WHERE d.classid = 'pg_class'::regclass
        AND d.objid = c.oid
        AND d.deptype IN ('a', 'i')
  )
ORDER BY c.relname
"""

#: A function or procedure keeps the schema alive just as surely as a table.
_RAW_ROUTINE_INVENTORY_SQL = """
SELECT p.proname, p.prokind
FROM pg_proc AS p
JOIN pg_namespace AS n ON n.oid = p.pronamespace
WHERE n.nspname = :schema
ORDER BY p.proname
"""

_RELKIND_LABELS = {
    "r": "table",
    "p": "partitioned table",
    "v": "view",
    "m": "materialized view",
    "f": "foreign table",
    "S": "sequence",
    "c": "composite type",
    "t": "TOAST table",
    "i": "index",
    "I": "partitioned index",
}

_PROKIND_LABELS = {
    "f": "function",
    "p": "procedure",
    "a": "aggregate",
    "w": "window function",
}

#: A target that cannot be reached must say so rather than hang. The command
#: exists to be run against remote and firewalled databases, where an unanswered
#: connection is the normal failure and silence is the worst possible report.
CONNECT_TIMEOUT_SECONDS = 10

#: PostgreSQL refuses every write on a transaction opened this way, so the
#: preflight cannot modify the target it was pointed at even if this module
#: later grew a statement that tried to.
READ_ONLY_EXECUTION_OPTIONS = {"postgresql_readonly": True}


@dataclass(frozen=True)
class PreconditionReport:
    """One migration's verdict, kept separate from every other migration's.

    Observations are what the owner is told whatever the outcome; blockers are
    the specific reasons that migration must not be applied. They stay separate
    because "raw.raw_pages has 12 rows" and "raw contains an unrecognized table"
    lead to different decisions, and collapsing them into one opaque failure
    would take that distinction away.
    """

    migration: str
    observations: tuple[str, ...] = ()
    blockers: tuple[str, ...] = ()

    @property
    def passed(self) -> bool:
        return not self.blockers


def connect_read_only(engine):
    """Open the target the way the preflight opens it, and only that way.

    Kept as one named function so the read-only guarantee can be exercised
    against a real PostgreSQL server rather than only against a stub that would
    accept a misspelled option just as happily.
    """

    return engine.connect().execution_options(**READ_ONLY_EXECUTION_OPTIONS)


def check_0007_precondition(connection) -> PreconditionReport:
    """Every `core.teams` row must already carry a Basketball Reference code."""

    null_count = int(connection.execute(text(_COUNT_NULL_TEAM_CODES_SQL)).scalar_one())
    observations = (f"{_TARGET_COLUMN} NULL count: {null_count}",)
    if null_count == 0:
        return PreconditionReport(_MIGRATION_0007, observations)

    return PreconditionReport(
        _MIGRATION_0007,
        observations,
        (f"{null_count} row(s) have NULL {_TARGET_COLUMN}.",),
    )


def check_0008_precondition(connection) -> PreconditionReport:
    """The `raw` schema must be absent, or hold only the three empty tables."""

    schema_present = bool(
        connection.execute(text(_RAW_SCHEMA_EXISTS_SQL), {"schema": _RAW_SCHEMA}).scalar_one()
    )
    if not schema_present:
        return PreconditionReport(
            _MIGRATION_0008,
            (f"schema {_RAW_SCHEMA} is absent; the revision has nothing left to drop.",),
        )

    relations = connection.execute(text(_RAW_RELATION_INVENTORY_SQL), {"schema": _RAW_SCHEMA}).all()
    routines = connection.execute(text(_RAW_ROUTINE_INVENTORY_SQL), {"schema": _RAW_SCHEMA}).all()

    present_names = [str(name) for name, _ in relations]
    observations = [
        f"schema {_RAW_SCHEMA} holds {len(relations)} relation(s) and "
        f"{len(routines)} routine(s): {', '.join(present_names) or '(none)'}"
    ]

    blockers = [
        _unrecognized(_RELKIND_LABELS.get(str(kind), "object"), str(name))
        for name, kind in relations
        if str(name) not in _EXPECTED_RAW_TABLES
    ]
    blockers += [
        _unrecognized(_PROKIND_LABELS.get(str(kind), "routine"), str(name))
        for name, kind in routines
    ]

    # A partially present `raw` schema is a blocker in its own right: 0008 drops
    # all three tables by name and aborts on the first one that is not there.
    blockers += [
        f"{_RAW_SCHEMA}.{table} is missing, but {_MIGRATION_0008} drops it by name."
        for table in _EXPECTED_RAW_TABLES
        if table not in present_names
    ]

    for table in _EXPECTED_RAW_TABLES:
        if table not in present_names:
            # Counting a table the catalog says is absent would fail the whole
            # connection, turning a reportable blocker into an unassessed target.
            continue
        # The name interpolated here is one of this module's own constants,
        # filtered by the catalog read above. No caller-supplied value, and no
        # catalog-supplied name, reaches this statement.
        row_count = int(
            connection.execute(text(f"SELECT count(*) FROM {_RAW_SCHEMA}.{table}")).scalar_one()
        )
        observations.append(f"{_RAW_SCHEMA}.{table} row count: {row_count}")
        if row_count:
            blockers.append(
                f"{_RAW_SCHEMA}.{table} has {row_count} row(s); {_MIGRATION_0008} discards them."
            )

    return PreconditionReport(_MIGRATION_0008, tuple(observations), tuple(blockers))


def _unrecognized(label: str, name: str) -> str:
    return (
        f"{_RAW_SCHEMA} contains an unrecognized {label} '{_RAW_SCHEMA}.{name}'; "
        f"DROP SCHEMA {_RAW_SCHEMA} runs without CASCADE and would abort the upgrade."
    )


_TEAM_INDEX_EXISTS_SQL = "SELECT to_regclass('core.ix_core_teams_bref_id') IS NOT NULL"
_TEAM_UNIQUE_EXISTS_SQL = """
SELECT count(*) FROM pg_constraint
WHERE conrelid = 'core.teams'::regclass
  AND conname = 'uq_core_teams_bref_id' AND contype = 'u'
"""
_SLUG_EXISTS_SQL = """
SELECT count(*) FROM information_schema.columns
WHERE table_schema = 'core' AND table_name = 'players' AND column_name = 'slug'
"""
_POPULATED_SLUGS_SQL = "SELECT count(*) FROM core.players WHERE slug IS NOT NULL"
_ML_SCHEMA_EXISTS_SQL = "SELECT count(*) FROM pg_namespace WHERE nspname = 'ml'"


def check_0010_precondition(connection) -> PreconditionReport:
    index_exists = bool(connection.execute(text(_TEAM_INDEX_EXISTS_SQL)).scalar_one())
    unique_exists = bool(connection.execute(text(_TEAM_UNIQUE_EXISTS_SQL)).scalar_one())
    blockers = []
    if not index_exists:
        blockers.append("core.ix_core_teams_bref_id is missing; the revision drops it by name.")
    if not unique_exists:
        blockers.append(
            "uq_core_teams_bref_id is missing; cannot confirm the replacement constraint."
        )
    return PreconditionReport(
        "0010_drop_redundant_team_index",
        (f"index exists: {index_exists}; unique constraint exists: {unique_exists}",),
        tuple(blockers),
    )


def check_0011_precondition(connection) -> PreconditionReport:
    exists = bool(connection.execute(text(_SLUG_EXISTS_SQL)).scalar_one())
    if not exists:
        return PreconditionReport(
            "0011_drop_player_slug",
            (),
            ("core.players.slug is missing; check the applied revisions.",),
        )
    populated = int(connection.execute(text(_POPULATED_SLUGS_SQL)).scalar_one())
    return PreconditionReport(
        "0011_drop_player_slug",
        (f"populated core.players.slug rows: {populated}",),
        (f"core.players.slug has {populated} value(s); dropping it would lose data.",)
        if populated
        else (),
    )


def check_0012_precondition(connection) -> PreconditionReport:
    exists = bool(connection.execute(text(_ML_SCHEMA_EXISTS_SQL)).scalar_one())
    return PreconditionReport(
        "0012_ml_predictions",
        (f"ml schema exists: {exists}",),
        ("ml schema already exists; CREATE SCHEMA ml would fail.",) if exists else (),
    )


_MIGRATION_0013 = "0013_portable_lineage_checks"
_MIGRATION_0014 = "0014_game_event_feeds"
_EVENT_TABLES = (
    "play_by_play_feeds",
    "play_by_play_events",
    "play_by_play_participants",
    "play_by_play_period_lineups",
)
_MIGRATION_0013_FILE = (
    Path(__file__).resolve().parents[1] / "alembic" / "versions" / f"{_MIGRATION_0013}.py"
)
_BASKETBALL_REFERENCE_URL_PREFIX = "https://www.basketball-reference.com/"
_MISMATCH_EXAMPLES = 3


def _load_migration_0013() -> ModuleType:
    """The revision module itself, so the preflight counts exactly what it refuses on."""

    spec = importlib.util.spec_from_file_location("migration_0013", _MIGRATION_0013_FILE)
    if spec is None or spec.loader is None:
        msg = f"cannot load {_MIGRATION_0013_FILE}"
        raise ImportError(msg)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def stored_key_after_0013(cache_path: str, *, marker: str) -> str:
    """What 0013 writes for `cache_path`: stripped to the root if it names it, else kept.

    A forward-slash path such as `data/raw/html/basketball-reference/x.html.gz`
    already matches the key grammar but still names the root, so it is stripped.
    """

    normalized = cache_path.replace("\\", "/")
    if marker not in normalized:
        return cache_path
    return re.sub(rf"^.*{re.escape(marker)}", "", normalized)


def check_0013_precondition(connection) -> PreconditionReport:
    from nba_data.scraping.cache import HtmlCache

    migration = _load_migration_0013()
    observations: list[str] = []
    blockers: list[str] = []

    for label, query in migration.precondition_counts():
        count = connection.execute(text(query)).scalar_one()
        if count:
            blockers.append(f"{label}: {count}")
    observations.append(f"{len(migration.precondition_counts())} refusal counts checked")

    canonical = HtmlCache(Path("cache-root"))
    checked_pairs = 0
    for table in migration.LINEAGE_TABLES:
        rows = connection.execute(
            text(
                f"SELECT DISTINCT source_url, cache_path FROM stats.{table} "
                "WHERE source_url LIKE :prefix"
            ),
            {"prefix": f"{_BASKETBALL_REFERENCE_URL_PREFIX}%"},
        ).all()
        mismatches: list[str] = []
        for source_url, cache_path in rows:
            checked_pairs += 1
            stored = stored_key_after_0013(cache_path, marker=migration.CACHE_ROOT_MARKER)
            expected = canonical.cache_key_for_url(source_url)
            if stored != expected:
                mismatches.append(f"{source_url} -> {stored} (expected {expected})")
        if mismatches:
            examples = "; ".join(mismatches[:_MISMATCH_EXAMPLES])
            blockers.append(
                f"stats.{table}: {len(mismatches)} cache_path value(s) name a different "
                f"file than the canonical key of their source_url, e.g. {examples}"
            )
    observations.append(f"{checked_pairs} distinct (source_url, cache_path) pairs compared")

    return PreconditionReport(_MIGRATION_0013, tuple(observations), tuple(blockers))


def check_0014_precondition(connection) -> PreconditionReport:
    """0014 makes the public player key NOT NULL and creates four event tables."""

    nulls = connection.execute(
        text("SELECT count(*) FROM core.players WHERE basketball_reference_player_id IS NULL")
    ).scalar_one()
    existing = [
        row[0]
        for row in connection.execute(
            text(
                "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'stats' AND c.relname = ANY(:names) ORDER BY 1"
            ),
            {"names": list(_EVENT_TABLES)},
        ).all()
    ]
    blockers = []
    if nulls:
        blockers.append(f"{nulls} core.players row(s) have no basketball_reference_player_id")
    if existing:
        blockers.append(f"stats already holds {', '.join(existing)}")
    return PreconditionReport(
        _MIGRATION_0014,
        (
            f"core.players.basketball_reference_player_id NULL count: {nulls}",
            f"{len(existing)} of {len(_EVENT_TABLES)} event tables already exist",
        ),
        tuple(blockers),
    )


CHECKS = {
    _MIGRATION_0007: check_0007_precondition,
    _MIGRATION_0008: check_0008_precondition,
    "0010_drop_redundant_team_index": check_0010_precondition,
    "0011_drop_player_slug": check_0011_precondition,
    "0012_ml_predictions": check_0012_precondition,
    _MIGRATION_0013: check_0013_precondition,
    _MIGRATION_0014: check_0014_precondition,
}


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    revisions = tuple(dict.fromkeys(args.revision or (_MIGRATION_0007, _MIGRATION_0008)))
    print(f"Coverage limited to: {', '.join(revisions)}. All other revisions are NOT assessed.")

    try:
        engine = create_engine(
            args.database_url,
            connect_args={"connect_timeout": CONNECT_TIMEOUT_SECONDS},
        )
        try:
            with connect_read_only(engine) as connection:
                reports = tuple(CHECKS[revision](connection) for revision in revisions)
        finally:
            engine.dispose()
    except Exception as exc:  # noqa: BLE001 - do not expose a URL or password
        print(
            f"Migration preflight failed ({type(exc).__name__}); the target was not assessed.",
            file=sys.stderr,
        )
        return 1

    return _report(reports)


def _report(reports: tuple[PreconditionReport, ...]) -> int:
    """Print one verdict per migration, and exit nonzero if any of them blocks."""

    for report in reports:
        for observation in report.observations:
            print(f"{report.migration}: {observation}")
        if report.passed:
            print(f"Preflight passed for {report.migration}: the data precondition holds.")
            continue

        for blocker in report.blockers:
            print(f"{report.migration}: {blocker}", file=sys.stderr)
        print(f"Migration {report.migration} must not be applied.", file=sys.stderr)

    if all(report.passed for report in reports):
        return 0

    print("Remediation is a separate decision for the user.", file=sys.stderr)
    return 1


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--revision",
        action="append",
        choices=tuple(CHECKS),
        help="Revision to assess; repeat for each pending supported revision. Default: 0007 and 0008 only.",
    )
    parser.add_argument(
        "--database-url",
        required=True,
        help="Explicit database URL for the target being assessed.",
    )
    args = parser.parse_args(argv)
    if not args.database_url.strip():
        # `required=True` is satisfied by an empty string, which is exactly what
        # `--database-url "$DATABASE_URL"` sends when that variable is unset.
        # Assessing an unnamed target is the mistake this check exists to stop.
        parser.error("--database-url must name the target database; it cannot be empty")

    # Rejected here, before any connection, and reported without echoing the URL
    # back — it carries the password. The checks below read PostgreSQL schemas
    # and catalogs through a PostgreSQL-only read-only option, so another backend
    # is a mistake worth naming rather than a generic failure to connect.
    try:
        backend = make_url(args.database_url).get_backend_name()
    except ArgumentError:
        parser.error("--database-url is not a database URL SQLAlchemy can parse")
    if backend != "postgresql":
        parser.error(f"--database-url must name a PostgreSQL target, not {backend!r}")
    return args


if __name__ == "__main__":
    raise SystemExit(main())
