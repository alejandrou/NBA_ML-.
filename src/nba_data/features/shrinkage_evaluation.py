"""Which shrinkage prior best predicts a player's next season.

The candidates, the pairs, the seasons, the loss, and the rule were all fixed on
F8-027 before any result existed. The held-out pairs choose nothing: they only
decide whether the fit's choice replaces the constant it is measured against.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, localcontext
from enum import StrEnum
from typing import Any

from nba_data.domain.stat_dimensions import SeasonType
from nba_data.features.dictionary import LeagueRate
from nba_data.features.player_season_metrics import (
    ARITHMETIC,
    PLAYER_METRICS_DEFINITION_VERSION,
    PlayerSeasonInputs,
    league_rates,
    quantize,
    rate_parts,
    shrunk_rate,
)

CANDIDATE_PRIORS = tuple(
    Decimal(attempts) for attempts in (0, 10, 25, 50, 75, 100, 150, 200, 300, 400, 600)
)
# What Spreadsheet Sports uses. Not read from the metric's own constants, which
# this evaluation may change: a rerun must compare against the same thing.
SITE_PRIORS = {
    LeagueRate.FG3: Decimal(100),
    LeagueRate.FT: Decimal(50),
    LeagueRate.RIM_FG: Decimal(50),
}
# The first season of each pair; its second is the one after.
FIT_SEASONS = range(2000, 2023)
HELD_OUT_SEASONS = range(2023, 2026)
SEASONS = range(FIT_SEASONS.start, HELD_OUT_SEASONS.stop + 1)
# Adopt only for a held-out loss under this share of the site constant's.
ADOPT_BELOW = Decimal("0.99")

LOSS_QUANTUM = Decimal("1E-10")

_PUBLISHED_ATTEMPTS = "published"
_ATTEMPTS = {
    LeagueRate.RIM_FG: (
        "estimated as FGA × share of FGA at 0-3 ft, a share published to three places; "
        "not rounded to whole shots"
    )
}


@dataclass(frozen=True)
class RatePair:
    """One player's makes and attempts in a season and in the next."""

    season: int
    player_id: str
    makes: Decimal
    attempts: Decimal
    league_rate: Decimal
    next_makes: Decimal
    next_attempts: Decimal


class Outcome(StrEnum):
    ADOPT = "adopt"
    KEEP_FIT_AGREES = "keep_fit_agrees"
    KEEP_GAIN_TOO_SMALL = "keep_gain_too_small"
    KEEP_NO_HELD_OUT_GAIN = "keep_no_held_out_gain"


@dataclass(frozen=True)
class Decision:
    # The candidate with the lowest fit loss.
    best: Decimal
    # What the metric uses: `best` or the site's constant.
    prior: Decimal
    outcome: Outcome


def season_pairs(
    season: int,
    rows: Sequence[PlayerSeasonInputs],
    next_rows: Sequence[PlayerSeasonInputs],
    rate: LeagueRate,
) -> list[RatePair]:
    """One pair per player with attempts in both seasons.

    Any attempts above zero count, as in the metric: one rim attempt out of three
    shots is estimated as 0.999.
    """

    current, following = _attempted(rows, rate), _attempted(next_rows, rate)
    league_rate = league_rates(rows).rates[rate]
    if league_rate is None:
        return []
    return [
        RatePair(season, player_id, *current[player_id], league_rate, *following[player_id])
        for player_id in sorted(current.keys() & following.keys())
    ]


def weighted_loss(pairs: Sequence[RatePair], prior: Decimal) -> Decimal:
    """Mean squared error of the next season's raw rate, weighted by its attempts."""

    if not pairs:
        raise ValueError("no pairs to score")
    total = weight = Decimal(0)
    for pair in pairs:
        predicted = shrunk_rate(pair.makes, pair.attempts, prior, pair.league_rate)
        error = predicted - pair.next_makes / pair.next_attempts
        total += pair.next_attempts * error * error
        weight += pair.next_attempts
    return total / weight


def choose_prior(
    fit_losses: Mapping[Decimal, Decimal],
    held_out_losses: Mapping[Decimal, Decimal],
    site_prior: Decimal,
) -> Decision:
    """The fit's best candidate (the smaller on a tie), if it also clears the held-out margin."""

    best = _lowest(fit_losses)
    if best == site_prior:
        return Decision(best, site_prior, Outcome.KEEP_FIT_AGREES)
    if held_out_losses[best] < ADOPT_BELOW * held_out_losses[site_prior]:
        return Decision(best, best, Outcome.ADOPT)
    if held_out_losses[best] < held_out_losses[site_prior]:
        return Decision(best, site_prior, Outcome.KEEP_GAIN_TOO_SMALL)
    return Decision(best, site_prior, Outcome.KEEP_NO_HELD_OUT_GAIN)


