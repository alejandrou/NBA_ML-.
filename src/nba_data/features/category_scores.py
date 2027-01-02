"""One score per category: the weighted mean of a player's percentiles in a cohort.

The weights are the dictionary's. A metric without a percentile is left out of
the mean, and a score resting on less than half of its category's weight is null.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, localcontext

from nba_data.features.cohorts import Cohort, SeasonCohorts
from nba_data.features.dictionary import METRICS, MetricCategory
from nba_data.features.percentiles import MetricRank
from nba_data.features.player_season_metrics import ARITHMETIC, quantize

SCORE_QUANTUM = Decimal("0.01")

# Only the scored categories, and in each only the metrics that count.
CATEGORY_WEIGHTS: dict[MetricCategory, dict[str, Decimal]] = {
    category: weights
    for category in MetricCategory
    if (
        weights := {
            key: metric.weight
            for key, metric in METRICS.items()
            if metric.category is category and metric.weight
        }
    )
}


@dataclass(frozen=True)
class CategoryScore:
    # 0 to 100, like the percentiles it averages.
    score: Decimal | None
    # Weighted metrics that had a percentile, also when they were too few for a score.
    metrics_used: int


def category_score(
    percentiles: Mapping[str, Decimal], weights: Mapping[str, Decimal]
) -> CategoryScore:
    """`percentiles` holds only the metrics the player is ranked in."""

    used = [key for key, weight in weights.items() if weight and key in percentiles]
    if not used:
        return CategoryScore(None, 0)
    with localcontext(ARITHMETIC):
        weight = sum((weights[key] for key in used), Decimal(0))
        if 2 * weight < sum(weights.values()):
            return CategoryScore(None, len(used))
        total = sum((weights[key] * percentiles[key] for key in used), Decimal(0))
        return CategoryScore(quantize(total / weight, SCORE_QUANTUM), len(used))


def score_season(
    ranks: Mapping[str, Mapping[Cohort, Mapping[str, MetricRank]]], cohorts: SeasonCohorts
) -> dict[str, dict[Cohort, dict[MetricCategory, CategoryScore]]]:
    """Every qualified player's scores: by player id, then each cohort he is in, then category."""

    return {
        profile.player_id: {
            cohort: {
                category: category_score(
                    {
                        key: ranks[key][cohort][profile.player_id].percentile
                        for key in weights
                        if profile.player_id in ranks[key][cohort]
                    },
                    weights,
                )
                for category, weights in CATEGORY_WEIGHTS.items()
            }
            for cohort in profile.cohorts
        }
        for profile in cohorts.profiles
        if profile.qualified
    }
