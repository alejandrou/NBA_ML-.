"""The category score: its weights, the half-weight rule, and the cohorts it is computed in."""

from __future__ import annotations

from decimal import Decimal, localcontext

import pytest
from metric_rows import make_row

from nba_data.domain.stat_dimensions import SeasonType, StatFamily
from nba_data.features.category_scores import (
    CATEGORY_WEIGHTS,
    CategoryScore,
    category_score,
    score_season,
)
from nba_data.features.cohorts import Cohort, build_cohorts
from nba_data.features.dictionary import METRICS, MetricCategory
from nba_data.features.percentiles import rank_season
from nba_data.features.player_season_metrics import PlayerSeasonInputs, compute_season_metrics

SCORING = CATEGORY_WEIGHTS[MetricCategory.SCORING]


def _percentiles(**values: str) -> dict[str, Decimal]:
    return {key: Decimal(value) for key, value in values.items()}


def _score(score: str | None, metrics_used: int) -> CategoryScore:
    return CategoryScore(None if score is None else Decimal(score), metrics_used)


def _season(
    rows: list[PlayerSeasonInputs],
) -> dict[str, dict[Cohort, dict[MetricCategory, CategoryScore]]]:
    cohorts = build_cohorts(rows, SeasonType.REGULAR)
    return score_season(rank_season(compute_season_metrics(rows), cohorts), cohorts)


def test_the_weights_are_the_published_ones() -> None:
    assert {
        category.value: {key: str(weight) for key, weight in weights.items()}
        for category, weights in CATEGORY_WEIGHTS.items()
    } == {
        "scoring": {"pts75": "2", "rts": "2", "rim_fg": "0.75", "ftr": "0.75"},
        "shooting": {"fg3": "2", "fg3a75": "1.5", "ft": "1"},
        "creation": {"sce75": "2", "load": "1", "ast": "1.5", "unast": "0.5", "tov": "0.5"},
        "defense": {"stl": "1.5", "dbpm": "1.5", "dws48": "1", "drtg": "0.5"},
        "interior": {"blk": "1", "drb": "1.5", "orb": "1"},
        "impact": {"bpm": "2", "ws48": "1.5", "onoff": "1"},
    }


def test_the_weights_of_each_category_sum_as_published() -> None:
    assert {category.value: sum(weights.values()) for category, weights in CATEGORY_WEIGHTS.items()} == {
        "scoring": Decimal("5.5"), "shooting": Decimal("4.5"), "creation": Decimal("5.5"),
        "defense": Decimal("4.5"), "interior": Decimal("3.5"), "impact": Decimal("4.5"),
    }  # fmt: skip


def test_every_metric_present() -> None:
    percentiles = _percentiles(pts75="90", rts="70", rim_fg="40", ftr="20")

    # (2 × 90 + 2 × 70 + 0.75 × 40 + 0.75 × 20) / 5.5
    assert category_score(percentiles, SCORING) == _score("66.36", 4)


def test_a_missing_metric_leaves_the_mean_and_takes_its_weight_with_it() -> None:
    percentiles = _percentiles(pts75="90", rts="70", ftr="20")

    # (2 × 90 + 2 × 70 + 0.75 × 20) / 4.75
    assert category_score(percentiles, SCORING) == _score("70.53", 3)


def test_less_than_half_of_the_weight_is_no_score_and_still_says_how_many_it_had() -> None:
    # 2 + 0.5 of 5.5, then 2 + 0.75 of 5.5: exactly half.
    creation = CATEGORY_WEIGHTS[MetricCategory.CREATION]

    assert category_score(_percentiles(sce75="90", tov="90"), creation) == _score(None, 2)
    assert category_score(_percentiles(pts75="90", ftr="90"), SCORING) == _score("90.00", 2)


def test_no_percentile_at_all_is_no_score() -> None:
    assert category_score({}, SCORING) == _score(None, 0)


def test_zero_weight_metrics_neither_count_nor_produce_a_score() -> None:
    ranks = _percentiles(ts="95", pts75="60")

    assert category_score(ranks, {"ts": Decimal(0)}) == _score(None, 0)
    assert category_score(ranks, {"ts": Decimal(0), "pts75": Decimal(2)}) == _score("60.00", 1)


@pytest.mark.parametrize("category", list(CATEGORY_WEIGHTS))
def test_the_same_percentile_everywhere_is_the_score(category: MetricCategory) -> None:
    weights = CATEGORY_WEIGHTS[category]

    score = category_score(dict.fromkeys(weights, Decimal("61.37")), weights)

    assert score == _score("61.37", len(weights))