def evaluate_shrinkage(seasons: Mapping[int, Sequence[PlayerSeasonInputs]]) -> dict[str, Any]:
    """The whole experiment over the regular-season rows of every season in `SEASONS`."""

    empty = [season for season in SEASONS if not seasons.get(season)]
    if empty:
        raise ValueError(f"no regular aggregate rows for the seasons ending in {empty}")
    with localcontext(ARITHMETIC):
        return {
            "definition_version": PLAYER_METRICS_DEFINITION_VERSION,
            "season_type": SeasonType.REGULAR.value,
            "pair_first_seasons": {
                "fit": [FIT_SEASONS[0], FIT_SEASONS[-1]],
                "held_out": [HELD_OUT_SEASONS[0], HELD_OUT_SEASONS[-1]],
            },
            "loss": "squared error of the next season's raw rate, weighted by its attempts",
            "adopt_below": str(ADOPT_BELOW),
            "rates": {rate.value: _evaluate_rate(seasons, rate) for rate in SITE_PRIORS},
        }


def _evaluate_rate(
    seasons: Mapping[int, Sequence[PlayerSeasonInputs]], rate: LeagueRate
) -> dict[str, Any]:
    by_season = {
        season: season_pairs(season, seasons[season], seasons[season + 1], rate)
        for season in (*FIT_SEASONS, *HELD_OUT_SEASONS)
    }
    empty = [season for season, members in by_season.items() if not members]
    if empty:
        raise ValueError(f"{rate}: no player pairs from the seasons ending in {empty}")
    fit = [pair for season in FIT_SEASONS for pair in by_season[season]]
    held_out = [pair for season in HELD_OUT_SEASONS for pair in by_season[season]]
    fit_losses, held_out_losses = _losses(fit), _losses(held_out)
    site = SITE_PRIORS[rate]
    decision = choose_prior(fit_losses, held_out_losses, site)

    decades: dict[int, list[RatePair]] = {}
    for season, members in by_season.items():
        decades.setdefault(season // 10 * 10, []).extend(members)
    return {
        "attempts": _ATTEMPTS.get(rate, _PUBLISHED_ATTEMPTS),
        "rows_skipped": sum(
            rate_parts(row, rate) is None for season in SEASONS for row in seasons[season]
        ),
        "pairs": {"fit": len(fit), "held_out": len(held_out)},
        "site_prior": int(site),
        "best_fit_prior": int(decision.best),
        "outcome": decision.outcome.value,
        "prior": int(decision.prior),
        "fit_losses": _loss_text(fit_losses),
        "held_out_losses": _loss_text(held_out_losses),
        # Fit and held-out pairs together. Describes; decides nothing.
        "by_decade": {f"{decade}s": _decade(members) for decade, members in decades.items()},
    }


def _decade(pairs: Sequence[RatePair]) -> dict[str, Any]:
    losses = _losses(pairs)
    return {
        "first_seasons": [pairs[0].season, pairs[-1].season],
        "pairs": len(pairs),
        "best_prior": int(_lowest(losses)),
        "losses": _loss_text(losses),
    }


def _attempted(
    rows: Sequence[PlayerSeasonInputs], rate: LeagueRate
) -> dict[str, tuple[Decimal, Decimal]]:
    """Makes and attempts by player, without the blank rows and those with no attempts."""

    players: dict[str, tuple[Decimal, Decimal]] = {}
    seen: set[str] = set()
    for row in rows:
        if row.player_id in seen:
            raise ValueError(f"{row.player_id}: player appears twice")
        seen.add(row.player_id)
        parts = rate_parts(row, rate)
        if parts is not None and parts[1] > 0:
            players[row.player_id] = parts
    return players


def _losses(pairs: Sequence[RatePair]) -> dict[Decimal, Decimal]:
    return {prior: weighted_loss(pairs, prior) for prior in CANDIDATE_PRIORS}


def _lowest(losses: Mapping[Decimal, Decimal]) -> Decimal:
    return min(losses, key=lambda prior: (losses[prior], prior))


def _loss_text(losses: Mapping[Decimal, Decimal]) -> dict[str, str]:
    return {str(prior): f"{quantize(loss, LOSS_QUANTUM):f}" for prior, loss in losses.items()}
