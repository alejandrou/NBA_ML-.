"""The rules of `player-roles-v1`: one offensive and one defensive role per qualified player.

Fixed thresholds over published columns and the position estimate; the first
rule that holds decides. A role describes a statistical profile, not a coach's
assignment. Any change to a rule mints a new version once `F8-031` has stored
the first row.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import TypeVar

from nba_data.features.cohorts import SeasonCohorts
from nba_data.features.dictionary import DefensiveRole, OffensiveRole
from nba_data.features.player_season_metrics import PlayerSeasonInputs

PLAYER_ROLES_DEFINITION_VERSION = "player-roles-v1"

# In the unit each column stores: the `advanced` rates are 0-100, the shot shares fractions.
_USG = "advanced.usg_pct"
_AST = "advanced.ast_pct"
_THREE_RATE = "advanced.fg3a_per_fga_pct"
_RIM_RATE = "shooting.pct_fga_0_3"
_ASSISTED_THREES = "shooting.pct_ast_fg3"
_STL = "advanced.stl_pct"
_BLK = "advanced.blk_pct"
_DRB = "advanced.drb_pct"
_DBPM = "advanced.dbpm"
# Not a column: the cohorts' estimate, 1 (point guard) to 5 (center).
_POSITION = "position"

ROLE_INPUTS = (
    _USG, _AST, _THREE_RATE, _RIM_RATE, _ASSISTED_THREES, _STL, _BLK, _DRB, _DBPM,
)  # fmt: skip


@dataclass(frozen=True)
class _Condition:
    name: str
    threshold: Decimal
    below: bool

    def holds(self, values: Mapping[str, Decimal | None]) -> bool:
        value = values[self.name]
        if value is None:
            return False
        return value < self.threshold if self.below else value >= self.threshold


def _from(name: str, threshold: str) -> _Condition:
    return _Condition(name, Decimal(threshold), below=False)


def _below(name: str, threshold: str) -> _Condition:
    return _Condition(name, Decimal(threshold), below=True)


# In order. The last rule has no conditions, so it takes everyone else.
_OFFENSIVE_RULES: tuple[tuple[OffensiveRole, tuple[_Condition, ...]], ...] = (
    (OffensiveRole.PRIMARY_CREATOR, (_from(_AST, "28"), _from(_USG, "20"))),
    (OffensiveRole.GO_TO_SCORER, (_from(_USG, "28"),)),
    (OffensiveRole.SECONDARY_HANDLER, (_from(_AST, "18"), _from(_USG, "18"))),
    (OffensiveRole.CONNECTOR, (_from(_AST, "20"), _below(_USG, "18"))),
    (
        OffensiveRole.INTERIOR_SCORER,
        (_from(_POSITION, "3.6"), _from(_USG, "21"), _below(_THREE_RATE, "0.25")),
    ),
    (OffensiveRole.RIM_RUNNER, (_from(_RIM_RATE, "0.45"), _below(_THREE_RATE, "0.15"))),
    (OffensiveRole.STRETCH_BIG, (_from(_POSITION, "4.0"), _from(_THREE_RATE, "0.30"))),
    (OffensiveRole.SPOT_UP_SHOOTER, (_from(_THREE_RATE, "0.45"), _from(_ASSISTED_THREES, "0.80"))),
    (
        OffensiveRole.SLASHER,
        (_below(_POSITION, "3.6"), _from(_RIM_RATE, "0.30"), _from(_USG, "18")),
    ),
    (OffensiveRole.PLAY_FINISHER, ()),
)
_DEFENSIVE_RULES: tuple[tuple[DefensiveRole, tuple[_Condition, ...]], ...] = (
    (DefensiveRole.RIM_PROTECTOR, (_from(_BLK, "4.5"),)),
    (DefensiveRole.REBOUNDER, (_from(_POSITION, "3.6"), _from(_DRB, "24"))),
    (
        DefensiveRole.VERSATILE_DEFENDER,
        (_from(_STL, "1.5"), _from(_BLK, "1.8"), _from(_DBPM, "0.5")),
    ),
    (DefensiveRole.BALL_HAWK, (_from(_STL, "2.3"),)),
    # A second way in, which admits wings.
    (DefensiveRole.REBOUNDER, (_from(_POSITION, "2.4"), _from(_DRB, "22"))),
    (DefensiveRole.BIG_HELPER, (_from(_POSITION, "3.6"),)),
    (DefensiveRole.PERIMETER_HELPER, ()),
)

# Without these the role is null: the last rule must not absorb missing data.
_OFFENSIVE_REQUIRED = (_USG, _AST)
_DEFENSIVE_REQUIRED = (_STL, _BLK, _DRB)


@dataclass(frozen=True)
class PlayerRoles:
    offensive: OffensiveRole | None
    defensive: DefensiveRole | None


def assign_roles(
    rows: Sequence[PlayerSeasonInputs], cohorts: SeasonCohorts
) -> dict[str, PlayerRoles]:
    """The roles of every qualified player, by player id. The others have no entry."""

    inputs = {row.player_id: row.values for row in rows}
    roles = {}
    for profile in cohorts.profiles:
        if not profile.qualified:
            continue
        values: dict[str, Decimal | None] = {
            name: inputs[profile.player_id][name] for name in ROLE_INPUTS
        }
        values[_POSITION] = None if profile.position is None else profile.position.value
        roles[profile.player_id] = PlayerRoles(
            offensive=_first_match(_OFFENSIVE_RULES, _OFFENSIVE_REQUIRED, values),
            defensive=_first_match(_DEFENSIVE_RULES, _DEFENSIVE_REQUIRED, values),
        )
    return roles


_Role = TypeVar("_Role", bound=StrEnum)


def _first_match(
    rules: Sequence[tuple[_Role, tuple[_Condition, ...]]],
    required: Sequence[str],
    values: Mapping[str, Decimal | None],
) -> _Role | None:
    if any(values[name] is None for name in required):
        return None
    return next(
        role
        for role, conditions in rules
        if all(condition.holds(values) for condition in conditions)
    )
