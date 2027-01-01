"""Who is ranked, and against whom: qualification, position, and the four cohorts."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal, localcontext
from enum import StrEnum
from fractions import Fraction

from nba_data.domain.stat_dimensions import SeasonType
from nba_data.features.player_season_metrics import ARITHMETIC, PlayerSeasonInputs, quantize

# 500 minutes in an 82-game season, scaled by the games played so far.
FULL_SEASON_MINUTES = 500
FULL_SEASON_GAMES = 82
POSTSEASON_MINUTES = 100

WING_FROM = Decimal("2.4")
BIG_FROM = Decimal("3.6")

COURT_SHARE_INPUTS = ("pbp.pct_pg", "pbp.pct_sg", "pbp.pct_sf", "pbp.pct_pf", "pbp.pct_c")
COHORT_INPUTS = ("totals.g", "totals.mp", *COURT_SHARE_INPUTS)

_POSITION_NUMBERS = {"PG": 1, "SG": 2, "SF": 3, "PF": 4, "C": 5}


class Cohort(StrEnum):
    LEAGUE = "league"
    GUARDS = "guards"
    WINGS = "wings"
    BIGS = "bigs"


class PositionGroup(StrEnum):
    GUARD = "guard"
    WING = "wing"
    BIG = "big"


class PositionSource(StrEnum):
    COURT_SHARE = "court_share"
    LISTED_POSITION = "listed_position"


GROUP_COHORTS = {
    PositionGroup.GUARD: Cohort.GUARDS,
    PositionGroup.WING: Cohort.WINGS,
    PositionGroup.BIG: Cohort.BIGS,
}


@dataclass(frozen=True)
class PositionEstimate:
    # 1 is a point guard, 5 a center.
    value: Decimal
    source: PositionSource
    group: PositionGroup


@dataclass(frozen=True)
class PlayerProfile:
    player_id: str
    games: int | None
    minutes: int | None
    qualified: bool
    position: PositionEstimate | None

    @property
    def cohorts(self) -> tuple[Cohort, ...]:
        if not self.qualified:
            return ()
        if self.position is None:
            return (Cohort.LEAGUE,)
        return (Cohort.LEAGUE, GROUP_COHORTS[self.position.group])


@dataclass(frozen=True)
class SeasonCohorts:
    # The most games in any row; a traded player can pass the season's length.
    most_games: int | None
    # What qualification is scaled by: `most_games`, at most 82.
    season_games: int | None
    # `None` when no row says how many games were played: nobody qualifies.
    qualification_minutes: int | None
    profiles: tuple[PlayerProfile, ...]


def build_cohorts(rows: Sequence[PlayerSeasonInputs], season_type: SeasonType) -> SeasonCohorts:
    most_games = max(
        (games for row in rows if (games := _whole(row, "totals.g")) is not None), default=None
    )
    season_games = None if most_games is None else min(most_games, FULL_SEASON_GAMES)
    required = qualification_minutes(season_type, season_games)
    profiles = []
    for row in rows:
        minutes = _whole(row, "totals.mp")
        profiles.append(
            PlayerProfile(
                player_id=row.player_id,
                games=_whole(row, "totals.g"),
                minutes=minutes,
                qualified=required is not None and minutes is not None and minutes >= required,
                position=estimate_position(row),
            )
        )
    return SeasonCohorts(most_games, season_games, required, tuple(profiles))


def qualification_minutes(season_type: SeasonType, season_games: int | None) -> int | None:
    if season_type is SeasonType.POSTSEASON:
        return POSTSEASON_MINUTES
    if not season_games:
        return None
    return round(Fraction(FULL_SEASON_MINUTES * season_games, FULL_SEASON_GAMES))


def estimate_position(row: PlayerSeasonInputs) -> PositionEstimate | None:
    """Minutes at each position when the source has them, else the listed position."""

    with localcontext(ARITHMETIC):
        estimate = _from_court_shares(row)
        source = PositionSource.COURT_SHARE
        if estimate is None:
            estimate = _from_listed_position(row.listed_position)
            source = PositionSource.LISTED_POSITION
        if estimate is None:
            return None
        value = quantize(estimate)
    return PositionEstimate(value, source, position_group(value))


def position_group(estimate: Decimal) -> PositionGroup:
    if estimate < WING_FROM:
        return PositionGroup.GUARD
    return PositionGroup.WING if estimate < BIG_FROM else PositionGroup.BIG


def _from_court_shares(row: PlayerSeasonInputs) -> Decimal | None:
    shares = [share for name in COURT_SHARE_INPUTS if (share := row.values[name]) is not None]
    # A blank share is unknown, so the others cannot be weighed against it.
    if len(shares) < len(COURT_SHARE_INPUTS):
        return None
    total = sum(shares, Decimal(0))
    if total <= 0:
        return None
    return sum((place * share for place, share in enumerate(shares, 1)), Decimal(0)) / total


def _from_listed_position(listed: str | None) -> Decimal | None:
    numbers = [_POSITION_NUMBERS.get(part.strip()) for part in (listed or "").split("-")]
    known = [number for number in numbers if number is not None]
    if len(known) < len(numbers):
        return None
    return Decimal(sum(known)) / len(known)


def _whole(row: PlayerSeasonInputs, name: str) -> int | None:
    value = row.values[name]
    return None if value is None else int(value)
