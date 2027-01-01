"""Who qualifies, where a player plays, and which cohorts he is ranked in."""

from __future__ import annotations

from decimal import Decimal

import pytest
from metric_rows import make_row

from nba_data.domain.stat_dimensions import SeasonType, StatFamily
from nba_data.features.cohorts import (
    Cohort,
    PositionGroup,
    PositionSource,
    build_cohorts,
    estimate_position,
    position_group,
    qualification_minutes,
)

SHARES = ("pbp__pct_pg", "pbp__pct_sg", "pbp__pct_sf", "pbp__pct_pf", "pbp__pct_c")


def _shares(*shares: int | None) -> dict[str, int | None]:
    return dict(zip(SHARES, shares, strict=True))


@pytest.mark.parametrize(("games", "minutes"), [(82, 500), (66, 402), (20, 122), (1, 6)])
def test_regular_season_minutes_scale_with_the_games_played(games: int, minutes: int) -> None:
    assert qualification_minutes(SeasonType.REGULAR, games) == minutes


def test_the_postseason_needs_one_hundred_minutes_whatever_the_games() -> None:
    assert qualification_minutes(SeasonType.POSTSEASON, 4) == 100
    assert qualification_minutes(SeasonType.POSTSEASON, 24) == 100


@pytest.mark.parametrize("games", [None, 0])
def test_nobody_qualifies_when_no_games_are_known(games: int | None) -> None:
    season = build_cohorts([make_row(totals__g=games)], SeasonType.REGULAR)

    assert season.qualification_minutes is None
    assert not season.profiles[0].qualified


def test_qualification_is_scaled_by_the_most_games_of_any_row() -> None:
    season = build_cohorts(
        [
            make_row("starter01", totals__g=66, totals__mp=402),
            make_row("bench01", totals__g=40, totals__mp=401),
            make_row("blank01", totals__g=40, totals__mp=None),
        ],
        SeasonType.REGULAR,
    )

    assert (season.most_games, season.season_games, season.qualification_minutes) == (66, 66, 402)
    assert [profile.qualified for profile in season.profiles] == [True, False, False]


def test_a_traded_player_with_85_games_does_not_lengthen_the_season() -> None:
    season = build_cohorts(
        [make_row("traded01", totals__g=85), make_row("edge01", totals__g=60, totals__mp=500)],
        SeasonType.REGULAR,
    )

    assert (season.most_games, season.season_games, season.qualification_minutes) == (85, 82, 500)
    assert season.profiles[1].qualified


def test_position_is_the_mean_of_the_court_shares() -> None:
    # (60 × 1 + 30 × 2 + 10 × 3) / 100
    position = estimate_position(make_row(listed_position="C"))

    assert position is not None
    assert position.value == Decimal("1.5000")
    assert position.source is PositionSource.COURT_SHARE
    assert position.group is PositionGroup.GUARD


def test_shares_that_do_not_sum_to_one_hundred_are_normalised() -> None:
    # 242 / 101 = 2.3960: a guard, though it would round to 2.40.
    position = estimate_position(make_row(**_shares(0, 62, 38, 1, 0)))

    assert position is not None
    assert position.value == Decimal("2.3960")
    assert position.group is PositionGroup.GUARD


@pytest.mark.parametrize(
    ("listed", "value"),
    [("PG", "1"), ("SG", "2"), ("SF", "3"), ("PF", "4"), ("C", "5"), ("SG-PG", "1.5")],
)
@pytest.mark.parametrize(
    "shares", [_shares(None, None, None, None, None), _shares(0, 0, 0, 0, 0), _shares(50, 50, None, 0, 0)]
)  # fmt: skip
def test_the_listed_position_stands_in_for_absent_or_partial_shares(
    listed: str, value: str, shares: dict[str, int | None]
) -> None:
    position = estimate_position(make_row(listed_position=listed, **shares))

    assert position is not None
    assert position.value == Decimal(value)
    assert position.source is PositionSource.LISTED_POSITION


@pytest.mark.parametrize("listed", [None, "", "G", "PG-X"])
def test_an_unknown_position_is_null_and_ranks_in_the_league_only(listed: str | None) -> None:
    row = make_row(missing=[StatFamily.PBP], listed_position=listed)

    assert estimate_position(row) is None
    assert build_cohorts([row], SeasonType.REGULAR).profiles[0].cohorts == (Cohort.LEAGUE,)


@pytest.mark.parametrize(
    ("estimate", "group"),
    [
        ("2.3999", PositionGroup.GUARD),
        ("2.4", PositionGroup.WING),
        ("3.5999", PositionGroup.WING),
        ("3.6", PositionGroup.BIG),
    ],
)
def test_each_group_starts_at_its_threshold(estimate: str, group: PositionGroup) -> None:
    assert position_group(Decimal(estimate)) is group


def test_a_qualified_player_is_ranked_in_the_league_and_his_group() -> None:
    rows = [
        make_row("guard01"),
        make_row("wing01", **_shares(0, 0, 100, 0, 0)),
        make_row("big01", **_shares(0, 0, 0, 20, 80)),
        make_row("bench01", totals__mp=10),
    ]

    profiles = build_cohorts(rows, SeasonType.REGULAR).profiles

    assert [profile.cohorts for profile in profiles] == [
        (Cohort.LEAGUE, Cohort.GUARDS),
        (Cohort.LEAGUE, Cohort.WINGS),
        (Cohort.LEAGUE, Cohort.BIGS),
        (),
    ]
