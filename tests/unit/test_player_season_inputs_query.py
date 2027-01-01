"""`load_player_season_inputs` reads one season's aggregate rows in one SELECT.

SQLite stands in for PostgreSQL, without the PostgreSQL-only regular expression
checks; `tests/integration/test_player_season_inputs_postgres.py` runs the same
query with every constraint in force.
"""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal

import pytest
from sqlalchemy import CheckConstraint, MetaData, create_engine, event
from sqlalchemy.orm import Session

from nba_data.db.models import Player, PlayerSeason, PlayerTeamSeason, Season, Team, TeamSeason
from nba_data.db.repositories.queries.player_stats import AGGREGATE_TABLES, STINT_TABLES
from nba_data.domain.stat_dimensions import SeasonType, StatFamily
from nba_data.features.player_season_inputs import INPUT_COLUMNS, load_player_season_inputs

CORE = (Season, Team, TeamSeason, Player, PlayerSeason, PlayerTeamSeason)
_LINEAGE = {"source_url": "u", "cache_path": "c", "parser_version": "p"}


class StatementLog:
    def __init__(self) -> None:
        self.statements: list[str] = []

    def __call__(self, conn: object, cursor: object, statement: str, *args: object) -> None:
        self.statements.append(statement)


@pytest.fixture
def statements() -> StatementLog:
    return StatementLog()


@pytest.fixture
def session(statements: StatementLog) -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    metadata = MetaData()
    stats = [
        table
        for tables in (AGGREGATE_TABLES, STINT_TABLES)
        for families in tables.values()
        for table in families.values()
    ]
    with engine.connect() as connection:
        connection.exec_driver_sql("ATTACH DATABASE ':memory:' AS core")
        connection.exec_driver_sql("ATTACH DATABASE ':memory:' AS stats")
        for model in (*CORE, *stats):
            table = model.__table__.to_metadata(metadata)  # type: ignore[attr-defined]
            # SQLite cannot evaluate PostgreSQL's `~` regular expression checks.
            for constraint in list(table.constraints):
                if isinstance(constraint, CheckConstraint) and "~" in str(constraint.sqltext):
                    table.constraints.discard(constraint)
        metadata.create_all(connection)
        with Session(bind=connection) as seed:
            _seed(seed)
            seed.commit()
        event.listen(connection, "before_cursor_execute", statements)
        with Session(bind=connection) as test_session:
            yield test_session
    engine.dispose()


def _seed(session: Session) -> None:
    session.add_all(
        [
            Season(id=1, season_year=2026, league="NBA"),
            Season(id=2, season_year=2025, league="NBA"),
            Season(id=3, season_year=2026, league="ABA"),
            Team(id=1, basketball_reference_team_id="BOS", current_name="Celtics"),
            Team(id=2, basketball_reference_team_id="DEN", current_name="Nuggets"),
            TeamSeason(id=11, team_id=1, season_id=1, team_abbreviation="BOS"),
            TeamSeason(id=12, team_id=2, season_id=1, team_abbreviation="DEN"),
        ]
    )
    # Surrogate ids run against the player ids, so only the declared order can sort them.
    for place, player_id in enumerate(("traded01", "partial01", "empty01", "aba01"), start=1):
        session.add(
            Player(id=place, basketball_reference_player_id=player_id, full_name=player_id)
        )
    for player_season_id, player, season in [
        (101, 1, 1), (102, 2, 1), (103, 3, 1), (104, 4, 3), (105, 1, 2),
    ]:  # fmt: skip
        session.add(PlayerSeason(id=player_season_id, player_id=player, season_id=season))
    session.add_all(
        [
            PlayerTeamSeason(id=201, player_season_id=101, team_season_id=11),
            PlayerTeamSeason(id=202, player_season_id=101, team_season_id=12),
        ]
    )
    session.flush()

    regular = AGGREGATE_TABLES[SeasonType.REGULAR]
    for family, table in regular.items():
        columns = {"position": "SG-PG"} if family is StatFamily.ADVANCED else {}
        session.add(table(player_season_id=101, **columns, **_LINEAGE))
    session.flush()
    totals = session.query(regular[StatFamily.TOTALS]).filter_by(player_season_id=101).one()
    totals.g, totals.mp, totals.fg3, totals.fg3a = 70, 2000, 0, None
    advanced = session.query(regular[StatFamily.ADVANCED]).filter_by(player_season_id=101).one()
    advanced.ast_pct = Decimal("28.0")

    # One family only; another league's and another season's rows; one postseason row.
    session.add(regular[StatFamily.TOTALS](player_season_id=102, g=3, mp=12, **_LINEAGE))
    session.add(regular[StatFamily.TOTALS](player_season_id=104, g=9, mp=900, **_LINEAGE))
    session.add(regular[StatFamily.TOTALS](player_season_id=105, g=55, mp=1500, **_LINEAGE))
    playoffs = AGGREGATE_TABLES[SeasonType.POSTSEASON][StatFamily.PBP]
    session.add(playoffs(player_season_id=102, pct_pg=Decimal(100), **_LINEAGE))

    stints = STINT_TABLES[SeasonType.REGULAR][StatFamily.TOTALS]
    session.add(stints(player_team_season_id=201, g=30, mp=900, **_LINEAGE))
    session.add(stints(player_team_season_id=202, g=40, mp=1100, **_LINEAGE))


