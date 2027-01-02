"""Read one season's official aggregate rows for the metrics, in one SELECT.

One row per player-season with a row in at least one of the eight families. The
aggregate tables hold the published season row (the multi-team one for a traded
player), so team stints are never read. The caller owns the Session; nothing
here adds, flushes, or commits.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from nba_data.db.models import Player, PlayerSeason, Season
from nba_data.db.repositories.queries.player_stats import AGGREGATE_TABLES
from nba_data.db.repositories.queries.seasons import NBA_LEAGUE
from nba_data.domain.stat_dimensions import SeasonType, StatFamily
from nba_data.features.cohorts import COHORT_INPUTS
from nba_data.features.dictionary import METRICS
from nba_data.features.player_season_metrics import LEAGUE_RATE_INPUTS, PlayerSeasonInputs
from nba_data.features.roles import ROLE_INPUTS

# Every `family.column` a formula, a league rate, or a cohort or role rule reads.
INPUT_COLUMNS: tuple[str, ...] = tuple(
    dict.fromkeys(
        (
            *COHORT_INPUTS,
            *(name for names in LEAGUE_RATE_INPUTS.values() for name in names),
            *(name for definition in METRICS.values() for name in definition.inputs),
            *ROLE_INPUTS,
        )
    )
)


def load_player_season_inputs(
    session: Session, *, season_year: int, season_type: SeasonType
) -> list[PlayerSeasonInputs]:
    """The season's rows, ordered by Basketball Reference player id."""

    tables = {family: table.__table__ for family, table in AGGREGATE_TABLES[season_type].items()}
    present = [table.c.id for table in tables.values()]
    inputs = []
    for name in INPUT_COLUMNS:
        family, column = name.split(".")
        inputs.append(tables[StatFamily(family)].c[column])

    statement = (
        select(
            Player.basketball_reference_player_id,
            tables[StatFamily.ADVANCED].c.position,
            *present,
            *inputs,
        )
        .select_from(PlayerSeason)
        .join(Season, Season.id == PlayerSeason.season_id)
        .join(Player, Player.id == PlayerSeason.player_id)
    )
    for table in tables.values():
        statement = statement.outerjoin(table, table.c.player_season_id == PlayerSeason.id)
    statement = statement.where(
        Season.league == NBA_LEAGUE,
        Season.season_year == season_year,
        or_(*(column.is_not(None) for column in present)),
    ).order_by(Player.basketball_reference_player_id)

    # Without this, execute() would autoflush the caller's pending changes.
    with session.no_autoflush:
        rows = session.execute(statement).all()

    records = []
    first_input = 2 + len(present)
    for row in rows:
        values = (None if value is None else Decimal(value) for value in row[first_input:])
        records.append(
            PlayerSeasonInputs(
                player_id=row[0],
                listed_position=row[1],
                families=frozenset(
                    family
                    for family, row_id in zip(tables, row[2:first_input], strict=True)
                    if row_id is not None
                ),
                values=dict(zip(INPUT_COLUMNS, values, strict=True)),
            )
        )
    return records
