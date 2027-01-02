"""The formulas of `player-season-metrics-v1`, over one season's aggregate rows.

`Decimal` end to end, in a context of its own, and quantized to four places, so
two runs give identical bytes. A value that cannot be computed is null with a
reason, never zero.

Any change to a formula, constant, cohort, qualification, percentile rule, or
category weight mints a new version once `F8-031` has stored the first row.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext
from enum import StrEnum

from nba_data.domain.stat_dimensions import StatFamily
from nba_data.features.dictionary import METRICS, LeagueRate, MetricDefinition

PLAYER_METRICS_DEFINITION_VERSION = "player-season-metrics-v1"

# Attempts at the league rate added to a player's own. Measured by
# `shrinkage_evaluation`; docs/architecture/PLAYER_METRICS.md has the numbers.
SHRINKAGE_FG3 = Decimal(300)
SHRINKAGE_FT = Decimal(50)
SHRINKAGE_RIM = Decimal(100)

VALUE_QUANTUM = Decimal("0.0001")
ARITHMETIC = Context(prec=28, rounding=ROUND_HALF_EVEN)

_ZERO = Decimal(0)
_ONE = Decimal(1)
_PER_75 = Decimal("0.75")
_FREE_THROW_WEIGHT = Decimal("0.44")


class NullReason(StrEnum):
    MISSING_INPUT = "missing_input"
    ZERO_DENOMINATOR = "zero_denominator"
    NO_ATTEMPTS = "no_attempts"


@dataclass(frozen=True)
class PlayerSeasonInputs:
    """One player's official aggregate row of each family, for one season type."""

    player_id: str
    # The families that have a row, out of all eight.
    families: frozenset[StatFamily]
    # Keyed `family.column`. Every input column is present; a blank cell, or a
    # column of a family without a row, is `None`.
    values: Mapping[str, Decimal | None]
    listed_position: str | None


@dataclass(frozen=True)
class MetricValue:
    """A value or the reason there is none: exactly one of the two."""

    value: Decimal | None
    null_reason: NullReason | None = None

    def __post_init__(self) -> None:
        if (self.value is None) == (self.null_reason is None):
            raise ValueError("a metric has either a value or a null reason")


@dataclass(frozen=True)
class LeagueRates:
    """Season-wide rates over every row, qualified or not. Unrounded."""

    rates: Mapping[LeagueRate, Decimal | None]
    # Rows left out of both sides of a rate because a column it needs is blank.
    rows_skipped: Mapping[LeagueRate, int]


@dataclass(frozen=True)
class SeasonMetrics:
    version: str
    league: LeagueRates
    # By player id, then by metric key in dictionary order.
    players: Mapping[str, Mapping[str, MetricValue]]


class _NullMetric(Exception):
    def __init__(self, reason: NullReason) -> None:
        super().__init__(reason)
        self.reason = reason


Formula = Callable[[PlayerSeasonInputs, LeagueRates], Decimal]


def compute_season_metrics(rows: Sequence[PlayerSeasonInputs]) -> SeasonMetrics:
    """Every metric of every row, against the league rates of those same rows."""

    players: dict[str, Mapping[str, MetricValue]] = {}
    with localcontext(ARITHMETIC):
        league = league_rates(rows)
        for row in rows:
            if row.player_id in players:
                raise ValueError(f"{row.player_id}: player appears twice")
            players[row.player_id] = {
                key: _evaluate(definition, row, league) for key, definition in METRICS.items()
            }
    return SeasonMetrics(PLAYER_METRICS_DEFINITION_VERSION, league, players)


def quantize(value: Decimal, quantum: Decimal = VALUE_QUANTUM) -> Decimal:
    # Adding zero turns a rounded "-0.0000" into "0.0000".
    with localcontext(ARITHMETIC):
        return value.quantize(quantum) + _ZERO


def _evaluate(
    definition: MetricDefinition, row: PlayerSeasonInputs, league: LeagueRates
) -> MetricValue:
    if any(StatFamily(name.split(".")[0]) not in row.families for name in definition.inputs):
        return MetricValue(None, NullReason.MISSING_INPUT)
    try:
        return MetricValue(quantize(FORMULAS[definition.key](row, league)))
    except _NullMetric as null:
        return MetricValue(None, null.reason)


def _need(row: PlayerSeasonInputs, name: str) -> Decimal:
    value = row.values[name]
    if value is None:
        raise _NullMetric(NullReason.MISSING_INPUT)
    return value


