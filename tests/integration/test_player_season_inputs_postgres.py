"""`load_player_season_inputs` reads PostgreSQL aggregate rows without writing.

Every constraint of the `stats` schema is in force, so the seeded rows are rows
the real schema accepts, and the numbers come back as the driver returns them.
The fixtures and the rollback belong to `tests/integration/conftest.py`.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from nba_data.db.models import Player, PlayerSeason, PlayerTeamSeason, Season, Team, TeamSeason
from nba_data.db.repositories.queries.player_stats import AGGREGATE_TABLES, STINT_TABLES
from nba_data.domain.stat_dimensions import SeasonType, StatFamily
from nba_data.features.player_season_inputs import load_player_season_inputs
from nba_data.features.player_season_metrics import NullReason, compute_season_metrics

pytestmark = pytest.mark.integration

_LINEAGE = {
    "source_url": "https://www.basketball-reference.com/players/p/probe01.html",
    "cache_path": "basketball-reference/players-p-probe01-0123456789abcdef.html.gz",
    "parser_version": "probe",
}
_COLUMNS: dict[StatFamily, dict[str, object]] = {
    StatFamily.TOTALS: {
        "g": 70, "mp": 2400, "fg": 560, "fga": 1200, "fg2": 400, "fg2a": 800, "fg3": 160,
        "fg3a": 400, "ft": 300, "fta": 360, "pts": 1580,
    },
    StatFamily.PER_POSS: {
        "fg2_per_poss": Decimal("8.0"), "fg3_per_poss": Decimal("3.0"),
        "ast_per_poss": Decimal("9.0"),
    },
    StatFamily.ADVANCED: {
        "position": "PG", "usg_pct": Decimal("28.0"), "ast_pct": Decimal("30.0"),
        "ts_pct": Decimal("0.600"),
    },
    StatFamily.SHOOTING: {"pct_ast_fg2": Decimal("0.400"), "pct_ast_fg3": Decimal("0.700")},
    StatFamily.PBP: {"pct_pg": Decimal(97), "pct_sg": Decimal(3)},
}  # fmt: skip


def _seed(session: Session) -> None:
    season = Season(season_year=2026, league="NBA", label="2025-26")
    teams = [Team(basketball_reference_team_id=code, current_name=code) for code in ("BOS", "NYK")]
    players = [
        Player(basketball_reference_player_id=player_id, full_name=player_id)
        for player_id in ("traded01", "onlytot01")
    ]
    session.add_all([season, *teams, *players])
    session.flush()
    player_seasons = [PlayerSeason(player_id=p.id, season_id=season.id) for p in players]
    team_seasons = [
        TeamSeason(
            team_id=team.id,
            season_id=season.id,
            team_abbreviation=team.basketball_reference_team_id,
        )
        for team in teams
    ]
    session.add_all([*player_seasons, *team_seasons])
    session.flush()

    regular = AGGREGATE_TABLES[SeasonType.REGULAR]
    traded, only_totals = player_seasons
    for family, table in regular.items():
        session.add(
            table(player_season_id=traded.id, **_COLUMNS.get(family, {}), **_LINEAGE)
        )
    session.add(
        regular[StatFamily.TOTALS](
            player_season_id=only_totals.id, g=2, mp=9, fg3=0, fg3a=0, **_LINEAGE
        )
    )
    # The traded player's two stints, which the metrics must never read.
    for team_season, minutes in zip(team_seasons, (1000, 1400), strict=True):
        stint = PlayerTeamSeason(player_season_id=traded.id, team_season_id=team_season.id)
        session.add(stint)
        session.flush()
        session.add(
            STINT_TABLES[SeasonType.REGULAR][StatFamily.TOTALS](
                player_team_season_id=stint.id, g=35, mp=minutes, **_LINEAGE
            )
        )
    playoffs = AGGREGATE_TABLES[SeasonType.POSTSEASON][StatFamily.TOTALS]
    session.add(playoffs(player_season_id=traded.id, g=5, mp=180, **_LINEAGE))
    session.flush()


def _load(session: Session, season_type: SeasonType = SeasonType.REGULAR):
    return load_player_season_inputs(session, season_year=2026, season_type=season_type)


def test_aggregate_rows_come_back_as_decimals_in_player_id_order(
    postgres_session: Session,
) -> None:
    _seed(postgres_session)

    only_totals, traded = _load(postgres_session)

    assert (only_totals.player_id, traded.player_id) == ("onlytot01", "traded01")
    assert only_totals.families == {StatFamily.TOTALS}
    assert traded.families == set(StatFamily)
    assert traded.values["totals.mp"] == 2400
    assert traded.values["advanced.ast_pct"] == Decimal("30.0")
    assert traded.values["pbp.pct_sf"] is None
    assert traded.listed_position == "PG"
    assert all(type(v) is Decimal for v in traded.values.values() if v is not None)


def test_the_metrics_compute_from_what_postgres_returns(postgres_session: Session) -> None:
    _seed(postgres_session)

    players = compute_season_metrics(_load(postgres_session)).players

    assert players["traded01"]["sce75"].value == Decimal("11.0250")
    assert players["traded01"]["load"].value == Decimal("29.0000")
    assert players["traded01"]["unast"].value == Decimal("0.5143")
    assert players["traded01"]["bpm"].null_reason is NullReason.MISSING_INPUT
    assert players["onlytot01"]["fg3"].null_reason is NullReason.NO_ATTEMPTS


def test_the_postseason_is_read_from_its_own_tables(postgres_session: Session) -> None:
    _seed(postgres_session)

    (row,) = _load(postgres_session, SeasonType.POSTSEASON)

    assert row.player_id == "traded01"
    assert row.families == {StatFamily.TOTALS}
    assert row.values["totals.mp"] == 180


def test_the_read_adds_flushes_and_commits_nothing(postgres_session: Session) -> None:
    _seed(postgres_session)
    # The fixture turns autoflush off; a caller's Session usually has it on.
    postgres_session.autoflush = True
    player = postgres_session.query(Player).filter_by(full_name="traded01").one()
    player.full_name = "Renamed"
    postgres_session.flush = _refuse  # type: ignore[method-assign]
    postgres_session.commit = _refuse  # type: ignore[method-assign]

    _load(postgres_session)

    assert player in postgres_session.dirty
    assert not postgres_session.new and not postgres_session.deleted


def _refuse(*args: object, **kwargs: object) -> None:
    raise AssertionError("the inputs read must not flush or commit")
