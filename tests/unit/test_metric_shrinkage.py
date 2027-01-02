"""The shrinkage experiment: pairs, weighted loss, and the rule fixed on F8-027."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from decimal import Decimal, localcontext

import pytest
from metric_rows import make_row

from nba_data.domain.stat_dimensions import StatFamily
from nba_data.features.dictionary import LeagueRate
from nba_data.features.player_season_metrics import (
    SHRINKAGE_FG3,
    SHRINKAGE_FT,
    SHRINKAGE_RIM,
    PlayerSeasonInputs,
    compute_season_metrics,
    shrunk_rate,
)
from nba_data.features.shrinkage_evaluation import (
    CANDIDATE_PRIORS,
    FIT_SEASONS,
    HELD_OUT_SEASONS,
    SEASONS,
    SITE_PRIORS,
    Outcome,
    RatePair,
    choose_prior,
    evaluate_shrinkage,
    season_pairs,
    weighted_loss,
)

FG3, FT, RIM = LeagueRate.FG3, LeagueRate.FT, LeagueRate.RIM_FG


def _threes(player_id: str, makes: int | None, attempts: int) -> PlayerSeasonInputs:
    return make_row(player_id, totals__fg3=makes, totals__fg3a=attempts)


def _pair(makes: str, attempts: str, league: str, next_makes: str, next_attempts: str) -> RatePair:
    return RatePair(
        2000, "p", Decimal(makes), Decimal(attempts), Decimal(league),
        Decimal(next_makes), Decimal(next_attempts),
    )  # fmt: skip


def test_the_protocol_is_the_one_fixed_on_the_card() -> None:
    assert [int(prior) for prior in CANDIDATE_PRIORS] == [
        0, 10, 25, 50, 75, 100, 150, 200, 300, 400, 600,
    ]  # fmt: skip
    assert SITE_PRIORS == {FG3: 100, FT: 50, RIM: 50}
    assert list(FIT_SEASONS) == list(range(2000, 2023))
    assert list(HELD_OUT_SEASONS) == [2023, 2024, 2025]
    assert (SEASONS[0], SEASONS[-1]) == (2000, 2026)


def test_a_pair_joins_a_player_to_his_next_season_and_this_seasons_league_rate() -> None:
    rows = [_threes("a", 30, 100), _threes("b", 10, 100), _threes("gone", 20, 200)]
    next_rows = [_threes("new", 1, 2), _threes("b", 3, 10), _threes("a", 50, 125)]

    pairs = season_pairs(2004, rows, next_rows, FG3)

    # The player who left still counts in the league rate: 60 / 400.
    league = Decimal("0.15")
    assert pairs == [
        RatePair(2004, "a", Decimal(30), Decimal(100), league, Decimal(50), Decimal(125)),
        RatePair(2004, "b", Decimal(10), Decimal(100), league, Decimal(3), Decimal(10)),
    ]


def test_no_attempts_or_a_blank_in_either_season_forms_no_pair() -> None:
    rows = [_threes("a", 0, 0), _threes("b", 1, 4), _threes("c", None, 9), _threes("d", 1, 4)]
    next_rows = [_threes("a", 1, 4), _threes("b", 0, 0), _threes("c", 1, 4), _threes("d", None, 4)]

    assert season_pairs(2004, rows, next_rows, FG3) == []


def test_one_rim_attempt_counts_although_its_estimate_falls_short_of_one() -> None:
    row = make_row(totals__fga=3, shooting__pct_fga_0_3="0.333", shooting__fg_pct_0_3="1.000")

    (pair,) = season_pairs(2004, [row], [row], RIM)

    assert pair.attempts == pair.next_attempts == Decimal("0.999")


def test_a_player_listed_twice_is_refused() -> None:
    row = _threes("a", 1, 4)

    with pytest.raises(ValueError, match="a: player appears twice"):
        season_pairs(2004, [row], [row, row], FG3)


def test_the_loss_matches_a_hand_computed_example() -> None:
    pairs = [_pair("5", "10", "0.3", "4", "10"), _pair("2", "10", "0.3", "9", "30")]

    # K = 10 predicts 0.40 and 0.25 against 0.40 and 0.30: 30 × 0.0025 / 40.
    assert weighted_loss(pairs, Decimal(10)) == Decimal("0.001875")
    # K = 0 predicts the raw 0.5 and 0.2: (10 × 0.01 + 30 × 0.01) / 40.
    assert weighted_loss(pairs, Decimal(0)) == Decimal("0.01")


def test_a_repeating_league_rate_preserves_a_tie_across_priors() -> None:
    pairs = season_pairs(2000, [_threes("a", 1, 3)], [_threes("a", 1, 4)], FG3)

    losses = {prior: weighted_loss(pairs, prior) for prior in CANDIDATE_PRIORS}

    assert len(set(losses.values())) == 1
    assert choose_prior(losses, losses, SITE_PRIORS[FG3]).best == 0


def test_no_pairs_is_an_error_and_not_a_zero_loss() -> None:
    with pytest.raises(ValueError, match="no pairs"):
        weighted_loss([], Decimal(10))


def test_no_prior_is_the_raw_rate_and_a_huge_one_the_league_rate() -> None:
    makes, attempts, league = Decimal(7), Decimal(16), Decimal("0.35")

    assert shrunk_rate(makes, attempts, Decimal(0), league) == makes / attempts
    assert abs(shrunk_rate(makes, attempts, Decimal(10) ** 9, league) - league) < Decimal("1E-7")


@pytest.mark.parametrize(
    ("fit", "held_out", "best", "prior", "outcome"),
    [
        # Just under 99 % of the site's held-out loss.
        ({50: 3, 100: 2, 200: 1}, {50: 300, 100: 200, 200: "197.99"}, 200, 200, Outcome.ADOPT),
        # Exactly 99 % is not below it.
        ({50: 3, 100: 2, 200: 1}, {50: 300, 100: 200, 200: 198}, 200, 100, Outcome.KEEP_GAIN_TOO_SMALL),
        # The fit's choice does worse on seasons it never saw.
        ({50: 3, 100: 2, 200: 1}, {50: 300, 100: 200, 200: 201}, 200, 100, Outcome.KEEP_NO_HELD_OUT_GAIN),
        # A tie in the fit picks the smaller, whatever the held-out losses say.
        ({200: 1, 50: 1, 100: 2}, {50: 100, 100: 200, 200: 10}, 50, 50, Outcome.ADOPT),
        # A better held-out candidate that the fit did not choose changes nothing.
        ({50: 3, 100: 1, 200: 2}, {50: 300, 100: 200, 200: 10}, 100, 100, Outcome.KEEP_FIT_AGREES),
    ],
)  # fmt: skip
def test_the_rule(
    fit: dict[int, int],
    held_out: dict[int, int | str],
    best: int,
    prior: int,
    outcome: Outcome,
) -> None:
    decision = choose_prior(_decimals(fit), _decimals(held_out), Decimal(100))

    assert (decision.best, decision.prior, decision.outcome) == (best, prior, outcome)


def _decimals(losses: Mapping[int, int | str]) -> dict[Decimal, Decimal]:
    return {Decimal(prior): Decimal(loss) for prior, loss in losses.items()}


def _history(held_out_makes: tuple[int, int] = (36, 36)) -> dict[int, list[PlayerSeasonInputs]]:
    """Two shooters, 30 % and 42 % in odd directions each season, so the league rate predicts best.

    From 2024 the seasons hold `held_out_makes` instead.
    """

    seasons = {}
    for season in SEASONS:
        makes = (30, 42) if season % 2 else (42, 30)
        if season >= 2024:
            makes = held_out_makes
        seasons[season] = [_threes("a", makes[0], 100), _threes("b", makes[1], 100)]
    return seasons


def test_pure_noise_adopts_the_largest_prior() -> None:
    entry = evaluate_shrinkage(_history())["rates"]["fg3"]

    assert entry["pairs"] == {"fit": 46, "held_out": 6}
    assert entry["site_prior"] == 100
    assert (entry["best_fit_prior"], entry["prior"]) == (600, 600)
    assert entry["outcome"] == "adopt"
    assert list(entry["fit_losses"]) == list(entry["held_out_losses"])
    assert list(entry["fit_losses"]) == [str(prior) for prior in CANDIDATE_PRIORS]
    # Each raw rate misses the next one by 0.12.
    assert entry["fit_losses"]["0"] == "0.0144000000"


def test_the_held_out_seasons_never_choose_the_prior() -> None:
    """Shooters who repeat themselves from 2024 on favor no shrinkage at all."""

    noise = evaluate_shrinkage(_history())["rates"]["fg3"]
    # 2023's first shooter makes 30 of 100, and repeats it.
    repeated = evaluate_shrinkage(_history(held_out_makes=(30, 42)))["rates"]["fg3"]

    assert repeated["fit_losses"] == noise["fit_losses"]
    assert repeated["best_fit_prior"] == 600
    assert repeated["held_out_losses"]["0"] == "0.0000000000"
    assert (repeated["prior"], repeated["outcome"]) == (100, "keep_no_held_out_gain")


def test_the_report_splits_every_pair_by_decade_and_marks_the_rim_estimate() -> None:
    rates = evaluate_shrinkage(_history())["rates"]

    assert list(rates) == ["fg3", "ft", "rim_fg"]
    decades = rates["fg3"]["by_decade"]
    assert {name: entry["first_seasons"] for name, entry in decades.items()} == {
        "2000s": [2000, 2009], "2010s": [2010, 2019], "2020s": [2020, 2025],
    }  # fmt: skip
    assert [entry["pairs"] for entry in decades.values()] == [20, 20, 12]
    assert rates["fg3"]["attempts"] == rates["ft"]["attempts"] == "published"
    assert rates["rim_fg"]["attempts"].startswith("estimated")


def test_blank_rows_are_counted() -> None:
    seasons = _history()
    seasons[2010] = [*seasons[2010], _threes("blank", None, 50)]
    seasons[2026] = [*seasons[2026], make_row("noshots", missing=[StatFamily.SHOOTING])]

    rates = evaluate_shrinkage(seasons)["rates"]

    assert {rate: entry["rows_skipped"] for rate, entry in rates.items()} == {
        "fg3": 1, "ft": 0, "rim_fg": 1,
    }  # fmt: skip


@pytest.mark.parametrize("season", [2000, 2013, 2026])
def test_a_season_without_rows_stops_the_evaluation(season: int) -> None:
    seasons = _history()
    seasons[season] = []

    with pytest.raises(ValueError, match=rf"\[{season}\]"):
        evaluate_shrinkage(seasons)


def test_a_season_that_gives_no_pairs_for_a_rate_stops_the_evaluation() -> None:
    seasons = _history()
    seasons[2013] = [make_row(name, missing=[StatFamily.SHOOTING]) for name in ("a", "b")]

    with pytest.raises(ValueError, match=r"rim_fg: no player pairs .*\[2012, 2013\]"):
        evaluate_shrinkage(seasons)


def test_two_runs_give_the_same_bytes_whatever_the_order_or_the_ambient_precision() -> None:
    def text(seasons: Mapping[int, Sequence[PlayerSeasonInputs]]) -> str:
        return json.dumps(evaluate_shrinkage(seasons))

    first = text(_history())
    with localcontext() as context:
        context.prec = 3
        second = text({season: rows[::-1] for season, rows in _history().items()})

    assert first == second


def test_the_metric_uses_the_formula_and_league_rate_the_experiment_measured() -> None:
    rows = [_threes("a", 30, 100), _threes("b", 10, 60)]
    season = compute_season_metrics(rows)
    (pair, _) = season_pairs(2004, rows, rows, FG3)

    predicted = shrunk_rate(pair.makes, pair.attempts, SHRINKAGE_FG3, pair.league_rate)

    assert season.players["a"]["fg3"].value == predicted.quantize(Decimal("0.0001"))
    assert {SHRINKAGE_FG3, SHRINKAGE_FT, SHRINKAGE_RIM} <= set(CANDIDATE_PRIORS)