def test_a_score_does_not_depend_on_the_ambient_precision() -> None:
    percentiles = _percentiles(pts75="91.23", rts="71.17", rim_fg="40.11", ftr="20.01")
    expected = category_score(percentiles, SCORING)

    with localcontext() as context:
        context.prec = 3
        assert category_score(percentiles, SCORING) == expected


def _guards(count: int) -> list[PlayerSeasonInputs]:
    return [
        make_row(f"guard{place:02d}", totals__mp=1000, advanced__bpm=place, advanced__tov_pct=place)
        for place in range(count)
    ]


def _bigs(count: int) -> list[PlayerSeasonInputs]:
    court = {"pbp__pct_pg": 0, "pbp__pct_sg": 0, "pbp__pct_sf": 0, "pbp__pct_c": 100}
    return [
        make_row(f"big{place:02d}", totals__mp=1000, advanced__bpm=50 + place, **court)
        for place in range(count)
    ]


def test_a_player_is_scored_against_the_league_and_against_his_group() -> None:
    scores = _season([*_guards(20), *_bigs(20)])["guard19"]

    assert list(scores) == [Cohort.LEAGUE, Cohort.GUARDS]
    assert list(scores[Cohort.LEAGUE]) == list(CATEGORY_WEIGHTS)
    # Best `bpm` of 20 guards, and below the 20 bigs; everyone is tied in the rest.
    # League 100 × 19.5 / 40 = 48.75: (2 × 48.75 + 2.5 × 50) / 4.5
    assert scores[Cohort.LEAGUE][MetricCategory.IMPACT] == _score("49.44", 3)
    # Guards 100 × 19.5 / 20 = 97.5: (2 × 97.5 + 2.5 × 50) / 4.5
    assert scores[Cohort.GUARDS][MetricCategory.IMPACT] == _score("71.11", 3)


def test_fewer_turnovers_raise_the_creation_score() -> None:
    scores = _season(_guards(20))

    # Turnovers 0 to 19: percentiles 97.5 and 2.5 in a metric that weighs 0.5 of 5.5.
    assert scores["guard00"][Cohort.LEAGUE][MetricCategory.CREATION] == _score("54.32", 5)
    assert scores["guard19"][Cohort.LEAGUE][MetricCategory.CREATION] == _score("45.68", 5)


def test_a_group_too_small_to_rank_has_no_score() -> None:
    scores = _season([*_guards(20), *_bigs(19)])["big00"]

    assert scores[Cohort.LEAGUE][MetricCategory.IMPACT].score is not None
    assert set(scores[Cohort.BIGS].values()) == {_score(None, 0)}


def test_one_missing_value_can_remove_a_metric_for_the_whole_group() -> None:
    rows = _guards(20)
    rows[0] = make_row("guard00", missing=[StatFamily.PBP], listed_position="PG")

    scores = _season([*rows, *_bigs(20)])["guard19"]

    # Only 19 guards have an on-off value, but 39 players in the league do.
    assert scores[Cohort.LEAGUE][MetricCategory.IMPACT].metrics_used == 3
    assert scores[Cohort.GUARDS][MetricCategory.IMPACT] == _score("77.14", 2)


def test_a_metric_the_player_has_no_value_for_is_left_out() -> None:
    rows = _guards(21)
    rows[20] = make_row("guard20", totals__mp=1000, missing=[StatFamily.PBP], advanced__bpm=20)

    scores = _season(rows)["guard20"]

    # Best of 21 `bpm`, 97.62, and tied at 50 in `ws48`; no on-off value.
    assert scores[Cohort.LEAGUE][MetricCategory.IMPACT] == _score("77.21", 2)


def test_a_player_without_a_position_is_scored_in_the_league_only() -> None:
    row = make_row("nowhere01", missing=[StatFamily.PBP], listed_position=None)

    assert list(_season([*_guards(20), row])["nowhere01"]) == [Cohort.LEAGUE]


def test_an_unqualified_player_has_no_scores() -> None:
    assert "bench01" not in _season([*_guards(20), make_row("bench01", totals__mp=10)])


def test_style_and_repeated_metrics_weigh_nothing() -> None:
    scored = {key for weights in CATEGORY_WEIGHTS.values() for key in weights}

    unscored = set(METRICS) - scored
    assert {key for key in unscored if METRICS[key].category is not MetricCategory.BOX} == {
        "ts", "rim_rate", "fg3r", "corner3", "vorp",
    }  # fmt: skip
    assert all(METRICS[key].weight == 0 for key in unscored)
