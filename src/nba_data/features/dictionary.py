"""What each player-season metric and role is, in words.

The 37 metrics are those of `player-season-metrics-v1`, their category weights
included; the roles are those of `player-roles-v1`, whose rules are in `roles.py`.

Text and units only; the arithmetic is `player_season_metrics.FORMULAS`, under
the same keys. An input is written `family.column`, the column of that family's
official aggregate table, in the unit the source publishes: shooting shares and
percentages are fractions (`0.615`), while the `advanced` rate columns
(`ast_pct`, `usg_pct`, ...) and the court shares are 0-100 (`28.0`).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum


class MetricCategory(StrEnum):
    SCORING = "scoring"
    SHOOTING = "shooting"
    CREATION = "creation"
    DEFENSE = "defense"
    INTERIOR = "interior"
    IMPACT = "impact"
    BOX = "box"


class Direction(StrEnum):
    HIGHER = "higher"
    LOWER = "lower"
    # Describes style, not quality. Ranked by value, like `HIGHER`.
    NEUTRAL = "neutral"


class MetricUnit(StrEnum):
    FRACTION = "fraction"
    PERCENT = "percent"
    RATIO = "ratio"
    PER_GAME = "per_game"
    PER_48_MINUTES = "per_48_minutes"
    PER_75_POSSESSIONS = "per_75_possessions"
    PER_100_POSSESSIONS = "per_100_possessions"
    PER_100_TEAM_POSSESSIONS = "per_100_team_possessions"


class LeagueRate(StrEnum):
    """A season-wide rate a formula compares with or shrinks toward."""

    TS = "ts"
    FG3 = "fg3"
    FT = "ft"
    RIM_FG = "rim_fg"


@dataclass(frozen=True)
class MetricDefinition:
    key: str
    category: MetricCategory
    label: str
    description: str
    formula: str
    unit: MetricUnit
    direction: Direction
    # Places to show, in the stored unit. Values are always stored with four.
    decimals: int
    display_order: int
    # The player's own columns. What a league rate reads is `LEAGUE_RATE_INPUTS`.
    inputs: tuple[str, ...]
    # What it counts for in its category's score; zero keeps it out.
    weight: Decimal
    league_rate: LeagueRate | None = None


_S = MetricCategory
_U = MetricUnit
_HIGHER, _LOWER, _NEUTRAL = Direction.HIGHER, Direction.LOWER, Direction.NEUTRAL

# Category, key, label, description, formula, unit, direction, decimals, inputs, league rate.
_ENTRIES: tuple[
    tuple[
        MetricCategory,
        str,
        str,
        str,
        str,
        MetricUnit,
        Direction,
        int,
        tuple[str, ...],
        LeagueRate | None,
    ],
    ...,
] = (
    (
        _S.SCORING, "pts75", "Points per 75 possessions",
        "Points scored per 75 possessions on the floor, about one full game for a starter.",
        "0.75 × points per 100 possessions",
        _U.PER_75_POSSESSIONS, _HIGHER, 1, ("per_poss.pts_per_poss",), None,
    ),
    (
        _S.SCORING, "ts", "True shooting",
        "Scoring efficiency counting twos, threes, and free throws together.",
        "points / (2 × (FGA + 0.44 × FTA)), as published",
        _U.FRACTION, _HIGHER, 3, ("advanced.ts_pct",), None,
    ),
    (
        _S.SCORING, "rts", "Relative true shooting",
        "True shooting above or below the league's that season.",
        "true shooting − league true shooting",
        _U.FRACTION, _HIGHER, 3, ("advanced.ts_pct",), LeagueRate.TS,
    ),
    (
        _S.SCORING, "rim_fg", "Rim accuracy (adjusted)",
        "Share of shots within three feet that go in, pulled toward the league rate, more the fewer he takes.",
        "(rim makes + K × league rim FG%) / (rim attempts + K); rim attempts = FGA × share of FGA at 0-3 ft",
        _U.FRACTION, _HIGHER, 3,
        ("totals.fga", "shooting.pct_fga_0_3", "shooting.fg_pct_0_3"), LeagueRate.RIM_FG,
    ),
    (
        _S.SCORING, "rim_rate", "Rim rate",
        "Share of his shots taken within three feet of the basket.",
        "share of FGA at 0-3 ft, as published",
        _U.FRACTION, _NEUTRAL, 3, ("shooting.pct_fga_0_3",), None,
    ),
    (
        _S.SCORING, "ftr", "Free-throw rate",
        "Free throws attempted for every field goal attempted.",
        "FTA / FGA, as published",
        _U.RATIO, _HIGHER, 3, ("advanced.fta_per_fga_pct",), None,
    ),
    (
        _S.SHOOTING, "fg3", "Three-point accuracy (adjusted)",
        "Share of threes that go in, pulled toward the league rate, more the fewer he takes.",
        "(3P + K × league 3P%) / (3PA + K)",
        _U.FRACTION, _HIGHER, 3, ("totals.fg3", "totals.fg3a"), LeagueRate.FG3,
    ),
    (
        _S.SHOOTING, "fg3a75", "Threes attempted per 75 possessions",
        "Three-point shots taken per 75 possessions on the floor.",
        "0.75 × 3PA per 100 possessions",
        _U.PER_75_POSSESSIONS, _HIGHER, 1, ("per_poss.fg3a_per_poss",), None,
    ),
    (
        _S.SHOOTING, "fg3r", "Three-point rate",
        "Share of his shots that are threes.",
        "3PA / FGA, as published",
        _U.FRACTION, _NEUTRAL, 3, ("advanced.fg3a_per_fga_pct",), None,
    ),
    (
        _S.SHOOTING, "corner3", "Corner share of threes",
        "Share of his threes taken from the corners.",
        "share of 3PA from the corners, as published",
        _U.FRACTION, _NEUTRAL, 3, ("shooting.pct_fg3a_corner3",), None,
    ),
    (
        _S.SHOOTING, "ft", "Free-throw accuracy (adjusted)",
        "Share of free throws that go in, pulled toward the league rate, more the fewer he takes.",
        "(FT + K × league FT%) / (FTA + K)",
        _U.FRACTION, _HIGHER, 3, ("totals.ft", "totals.fta"), LeagueRate.FT,
    ),
    (
        _S.CREATION, "sce75", "Shots created per 75 possessions",
        "Baskets he makes without an assist plus the assists he gives, per 75 possessions.",
        "0.75 × (2P × (1 − assisted share of 2P) + 3P × (1 − assisted share of 3P) + AST), per 100 possessions",
        _U.PER_75_POSSESSIONS, _HIGHER, 1,
        (
            "per_poss.fg2_per_poss", "shooting.pct_ast_fg2",
            "per_poss.fg3_per_poss", "shooting.pct_ast_fg3",
            "per_poss.ast_per_poss",
        ),
        None,
    ),
    (
        _S.CREATION, "load", "Offensive load",
        "How much of the offense runs through him, shooting or passing.",
        "(USG% + AST%) / 2",
        _U.PERCENT, _HIGHER, 1, ("advanced.usg_pct", "advanced.ast_pct"), None,
    ),
    (
        _S.CREATION, "ast", "Assist percentage",
        "Share of teammates' baskets he assisted while on the floor.",
        "AST%, as published",
        _U.PERCENT, _HIGHER, 1, ("advanced.ast_pct",), None,
    ),
    (
        _S.CREATION, "unast", "Unassisted share of baskets",
        "Share of his made shots that came without an assist.",
        "1 − (2P × assisted share of 2P + 3P × assisted share of 3P) / (2P + 3P)",
        _U.FRACTION, _HIGHER, 3,
        ("totals.fg2", "shooting.pct_ast_fg2", "totals.fg3", "shooting.pct_ast_fg3"), None,
    ),
    (
        _S.CREATION, "tov", "Turnover percentage",
        "Turnovers for every 100 plays he finishes; lower is better.",
        "TOV%, as published",
        _U.PERCENT, _LOWER, 1, ("advanced.tov_pct",), None,
    ),
    (
        _S.DEFENSE, "stl", "Steal percentage",
        "Share of opponent possessions that end in his steal while on the floor.",
        "STL%, as published",
        _U.PERCENT, _HIGHER, 1, ("advanced.stl_pct",), None,
    ),
    (
        _S.DEFENSE, "dbpm", "Defensive box plus-minus",
        "Estimated defensive points per 100 possessions above an average player, from the box score.",
        "DBPM, as published",
        _U.PER_100_POSSESSIONS, _HIGHER, 1, ("advanced.dbpm",), None,
    ),
    (
        _S.DEFENSE, "dws48", "Defensive win shares per 48 minutes",
        "Estimated wins from his defense for every 48 minutes played.",
        "defensive win shares × 48 / minutes",
        _U.PER_48_MINUTES, _HIGHER, 3, ("advanced.dws", "totals.mp"), None,
    ),
    (
        _S.DEFENSE, "drtg", "Defensive rating",
        "Estimated points allowed per 100 possessions; lower is better, and his team's defense weighs heavily.",
        "DRtg, as published",
        _U.PER_100_POSSESSIONS, _LOWER, 0, ("per_poss.drtg",), None,
    ),
    (
        _S.INTERIOR, "blk", "Block percentage",
        "Share of opponent two-point shots he blocks while on the floor.",
        "BLK%, as published",
        _U.PERCENT, _HIGHER, 1, ("advanced.blk_pct",), None,
    ),
    (
        _S.INTERIOR, "drb", "Defensive rebound percentage",
        "Share of available defensive rebounds he takes while on the floor.",
        "DRB%, as published",
        _U.PERCENT, _HIGHER, 1, ("advanced.drb_pct",), None,
    ),
    (
        _S.INTERIOR, "orb", "Offensive rebound percentage",
        "Share of available offensive rebounds he takes while on the floor.",
        "ORB%, as published",
        _U.PERCENT, _HIGHER, 1, ("advanced.orb_pct",), None,
    ),
    (
        _S.IMPACT, "bpm", "Box plus-minus",
        "Estimated points per 100 possessions above an average player, from the box score.",
        "BPM, as published",
        _U.PER_100_POSSESSIONS, _HIGHER, 1, ("advanced.bpm",), None,
    ),
    (
        _S.IMPACT, "ws48", "Win shares per 48 minutes",
        "Estimated wins he contributes for every 48 minutes; about .100 is average.",
        "WS/48, as published",
        _U.PER_48_MINUTES, _HIGHER, 3, ("advanced.ws_per_48",), None,
    ),
    (
        _S.IMPACT, "vorp", "Value over replacement",
        "Box plus-minus above a replacement player, weighted by how much he played.",
        "VORP, as published",
        _U.PER_100_TEAM_POSSESSIONS, _HIGHER, 1, ("advanced.vorp",), None,
    ),
    (
        _S.IMPACT, "onoff", "On-off net rating",
        "How much better his team's margin per 100 possessions is with him on the floor than off it.",
        "on-court minus off-court plus-minus per 100 possessions, as published",
        _U.PER_100_POSSESSIONS, _HIGHER, 1, ("pbp.net_plus_minus",), None,
    ),
    (
        _S.BOX, "pg_pts", "Points per game", "Points per game played.",
        "PTS / G, as published", _U.PER_GAME, _HIGHER, 1, ("per_game.pts_per_game",), None,
    ),
    (
        _S.BOX, "pg_trb", "Rebounds per game", "Rebounds per game played.",
        "TRB / G, as published", _U.PER_GAME, _HIGHER, 1, ("per_game.trb_per_game",), None,
    ),
    (
        _S.BOX, "pg_ast", "Assists per game", "Assists per game played.",
        "AST / G, as published", _U.PER_GAME, _HIGHER, 1, ("per_game.ast_per_game",), None,
    ),
    (
        _S.BOX, "pg_stl", "Steals per game", "Steals per game played.",
        "STL / G, as published", _U.PER_GAME, _HIGHER, 1, ("per_game.stl_per_game",), None,
    ),
    (
        _S.BOX, "pg_blk", "Blocks per game", "Blocks per game played.",
        "BLK / G, as published", _U.PER_GAME, _HIGHER, 1, ("per_game.blk_per_game",), None,
    ),
    (
        _S.BOX, "pg_tov", "Turnovers per game", "Turnovers per game played; lower is better.",
        "TOV / G, as published", _U.PER_GAME, _LOWER, 1, ("per_game.tov_per_game",), None,
    ),
    (
        _S.BOX, "pg_mpg", "Minutes per game", "Minutes per game played.",
        "MP / G, as published", _U.PER_GAME, _HIGHER, 1, ("per_game.mp_per_game",), None,
    ),
    (
        _S.BOX, "pg_fg", "Field-goal percentage",
        "Share of his shots that go in, not adjusted for how many he takes.",
        "FG / FGA, as published", _U.FRACTION, _HIGHER, 3, ("per_game.fg_pct",), None,
    ),
    (
        _S.BOX, "pg_fg3", "Three-point percentage",
        "Share of his threes that go in, not adjusted for how many he takes.",
        "3P / 3PA, as published", _U.FRACTION, _HIGHER, 3, ("per_game.fg3_pct",), None,
    ),
    (
        _S.BOX, "pg_ft", "Free-throw percentage",
        "Share of his free throws that go in, not adjusted for how many he takes.",
        "FT / FTA, as published", _U.FRACTION, _HIGHER, 3, ("per_game.ft_pct",), None,
    ),
)  # fmt: skip

# What each metric counts for in its category's score. The others count for nothing:
# the style metrics, `ts` (`rts` says it), `vorp` (it grows with minutes), and `box`.
_WEIGHTS = {
    "pts75": "2", "rts": "2", "rim_fg": "0.75", "ftr": "0.75",
    "fg3": "2", "fg3a75": "1.5", "ft": "1",
    "sce75": "2", "ast": "1.5", "load": "1", "unast": "0.5", "tov": "0.5",
    "stl": "1.5", "dbpm": "1.5", "dws48": "1", "drtg": "0.5",
    "drb": "1.5", "blk": "1", "orb": "1",
    "bpm": "2", "ws48": "1.5", "onoff": "1",
}  # fmt: skip

METRICS: dict[str, MetricDefinition] = {
    key: MetricDefinition(
        key=key,
        category=category,
        label=label,
        description=description,
        formula=formula,
        unit=unit,
        direction=direction,
        decimals=decimals,
        display_order=position,
        inputs=inputs,
        weight=Decimal(_WEIGHTS.get(key, "0")),
        league_rate=league_rate,
    )
    for position, (
        category,
        key,
        label,
        description,
        formula,
        unit,
        direction,
        decimals,
        inputs,
        league_rate,
    ) in enumerate(_ENTRIES, start=1)
}


class OffensiveRole(StrEnum):
    PRIMARY_CREATOR = "primary_creator"
    GO_TO_SCORER = "go_to_scorer"
    SECONDARY_HANDLER = "secondary_handler"
    CONNECTOR = "connector"
    INTERIOR_SCORER = "interior_scorer"
    RIM_RUNNER = "rim_runner"
    STRETCH_BIG = "stretch_big"
    SPOT_UP_SHOOTER = "spot_up_shooter"
    SLASHER = "slasher"
    PLAY_FINISHER = "play_finisher"


class DefensiveRole(StrEnum):
    RIM_PROTECTOR = "rim_protector"
    REBOUNDER = "rebounder"
    VERSATILE_DEFENDER = "versatile_defender"
    BALL_HAWK = "ball_hawk"
    BIG_HELPER = "big_helper"
    PERIMETER_HELPER = "perimeter_helper"


@dataclass(frozen=True)
class RoleDefinition:
    label: str
    description: str


OFFENSIVE_ROLES: dict[OffensiveRole, RoleDefinition] = {
    OffensiveRole.PRIMARY_CREATOR: RoleDefinition(
        "Primary creator",
        "Assists a very large share of his teammates' baskets and uses many possessions himself.",
    ),
    OffensiveRole.GO_TO_SCORER: RoleDefinition(
        "Go-to scorer",
        "Uses a very large share of his team's possessions, without a primary creator's assists.",
    ),
    OffensiveRole.SECONDARY_HANDLER: RoleDefinition(
        "Secondary ball handler",
        "Creates for himself and for others, but less than a primary creator.",
    ),
    OffensiveRole.CONNECTOR: RoleDefinition(
        "Connector", "Assists many of his teammates' baskets while using few possessions himself."
    ),
    OffensiveRole.INTERIOR_SCORER: RoleDefinition(
        "Interior scorer", "A big who uses many possessions and takes few of his shots from three."
    ),
    OffensiveRole.RIM_RUNNER: RoleDefinition(
        "Rim runner", "Takes about half of his shots or more at the rim and very few from three."
    ),
    OffensiveRole.STRETCH_BIG: RoleDefinition(
        "Stretch big", "A big who takes a large share of his shots from three."
    ),
    OffensiveRole.SPOT_UP_SHOOTER: RoleDefinition(
        "Spot-up shooter",
        "Takes about half of his shots or more from three, and most of his made threes are assisted.",
    ),
    OffensiveRole.SLASHER: RoleDefinition(
        "Slasher",
        "A guard or wing who takes a large share of his shots at the rim and is regularly involved.",
    ),
    OffensiveRole.PLAY_FINISHER: RoleDefinition(
        "Play finisher", "Matches none of the other offensive profiles."
    ),
}

DEFENSIVE_ROLES: dict[DefensiveRole, RoleDefinition] = {
    DefensiveRole.RIM_PROTECTOR: RoleDefinition(
        "Rim protector", "Blocks a very large share of opponents' two-point shots."
    ),
    DefensiveRole.REBOUNDER: RoleDefinition(
        "Rebounder", "A big or wing who takes a large share of the available defensive rebounds."
    ),
    DefensiveRole.VERSATILE_DEFENDER: RoleDefinition(
        "Versatile defender",
        "Gets both steals and blocks, with an above-average defensive box plus-minus.",
    ),
    DefensiveRole.BALL_HAWK: RoleDefinition(
        "Ball hawk", "Ends a large share of opponent possessions with a steal."
    ),
    DefensiveRole.BIG_HELPER: RoleDefinition(
        "Big helper", "A big who matches none of the other defensive profiles."
    ),
    DefensiveRole.PERIMETER_HELPER: RoleDefinition(
        "Perimeter helper", "Matches none of the other defensive profiles."
    ),
}
