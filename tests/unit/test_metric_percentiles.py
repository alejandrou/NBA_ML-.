"""Midrank percentiles: ties, direction, and the minimum cohort."""

from __future__ import annotations

from decimal import Decimal

import pytest
from metric_rows import make_row

from nba_data.domain.stat_dimensions import SeasonType
from nba_data.features.cohorts import Cohort, build_cohorts
from nba_data.features.dictionary import METRICS, Direction
from nba_data.features.percentiles import MINIMUM_COHORT, MetricRank, rank_season, rank_values
from nba_data.features.player_season_metrics import compute_season_metrics


def _values(*values: int) -> dict[str, Decimal]:
    return {f"p{place:02d}": Decimal(value) for place, value in enumerate(values)}


def _rank(percentile: str, rank: int, cohort_n: int) -> MetricRank:
    return MetricRank(Decimal(percentile), rank, cohort_n)


def test_higher_is_better() -> None:
    ranks = rank_values(_values(*range(20)), Direction.HIGHER)

    assert ranks["p19"] == _rank("97.50", 1, 20)  # 100 × (19 + 0.5) / 20
    assert ranks["p00"] == _rank("2.50", 20, 20)


def test_lower_is_better_flips_both_percentile_and_rank() -> None:
    ranks = rank_values(_values(*range(20)), Direction.LOWER)

    assert ranks["p00"] == _rank("97.50", 1, 20)
    assert ranks["p19"] == _rank("2.50", 20, 20)


def test_a_neutral_metric_is_ranked_by_its_value() -> None:
    values = _values(*range(20))

    assert rank_values(values, Direction.NEUTRAL) == rank_values(values, Direction.HIGHER)


@pytest.mark.parametrize("direction", [Direction.HIGHER, Direction.LOWER])
def test_ties_share_a_midrank_percentile_and_a_rank(direction: Direction) -> None:
    low, high = ("p00", "p19") if direction is Direction.HIGHER else ("p19", "p00")
    ranks = rank_values(_values(0, *[5] * 18, 9), direction)

    assert {ranks[f"p{place:02d}"] for place in range(1, 19)} == {_rank("50.00", 2, 20)}
    assert ranks[high].rank == 1
    assert ranks[low].rank == 20


def test_everyone_tied_is_everyone_first_at_the_middle() -> None:
    ranks = rank_values(_values(*[3] * 20), Direction.HIGHER)

    assert set(ranks.values()) == {_rank("50.00", 1, 20)}


def test_percentiles_are_rounded_to_two_places() -> None:
    # 100 × 0.5 / 21 = 2.38095
    assert rank_values(_values(*range(21)), Direction.HIGHER)["p00"].percentile == Decimal("2.38")


def test_nineteen_players_get_no_ranks_and_twenty_do() -> None:
    assert MINIMUM_COHORT == 20
    assert rank_values(_values(*range(19)), Direction.HIGHER) == {}
    assert len(rank_values(_values(*range(20)), Direction.HIGHER)) == 20


def test_a_season_ranks_only_qualified_players_who_have_the_value() -> None:
    rows = [
        make_row(f"guard{place:02d}", totals__g=82, totals__mp=1000 + place, advanced__bpm=place)
        for place in range(21)
    ]
    rows.append(make_row("bench01", totals__g=82, totals__mp=499, advanced__bpm=99))
    rows[0] = make_row("guard00", totals__g=82, totals__mp=1000, advanced__bpm=None)
    rows[1] = make_row("guard01", totals__mp=1001, pbp__net_plus_minus=None)
    rows[2] = make_row("guard02", totals__mp=1002, pbp__net_plus_minus=None)

    ranks = rank_season(compute_season_metrics(rows), build_cohorts(rows, SeasonType.REGULAR))

    assert set(ranks) == set(METRICS)
    assert ranks["bpm"][Cohort.LEAGUE]["guard20"] == _rank("97.50", 1, 20)
    assert ranks["bpm"][Cohort.GUARDS] == ranks["bpm"][Cohort.LEAGUE]
    assert not {"guard00", "bench01"} & set(ranks["bpm"][Cohort.LEAGUE])
    # Twenty-one qualify, but only nineteen have an on-off value.
    assert ranks["onoff"][Cohort.LEAGUE] == {}
    assert ranks["bpm"][Cohort.WINGS] == {}