def _ratio(numerator: Decimal, denominator: Decimal) -> Decimal:
    if denominator == 0:
        raise _NullMetric(NullReason.ZERO_DENOMINATOR)
    return numerator / denominator


def _league(league: LeagueRates, rate: LeagueRate) -> Decimal:
    value = league.rates[rate]
    if value is None:
        raise _NullMetric(NullReason.ZERO_DENOMINATOR)
    return value


def shrunk_rate(makes: Decimal, attempts: Decimal, prior: Decimal, league_rate: Decimal) -> Decimal:
    # A player at the league rate stays there for every K. Reweighting a
    # repeating decimal like 1/3 can otherwise break an exact tie in fit loss.
    if attempts and makes / attempts == league_rate:
        return league_rate
    return (makes + prior * league_rate) / (attempts + prior)


def _published(name: str, factor: Decimal = _ONE) -> Formula:
    return lambda row, league: factor * _need(row, name)


def _rim_makes_and_attempts(row: PlayerSeasonInputs) -> tuple[Decimal, Decimal]:
    """Estimates, from a share published to three places; not whole shots."""

    fga = _need(row, "totals.fga")
    if fga == 0:
        # The source leaves the share of no shots blank.
        return _ZERO, _ZERO
    attempts = fga * _need(row, "shooting.pct_fga_0_3")
    if attempts == 0:
        return _ZERO, _ZERO
    return attempts * _need(row, "shooting.fg_pct_0_3"), attempts


def _assisted(row: PlayerSeasonInputs, makes_name: str, share_name: str) -> tuple[Decimal, Decimal]:
    """Made shots and how many were assisted.

    The source leaves the assisted share of zero makes blank. Zero makes are a
    published zero, so none was assisted and the blank is not needed. A blank
    share of actual makes is a missing input.
    """

    makes = _need(row, makes_name)
    return makes, _ZERO if makes == 0 else makes * _need(row, share_name)


def _rts(row: PlayerSeasonInputs, league: LeagueRates) -> Decimal:
    return _need(row, "advanced.ts_pct") - _league(league, LeagueRate.TS)


def _rim_fg(row: PlayerSeasonInputs, league: LeagueRates) -> Decimal:
    makes, attempts = _rim_makes_and_attempts(row)
    if attempts == 0:
        raise _NullMetric(NullReason.NO_ATTEMPTS)
    return shrunk_rate(makes, attempts, SHRINKAGE_RIM, _league(league, LeagueRate.RIM_FG))


def _fg3(row: PlayerSeasonInputs, league: LeagueRates) -> Decimal:
    makes, attempts = _need(row, "totals.fg3"), _need(row, "totals.fg3a")
    if attempts == 0:
        raise _NullMetric(NullReason.NO_ATTEMPTS)
    return shrunk_rate(makes, attempts, SHRINKAGE_FG3, _league(league, LeagueRate.FG3))


def _ft(row: PlayerSeasonInputs, league: LeagueRates) -> Decimal:
    makes, attempts = _need(row, "totals.ft"), _need(row, "totals.fta")
    if attempts == 0:
        raise _NullMetric(NullReason.NO_ATTEMPTS)
    return shrunk_rate(makes, attempts, SHRINKAGE_FT, _league(league, LeagueRate.FT))


def _sce75(row: PlayerSeasonInputs, league: LeagueRates) -> Decimal:
    twos, assisted_twos = _assisted(row, "per_poss.fg2_per_poss", "shooting.pct_ast_fg2")
    threes, assisted_threes = _assisted(row, "per_poss.fg3_per_poss", "shooting.pct_ast_fg3")
    unassisted = twos - assisted_twos + threes - assisted_threes
    return _PER_75 * (unassisted + _need(row, "per_poss.ast_per_poss"))


def _load(row: PlayerSeasonInputs, league: LeagueRates) -> Decimal:
    return (_need(row, "advanced.usg_pct") + _need(row, "advanced.ast_pct")) / 2


def _unast(row: PlayerSeasonInputs, league: LeagueRates) -> Decimal:
    twos, assisted_twos = _assisted(row, "totals.fg2", "shooting.pct_ast_fg2")
    threes, assisted_threes = _assisted(row, "totals.fg3", "shooting.pct_ast_fg3")
    return _ONE - _ratio(assisted_twos + assisted_threes, twos + threes)


def _dws48(row: PlayerSeasonInputs, league: LeagueRates) -> Decimal:
    return _ratio(_need(row, "advanced.dws") * 48, _need(row, "totals.mp"))


