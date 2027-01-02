"""The 37 formulas against hand-computed values, and every reason a value is null."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import replace
from decimal import Decimal, localcontext

import pytest
from metric_rows import RESERVE, make_row

from nba_data.domain.stat_dimensions import SeasonType, StatFamily
from nba_data.features.dictionary import METRICS, LeagueRate
from nba_data.features.player_season_metrics import (
    FORMULAS,
    LEAGUE_RATE_INPUTS,
    PLAYER_METRICS_DEFINITION_VERSION,
    MetricValue,
    NullReason,
    PlayerSeasonInputs,
    compute_season_metrics,
)
from nba_data.features.report import build_player_metrics_report
from nba_data.scraping.loaders.team_season_stats import _convert_value
from nba_data.scraping.normalizers.player_page import _normalized_values

MISSING, ZERO, NO_ATTEMPTS = (
    NullReason.MISSING_INPUT,
    NullReason.ZERO_DENOMINATOR,
    NullReason.NO_ATTEMPTS,
)

# The star beside the reserve of `metric_rows`. League: TS 1960 / 3604.8,
# 3P 170/450, FT 350/460, rim (210 + 120) / (300 + 200).
EXPECTED = {
    "pts75": "22.5000",  # 0.75 × 30.0
    "ts": "0.6000",
    "rts": "0.0563",  # 0.600 − 0.543719
    "rim_fg": "0.6900",  # (210 + 100 × 0.66) / (300 + 100)
    "rim_rate": "0.2500",
    "ftr": "0.3000",
    "fg3": "0.3905",  # (160 + 300 × 0.377778) / (400 + 300)
    "fg3a75": "6.0000",  # 0.75 × 8.0
    "fg3r": "0.3330",
    "corner3": "0.2000",
    "ft": "0.8245",  # (300 + 50 × 0.760870) / (360 + 50)
    "sce75": "11.0250",  # 0.75 × (8 × 0.6 + 3 × 0.3 + 9)
    "load": "29.0000",  # (28.0 + 30.0) / 2
    "ast": "30.0000",
    "unast": "0.5143",  # 1 − (400 × 0.4 + 160 × 0.7) / 560
    "tov": "11.5000",
    "stl": "1.8000",
    "dbpm": "0.8000",
    "dws48": "0.0700",  # 3.5 × 48 / 2400
    "drtg": "112.0000",
    "blk": "1.2000",
    "drb": "15.0000",
    "orb": "3.0000",
    "bpm": "6.5000",
    "ws48": "0.1800",
    "vorp": "5.2000",
    "onoff": "7.4000",
    "pg_pts": "22.6000",
    "pg_trb": "5.1000",
    "pg_ast": "6.8000",
    "pg_stl": "1.3000",
    "pg_blk": "0.4000",
    "pg_tov": "2.9000",
    "pg_mpg": "34.3000",
    "pg_fg": "0.4670",
    "pg_fg3": "0.4000",
    "pg_ft": "0.8330",
}


def _metrics(row: PlayerSeasonInputs) -> dict[str, MetricValue]:
    season = compute_season_metrics([row, make_row("reserve01", RESERVE)])
    return dict(season.players[row.player_id])


def _nulls(row: PlayerSeasonInputs) -> dict[str, NullReason]:
    return {
        key: metric.null_reason
        for key, metric in _metrics(row).items()
        if metric.null_reason is not None
    }


def test_every_formula_matches_its_hand_computed_value() -> None:
    values = {key: str(metric.value) for key, metric in _metrics(make_row()).items()}

    assert values == EXPECTED


def test_the_build_names_its_definition_version() -> None:
    assert PLAYER_METRICS_DEFINITION_VERSION == "player-season-metrics-v1"
    assert compute_season_metrics([make_row()]).version == PLAYER_METRICS_DEFINITION_VERSION


def test_league_rates_count_every_row_qualified_or_not() -> None:
    bench = make_row("bench01", RESERVE, totals__mp=3, totals__fg3=0, totals__fg3a=50)

    league = compute_season_metrics([make_row(), make_row("reserve01", RESERVE), bench]).league

    assert league.rates[LeagueRate.FG3] == Decimal(170) / Decimal(500)
    assert league.rows_skipped == dict.fromkeys(LeagueRate, 0)


def test_a_blank_column_keeps_its_row_out_of_both_sides_of_the_league_rate() -> None:
    blank = make_row("blank01", RESERVE, totals__fg3=None)

    league = compute_season_metrics([make_row(), blank]).league

    assert league.rates[LeagueRate.FG3] == Decimal("0.4")
    assert league.rows_skipped[LeagueRate.FG3] == 1
    assert league.rows_skipped[LeagueRate.FT] == 0


@pytest.mark.parametrize("name", sorted({name for m in METRICS.values() for name in m.inputs}))
def test_a_blank_input_makes_exactly_its_metrics_null(name: str) -> None:
    nulls = _nulls(make_row(**{name.replace(".", "__"): None}))

    assert nulls == {key: MISSING for key, metric in METRICS.items() if name in metric.inputs}


@pytest.mark.parametrize("family", list(StatFamily))
def test_a_missing_family_makes_exactly_its_metrics_null(family: StatFamily) -> None:
    nulls = _nulls(make_row(missing=[family]))

    assert nulls == {
        key: MISSING
        for key, metric in METRICS.items()
        if any(name.startswith(f"{family}.") for name in metric.inputs)
    }


def test_a_missing_family_is_missing_even_when_the_makes_are_zero() -> None:
    row = make_row(
        missing=[StatFamily.SHOOTING], totals__fga=0, totals__fg2=0, totals__fg3=0,
        per_poss__fg2_per_poss=0, per_poss__fg3_per_poss=0,
    )  # fmt: skip

    nulls = _nulls(row)

    assert nulls["rim_fg"] is nulls["sce75"] is nulls["unast"] is MISSING


def test_no_attempts_is_null_and_not_the_league_rate() -> None:
    row = make_row(
        totals__fg3=0, totals__fg3a=0, totals__ft=0, totals__fta=0,
        shooting__pct_fga_0_3=0, shooting__fg_pct_0_3=None,
    )  # fmt: skip

    assert _nulls(row) == {"fg3": NO_ATTEMPTS, "ft": NO_ATTEMPTS, "rim_fg": NO_ATTEMPTS}


def test_no_shots_at_all_is_no_rim_attempts() -> None:
    row = make_row(totals__fga=0, shooting__pct_fga_0_3=None, shooting__fg_pct_0_3=None)

    assert _nulls(row)["rim_fg"] is NO_ATTEMPTS


def test_zero_denominators_are_null() -> None:
    row = make_row(
        totals__mp=0, totals__fg2=0, totals__fg3=0,
        shooting__pct_ast_fg2=None, shooting__pct_ast_fg3=None,
    )  # fmt: skip

    nulls = _nulls(row)

    assert nulls["dws48"] is ZERO
    assert nulls["unast"] is ZERO


def test_an_empty_league_has_no_true_shooting_to_compare_with() -> None:
    row = make_row(totals__pts=0, totals__fga=0, totals__fta=0)

    season = compute_season_metrics([row])

    assert season.league.rates[LeagueRate.TS] is None
    assert season.players["star01"]["rts"] == MetricValue(None, ZERO)


def test_a_big_who_never_made_a_three_still_gets_his_creation_metrics() -> None:
    """The source leaves the assisted share of zero makes blank."""

    row = make_row(
        totals__fg3=0, per_poss__fg3_per_poss="0.0", shooting__pct_ast_fg3=None
    )  # fmt: skip

    metrics = _metrics(row)

    assert metrics["sce75"].value == Decimal("10.3500")  # 0.75 × (8 × 0.6 + 9)
    assert metrics["unast"].value == Decimal("0.6000")  # 1 − 160 / 400


def test_a_metric_has_a_value_or_a_reason_never_both_nor_neither() -> None:
    with pytest.raises(ValueError, match="either"):
        MetricValue(None)
    with pytest.raises(ValueError, match="either"):
        MetricValue(Decimal(0), MISSING)


def test_zero_is_a_value_and_has_no_sign() -> None:
    row = make_row(advanced__vorp="0.0", pbp__net_plus_minus="-0.00001")

    metrics = _metrics(row)

    assert str(metrics["vorp"].value) == "0.0000"
    assert str(metrics["onoff"].value) == "0.0000"


def test_rounding_is_half_even() -> None:
    metrics = _metrics(make_row(advanced__bpm="0.00005", advanced__dbpm="0.00015"))

    assert str(metrics["bpm"].value) == "0.0000"
    assert str(metrics["dbpm"].value) == "0.0002"


def test_a_player_listed_twice_is_refused() -> None:
    with pytest.raises(ValueError, match="star01: player appears twice"):
        compute_season_metrics([make_row(), make_row()])


def test_two_runs_give_the_same_bytes_whatever_the_order_or_the_ambient_precision() -> None:
    rows = [
        make_row(f"player{number:02d}", totals__mp=400 + 20 * number, advanced__bpm=number % 7)
        for number in range(40)
    ]

    def text(ordered: list[PlayerSeasonInputs]) -> str:
        report = build_player_metrics_report(
            ordered, season_year=2026, season_type=SeasonType.REGULAR
        )
        return json.dumps(report)

    first = text(rows)
    with localcontext() as context:
        # Even a league rate such as 0.4000 exceeds this precision.
        context.prec = 3
        second = text(rows[::-1])

    assert first == second


class _RecordingValues(dict[str, Decimal | None]):
    def __init__(self, values: dict[str, Decimal | None]) -> None:
        super().__init__(values)
        self.read: set[str] = set()

    def __getitem__(self, name: str) -> Decimal | None:
        self.read.add(name)
        return super().__getitem__(name)

    def __iter__(self) -> Iterator[str]:
        raise AssertionError("a formula names the columns it reads")


@pytest.mark.parametrize("key", list(METRICS))
def test_the_dictionary_lists_exactly_the_columns_each_formula_reads(key: str) -> None:
    row = make_row()
    recording = _RecordingValues(dict(row.values))
    league = compute_season_metrics([row]).league

    FORMULAS[key](replace(row, values=recording), league)

    assert recording.read == set(METRICS[key].inputs)


@pytest.mark.parametrize("rate", list(LeagueRate))
def test_each_league_rate_lists_the_columns_it_reads(rate: LeagueRate) -> None:
    for name in LEAGUE_RATE_INPUTS[rate]:
        blank = make_row(**{name.replace(".", "__"): None})
        assert compute_season_metrics([blank]).league.rows_skipped[rate] == 1, name


@pytest.mark.parametrize(
    ("source_table", "published", "stored"),
    [
        # Shares and shooting percentages are fractions.
        ("advanced", {"ts_pct": ".615", "fg3a_per_fga_pct": ".250"}, ["0.615", "0.25"]),
        ("shooting", {"pct_fga_00_03": ".270", "fg_pct_00_03": ".625"}, ["0.27", "0.625"]),
        ("shooting", {"pct_ast_fg3": ".800"}, ["0.8"]),
        ("per_game", {"fg_pct": ".440"}, ["0.44"]),
        # The advanced rate columns and the court shares are 0-100.
        ("advanced", {"ast_pct": "28.0", "usg_pct": "31.9", "stl_pct": "1.5"}, ["28.0", "31.9", "1.5"]),
        ("advanced", {"blk_pct": "4.5", "drb_pct": "24.0", "dbpm": "-0.5"}, ["4.5", "24.0", "-0.5"]),
        ("pbp", {"pct_1": "97", "pct_2": "3"}, ["97", "3"]),
    ],
)  # fmt: skip
def test_percentages_are_stored_in_the_unit_the_source_publishes(
    source_table: str, published: dict[str, str], stored: list[str]
) -> None:
    """The units every formula and threshold assumes, through the real conversions."""

    from nba_data.db.models import PlayerSeasonAdvanced

    numeric = PlayerSeasonAdvanced.__table__.c.ts_pct.type
    values = _normalized_values(published, source_table=source_table)

    assert [_convert_value(value, numeric) for value in values.values()] == [
        Decimal(value) for value in stored
    ]
