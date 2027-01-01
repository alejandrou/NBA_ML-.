"""Midrank percentiles and ranks of a metric inside a cohort."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, localcontext

from nba_data.features.cohorts import Cohort, SeasonCohorts
from nba_data.features.dictionary import METRICS, Direction
from nba_data.features.player_season_metrics import ARITHMETIC, SeasonMetrics, quantize

# Fewer players with a value than this, and the metric gets no ranks there.
MINIMUM_COHORT = 20
PERCENTILE_QUANTUM = Decimal("0.01")


@dataclass(frozen=True)
class MetricRank:
    percentile: Decimal
    # 1 is the best; for a neutral metric, the highest. Ties share a rank.
    rank: int
    # Players ranked: the cohort's qualified players who have a value.
    cohort_n: int


def rank_values(values: Mapping[str, Decimal], direction: Direction) -> dict[str, MetricRank]:
    """`100 × (worse + 0.5 × tied) / n`, where `tied` counts the player himself."""

    n = len(values)
    if n < MINIMUM_COHORT:
        return {}
    ordered = sorted(values.values())
    ranks = {}
    with localcontext(ARITHMETIC):
        for player_id, value in values.items():
            lower = bisect_left(ordered, value)
            tied = bisect_right(ordered, value) - lower
            higher = n - lower - tied
            worse, better = (higher, lower) if direction is Direction.LOWER else (lower, higher)
            percentile = Decimal(100 * worse + 50 * tied) / n
            ranks[player_id] = MetricRank(quantize(percentile, PERCENTILE_QUANTUM), better + 1, n)
    return ranks


def rank_season(
    metrics: SeasonMetrics, cohorts: SeasonCohorts
) -> dict[str, dict[Cohort, dict[str, MetricRank]]]:
    """Every rank of the season: by metric key, then cohort, then player id."""

    members: dict[Cohort, list[str]] = {cohort: [] for cohort in Cohort}
    for profile in cohorts.profiles:
        for cohort in profile.cohorts:
            members[cohort].append(profile.player_id)
    return {
        key: {
            cohort: rank_values(
                {
                    player_id: value
                    for player_id in player_ids
                    if (value := metrics.players[player_id][key].value) is not None
                },
                definition.direction,
            )
            for cohort, player_ids in members.items()
        }
        for key, definition in METRICS.items()
    }