def _load(session: Session, season_type: SeasonType = SeasonType.REGULAR, year: int = 2026):
    return load_player_season_inputs(session, season_year=year, season_type=season_type)


def test_one_row_per_player_with_any_family_in_player_id_order(session: Session) -> None:
    rows = _load(session)

    assert [row.player_id for row in rows] == ["partial01", "traded01"]
    assert [len(row.families) for row in rows] == [1, 8]
    assert all(tuple(row.values) == INPUT_COLUMNS for row in rows)


def test_a_traded_player_is_his_aggregate_row_and_never_his_stints(session: Session) -> None:
    traded = _load(session)[1]

    assert traded.values["totals.g"] == 70
    assert traded.values["totals.mp"] == 2000
    assert traded.listed_position == "SG-PG"


def test_blank_and_zero_stay_apart_and_numbers_are_decimals(session: Session) -> None:
    traded = _load(session)[1]

    assert traded.values["totals.fg3a"] is None
    assert traded.values["totals.fg3"] == 0
    assert traded.values["advanced.ast_pct"] == Decimal("28.0")
    assert all(value is None or type(value) is Decimal for value in traded.values.values())


def test_a_missing_family_reads_as_absent_with_blank_columns(session: Session) -> None:
    partial = _load(session)[0]

    assert partial.families == {StatFamily.TOTALS}
    assert partial.values["totals.mp"] == 12
    assert partial.values["advanced.bpm"] is None
    assert partial.listed_position is None


def test_season_types_are_read_apart(session: Session) -> None:
    (row,) = _load(session, SeasonType.POSTSEASON)

    assert row.player_id == "partial01"
    assert row.families == {StatFamily.PBP}
    assert row.values["pbp.pct_pg"] == 100
    assert row.values["totals.mp"] is None


def test_seasons_are_read_apart(session: Session) -> None:
    (row,) = _load(session, year=2025)

    assert (row.player_id, row.values["totals.g"]) == ("traded01", 55)
    assert _load(session, year=1999) == []


def test_the_read_is_one_select_and_flushes_nothing(
    session: Session, statements: StatementLog
) -> None:
    player = session.get(Player, 1)
    assert player is not None and session.autoflush
    player.full_name = "Renamed"
    statements.statements.clear()

    _load(session)

    assert len(statements.statements) == 1
    assert statements.statements[0].lstrip().upper().startswith("SELECT")
    assert player in session.dirty
    assert not session.new and not session.deleted
