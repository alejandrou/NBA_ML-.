"""The JSON report of one season's metrics: coverage, nulls, and extremes.

No timestamp, and every number a string or an integer, so the same rows always
give the same bytes.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from decimal import Decimal
from typing import Any

from nba_data.domain.stat_dimensions import SeasonType, StatFamily
from nba_data.features.cohorts import Cohort, build_cohorts
from nba_data.features.dictionary import METRICS
from nba_data.features.percentiles import MetricRank, rank_season
from nba_data.features.player_season_metrics import (
    MetricValue,
    NullReason,
    PlayerSeasonInputs,
    compute_season_metrics,
    quantize,
)

EXTREMES = 5


def build_player_metrics_report(
    rows: Sequence[PlayerSeasonInputs], *, season_year: int, season_type: SeasonType
) -> dict[str, Any]:
    if not rows:
        raise ValueError(f"no {season_type} aggregate rows for the season ending in {season_year}")
    metrics = compute_season_metrics(rows)
    cohorts = build_cohorts(rows, season_type)
    ranks = rank_season(metrics, cohorts)
    qualified = [profile for profile in cohorts.profiles if profile.qualified]
    members = Counter(cohort for profile in qualified for cohort in profile.cohorts)

    return {
        "definition_version": metrics.version,
        "season": season_year,
        "season_type": season_type.value,
        "player_rows": len(rows),
        "missing_family_rows": {
            family.value: sum(family not in row.families for row in rows) for family in StatFamily
        },
        "most_games": cohorts.most_games,
        "season_games": cohorts.season_games,
        "qualification_minutes": cohorts.qualification_minutes,
        "qualified_players": len(qualified),
        "cohort_sizes": {cohort.value: members[cohort] for cohort in Cohort},
        "position_sources": dict(
            sorted(
                Counter(
                    profile.position.source.value if profile.position else "none"
                    for profile in cohorts.profiles
                ).items()
            )
        ),
        "league_rates": {
            rate.value: {
                "value": None if value is None else str(quantize(value)),
                "rows_skipped": metrics.league.rows_skipped[rate],
            }
            for rate, value in metrics.league.rates.items()
        },
        "metrics": {
            key: {
                "nulls": _nulls(metrics.players, key, metrics.players),
                "qualified_nulls": _nulls(
                    metrics.players, key, [profile.player_id for profile in qualified]
                ),
                **_extremes(metrics.players, key, ranks[key][Cohort.LEAGUE]),
            }
            for key in METRICS
        },
    }


def _nulls(
    players: Mapping[str, Mapping[str, MetricValue]], key: str, player_ids: Collection[str]
) -> dict[str, int]:
    counts = Counter(players[player_id][key].null_reason for player_id in player_ids)
    return {reason.value: counts[reason] for reason in NullReason}


def _extremes(
    players: Mapping[str, Mapping[str, MetricValue]], key: str, ranks: Mapping[str, MetricRank]
) -> dict[str, list[dict[str, Any]]]:
    """The first and last of the league cohort; empty when it has no ranks."""

    def entry(player_id: str) -> dict[str, Any]:
        value = players[player_id][key].value
        assert isinstance(value, Decimal)
        return {
            "player_id": player_id,
            "value": str(value),
            "rank": ranks[player_id].rank,
            "percentile": str(ranks[player_id].percentile),
        }

    best_first = sorted(ranks, key=lambda player_id: (ranks[player_id].rank, player_id))
    worst_first = sorted(ranks, key=lambda player_id: (-ranks[player_id].rank, player_id))
    return {
        "top": [entry(player_id) for player_id in best_first[:EXTREMES]],
        "bottom": [entry(player_id) for player_id in worst_first[:EXTREMES]],
    }