FORMULAS: dict[str, Formula] = {
    "pts75": _published("per_poss.pts_per_poss", _PER_75),
    "ts": _published("advanced.ts_pct"),
    "rts": _rts,
    "rim_fg": _rim_fg,
    "rim_rate": _published("shooting.pct_fga_0_3"),
    "ftr": _published("advanced.fta_per_fga_pct"),
    "fg3": _fg3,
    "fg3a75": _published("per_poss.fg3a_per_poss", _PER_75),
    "fg3r": _published("advanced.fg3a_per_fga_pct"),
    "corner3": _published("shooting.pct_fg3a_corner3"),
    "ft": _ft,
    "sce75": _sce75,
    "load": _load,
    "ast": _published("advanced.ast_pct"),
    "unast": _unast,
    "tov": _published("advanced.tov_pct"),
    "stl": _published("advanced.stl_pct"),
    "dbpm": _published("advanced.dbpm"),
    "dws48": _dws48,
    "drtg": _published("per_poss.drtg"),
    "blk": _published("advanced.blk_pct"),
    "drb": _published("advanced.drb_pct"),
    "orb": _published("advanced.orb_pct"),
    "bpm": _published("advanced.bpm"),
    "ws48": _published("advanced.ws_per_48"),
    "vorp": _published("advanced.vorp"),
    "onoff": _published("pbp.net_plus_minus"),
    "pg_pts": _published("per_game.pts_per_game"),
    "pg_trb": _published("per_game.trb_per_game"),
    "pg_ast": _published("per_game.ast_per_game"),
    "pg_stl": _published("per_game.stl_per_game"),
    "pg_blk": _published("per_game.blk_per_game"),
    "pg_tov": _published("per_game.tov_per_game"),
    "pg_mpg": _published("per_game.mp_per_game"),
    "pg_fg": _published("per_game.fg_pct"),
    "pg_fg3": _published("per_game.fg3_pct"),
    "pg_ft": _published("per_game.ft_pct"),
}


def _true_shooting_parts(row: PlayerSeasonInputs) -> tuple[Decimal, Decimal]:
    attempts = _need(row, "totals.fga") + _FREE_THROW_WEIGHT * _need(row, "totals.fta")
    return _need(row, "totals.pts"), 2 * attempts


# Each row's (numerator, denominator) in a league rate, and the columns it reads.
_LEAGUE_PARTS: dict[LeagueRate, Callable[[PlayerSeasonInputs], tuple[Decimal, Decimal]]] = {
    LeagueRate.TS: _true_shooting_parts,
    LeagueRate.FG3: lambda row: (_need(row, "totals.fg3"), _need(row, "totals.fg3a")),
    LeagueRate.FT: lambda row: (_need(row, "totals.ft"), _need(row, "totals.fta")),
    LeagueRate.RIM_FG: _rim_makes_and_attempts,
}
LEAGUE_RATE_INPUTS: dict[LeagueRate, tuple[str, ...]] = {
    LeagueRate.TS: ("totals.pts", "totals.fga", "totals.fta"),
    LeagueRate.FG3: ("totals.fg3", "totals.fg3a"),
    LeagueRate.FT: ("totals.ft", "totals.fta"),
    LeagueRate.RIM_FG: ("totals.fga", "shooting.pct_fga_0_3", "shooting.fg_pct_0_3"),
}


def rate_parts(row: PlayerSeasonInputs, rate: LeagueRate) -> tuple[Decimal, Decimal] | None:
    """The row's numerator and denominator in a league rate; `None` if a column is blank."""

    try:
        return _LEAGUE_PARTS[rate](row)
    except _NullMetric:
        return None


def league_rates(rows: Iterable[PlayerSeasonInputs]) -> LeagueRates:
    numerators = dict.fromkeys(LeagueRate, _ZERO)
    denominators = dict.fromkeys(LeagueRate, _ZERO)
    skipped = dict.fromkeys(LeagueRate, 0)
    with localcontext(ARITHMETIC):
        for row in rows:
            for rate in LeagueRate:
                parts = rate_parts(row, rate)
                if parts is None:
                    skipped[rate] += 1
                    continue
                numerators[rate] += parts[0]
                denominators[rate] += parts[1]
        return LeagueRates(
            rates={
                rate: numerators[rate] / denominators[rate] if denominators[rate] else None
                for rate in LeagueRate
            },
            rows_skipped=skipped,
        )
