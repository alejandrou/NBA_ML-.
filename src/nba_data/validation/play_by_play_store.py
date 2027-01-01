"""Read-only audit of the stored event feeds.

It counts rows itself instead of trusting a feed's declared counts, and it reports the
lineup gate apart from structural integrity: a feed can be stored correctly and still
fail to reproduce its game's published plus-minus.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Connection, text

from nba_data.scraping.loaders.espn_play_by_play import ADAPTER, FIRST_SEASON_END_YEAR
from nba_data.scraping.snapshot_cache import CURRENT_SEASON_END_YEAR

# At most this share of published plus-minus lines may fail to reproduce before lineup
# data feeds impact features (owner decision, 2026-11-06).
IMPACT_GATE = 0.02

_SEASONS = """
WITH event_rows AS (
    SELECT feed_id, count(*) AS n, min(sequence) AS first, max(sequence) AS last,
           sum(points) FILTER (WHERE side = 'home') AS home,
           sum(points) FILTER (WHERE side = 'visitor') AS visitor
    FROM stats.play_by_play_events GROUP BY feed_id
), people AS (
    SELECT feed_id, count(*) AS n, count(*) FILTER (WHERE player_id IS NULL) AS unresolved
    FROM stats.play_by_play_participants GROUP BY feed_id
), starters AS (
    SELECT feed_id, count(*) AS n, count(*) FILTER (WHERE size <> 5) AS wrong
    FROM (SELECT feed_id, count(*) AS size FROM stats.play_by_play_period_lineups
          GROUP BY feed_id, period, team_season_id) grouped
    GROUP BY feed_id
), published AS (
    SELECT game_id, count(*) AS n, bool_or(plus_minus <> 0) AS has_signal
    FROM stats.player_game_totals
    WHERE participation = 'played' AND plus_minus IS NOT NULL GROUP BY game_id
)
SELECT s.season_year AS season,
       count(*) AS final_games,
       count(f.id) AS feeds,
       count(*) FILTER (WHERE f.adapter_version <> :adapter) AS old_adapter,
       count(*) FILTER (WHERE f.id IS NOT NULL AND (e.n IS DISTINCT FROM f.event_count
           OR e.first <> 1 OR e.last <> f.event_count)) AS wrong_event_rows,
       count(*) FILTER (WHERE f.id IS NOT NULL
           AND (coalesce(e.home, 0), coalesce(e.visitor, 0))
           <> (f.home_event_points, f.visitor_event_points)) AS wrong_event_points,
       coalesce(sum(t.wrong), 0) AS wrong_starter_groups,
       count(*) FILTER (WHERE f.reconciliation_status IN ('reconciled', 'plus_minus_mismatch')
           AND coalesce(t.n, 0) <> 2 * f.period_count) AS missing_starter_groups,
       count(*) FILTER (WHERE f.id IS NOT NULL AND f.plus_minus_compared <>
           CASE WHEN b.has_signal THEN b.n ELSE 0 END) AS wrong_comparison_counts,
       coalesce(sum(e.n), 0) AS events,
       coalesce(sum(p.n), 0) AS participants,
       coalesce(sum(p.unresolved), 0) AS unresolved_participants,
       coalesce(sum(t.n), 0) AS starter_groups,
       coalesce(sum(f.period_count) * 2, 0) AS expected_starter_groups,
       count(*) FILTER (WHERE f.id IS NOT NULL
           AND (f.home_event_points, f.visitor_event_points)
           IS DISTINCT FROM (h.pts, v.pts)) AS incomplete_scoring,
       count(*) FILTER (WHERE f.reconciliation_status = 'reconciled') AS reconciled,
       count(*) FILTER (WHERE f.reconciliation_status = 'plus_minus_mismatch')
           AS plus_minus_mismatch,
       count(*) FILTER (WHERE f.reconciliation_status = 'contradicted') AS contradicted,
       count(*) FILTER (WHERE f.reconciliation_status = 'unverified') AS unverified,
       coalesce(sum(b.n) FILTER (WHERE f.id IS NOT NULL), 0) AS published_lines,
       coalesce(sum(f.plus_minus_compared), 0) AS compared_lines,
       coalesce(sum(f.plus_minus_exact), 0) AS exact_lines
FROM core.games g
JOIN core.seasons s ON s.id = g.season_id
LEFT JOIN stats.play_by_play_feeds f ON f.game_id = g.id AND f.is_current
LEFT JOIN event_rows e ON e.feed_id = f.id
LEFT JOIN people p ON p.feed_id = f.id
LEFT JOIN starters t ON t.feed_id = f.id
LEFT JOIN published b ON b.game_id = g.id
LEFT JOIN stats.team_game_totals h ON h.game_id = g.id AND h.is_home
LEFT JOIN stats.team_game_totals v ON v.game_id = g.id AND NOT v.is_home
WHERE s.season_year >= :first AND s.league = 'NBA' AND g.status = 'final'
  AND g.game_type IN ('regular_season', 'cup_final')
GROUP BY s.season_year ORDER BY s.season_year
"""

_DEFECTS = (
    "old_adapter",
    "wrong_event_rows",
    "wrong_event_points",
    "wrong_starter_groups",
    "missing_starter_groups",
    "wrong_comparison_counts",
)


def _gate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    compared = sum(row["compared_lines"] for row in rows)
    failing = compared - sum(row["exact_lines"] for row in rows)
    published = sum(row["published_lines"] for row in rows)
    share = failing / compared if compared else None
    return {
        "threshold": IMPACT_GATE,
        "published_lines": published,
        "not_compared_lines": published - compared,
        "compared_lines": compared,
        "failing_lines": failing,
        "failing_share": None if share is None else round(share, 5),
        "passed": (
            share is not None
            and share <= IMPACT_GATE
            and not any(row[key] for row in rows for key in _DEFECTS)
        ),
    }


def audit_play_by_play(connection: Connection) -> dict[str, Any]:
    """Return per-season counts, structural problems, and the lineup gate.

    A finished season without a feed for every final game is a problem. The season in
    progress only reports its gap, because new games reach the archive later.
    """
    rows = [
        {key: int(value) for key, value in row.items()}
        for row in connection.execute(
            text(_SEASONS), {"adapter": ADAPTER, "first": FIRST_SEASON_END_YEAR}
        ).mappings()
    ]
    problems = []
    finished = range(FIRST_SEASON_END_YEAR, CURRENT_SEASON_END_YEAR)
    for year in sorted(set(finished) - {row["season"] for row in rows}):
        problems.append(f"{year}: no final game is stored")
    for row in rows:
        gap = row["final_games"] - row["feeds"]
        if gap and row["season"] in finished:
            problems.append(f"{row['season']}: {gap} final games have no current feed")
        problems.extend(f"{row['season']}: {row[key]} {key}" for key in _DEFECTS if row[key])
        row["games_without_feed"] = gap
        gate = _gate([row])
        row["failing_share"] = gate["failing_share"]
    return {
        "passed": not problems,
        "problems": problems,
        "adapter_version": ADAPTER,
        "impact_gate": _gate(rows),
        "seasons": rows,
    }
