"""Hand-built player-season rows for the metric tests, in the units the source publishes."""

from __future__ import annotations

from collections.abc import Collection
from decimal import Decimal

from nba_data.domain.stat_dimensions import StatFamily
from nba_data.features.player_season_inputs import INPUT_COLUMNS
from nba_data.features.player_season_metrics import PlayerSeasonInputs

STAR = {
    "totals.g": "70", "totals.mp": "2400", "totals.pts": "1580",
    "totals.fga": "1200", "totals.fg2": "400", "totals.fg3": "160", "totals.fg3a": "400",
    "totals.ft": "300", "totals.fta": "360",
    "per_poss.pts_per_poss": "30.0", "per_poss.fg3a_per_poss": "8.0",
    "per_poss.fg2_per_poss": "8.0", "per_poss.fg3_per_poss": "3.0",
    "per_poss.ast_per_poss": "9.0", "per_poss.drtg": "112",
    "advanced.ts_pct": "0.600", "advanced.fg3a_per_fga_pct": "0.333",
    "advanced.fta_per_fga_pct": "0.300", "advanced.usg_pct": "28.0", "advanced.ast_pct": "30.0",
    "advanced.tov_pct": "11.5", "advanced.stl_pct": "1.8", "advanced.blk_pct": "1.2",
    "advanced.orb_pct": "3.0", "advanced.drb_pct": "15.0", "advanced.dws": "3.5",
    "advanced.ws_per_48": "0.180", "advanced.dbpm": "0.8", "advanced.bpm": "6.5",
    "advanced.vorp": "5.2",
    "shooting.pct_fga_0_3": "0.250", "shooting.fg_pct_0_3": "0.700",
    "shooting.pct_ast_fg2": "0.400", "shooting.pct_ast_fg3": "0.700",
    "shooting.pct_fg3a_corner3": "0.200",
    "pbp.pct_pg": "60", "pbp.pct_sg": "30", "pbp.pct_sf": "10", "pbp.pct_pf": "0",
    "pbp.pct_c": "0", "pbp.net_plus_minus": "7.4",
    "per_game.pts_per_game": "22.6", "per_game.trb_per_game": "5.1",
    "per_game.ast_per_game": "6.8", "per_game.stl_per_game": "1.3",
    "per_game.blk_per_game": "0.4", "per_game.tov_per_game": "2.9",
    "per_game.mp_per_game": "34.3", "per_game.fg_pct": "0.467", "per_game.fg3_pct": "0.400",
    "per_game.ft_pct": "0.833",
}  # fmt: skip

# Only what a league rate reads differs from the star.
RESERVE = STAR | {
    "totals.g": "82", "totals.mp": "1000", "totals.pts": "380",
    "totals.fga": "400", "totals.fg2": "150", "totals.fg3": "10", "totals.fg3a": "50",
    "totals.ft": "50", "totals.fta": "100",
    "shooting.pct_fga_0_3": "0.500", "shooting.fg_pct_0_3": "0.600",
}  # fmt: skip


def make_row(
    player_id: str = "star01",
    base: dict[str, str] = STAR,
    *,
    missing: Collection[StatFamily] = (),
    listed_position: str | None = "PG",
    **changes: str | int | None,
) -> PlayerSeasonInputs:
    """`changes` are written `family__column`; `None` is a blank cell."""

    values: dict[str, Decimal | None] = {name: Decimal(base[name]) for name in INPUT_COLUMNS}
    for name, value in changes.items():
        column = name.replace("__", ".", 1)
        assert column in values, column
        values[column] = None if value is None else Decimal(value)
    for column in values:
        if column.split(".")[0] in missing:
            values[column] = None
    return PlayerSeasonInputs(
        player_id=player_id,
        families=frozenset(StatFamily) - frozenset(missing),
        values=values,
        listed_position=listed_position,
    )
