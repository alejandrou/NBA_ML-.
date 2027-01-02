"""Every rule of `player-roles-v1`: its match, its order, its boundaries, and its blanks."""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal

import pytest
from metric_rows import make_row

from nba_data.domain.stat_dimensions import SeasonType, StatFamily
from nba_data.features.cohorts import build_cohorts
from nba_data.features.dictionary import DefensiveRole, OffensiveRole
from nba_data.features.player_season_inputs import INPUT_COLUMNS
from nba_data.features.player_season_metrics import PlayerSeasonInputs
from nba_data.features.roles import (
    PLAYER_ROLES_DEFINITION_VERSION,
    ROLE_INPUTS,
    PlayerRoles,
    assign_roles,
)

Profile = dict[str, str | None]

COLUMNS = {
    "ast": "advanced__ast_pct",
    "usg": "advanced__usg_pct",
    "threes": "advanced__fg3a_per_fga_pct",
    "rim": "shooting__pct_fga_0_3",
    "assisted": "shooting__pct_ast_fg3",
    "stl": "advanced__stl_pct",
    "blk": "advanced__blk_pct",
    "drb": "advanced__drb_pct",
    "dbpm": "advanced__dbpm",
}
COURT = ("pbp__pct_pg", "pbp__pct_sg", "pbp__pct_sf", "pbp__pct_pf", "pbp__pct_c")

# A shooting guard no rule but the two last ones takes.
PLAIN: Profile = {
    "ast": "10", "usg": "15", "position": "2", "threes": "0.20", "rim": "0.20", "assisted": "0.90",
    "stl": "1.0", "blk": "0.5", "drb": "12", "dbpm": "-1.0",
}  # fmt: skip

# The card's rules, restated to prove that each profile below matches one and no more.
OFFENSIVE_RULES: list[tuple[str, Callable[[dict[str, float]], bool]]] = [
    ("primary_creator", lambda p: p["ast"] >= 28 and p["usg"] >= 20),
    ("go_to_scorer", lambda p: p["usg"] >= 28),
    ("secondary_handler", lambda p: p["ast"] >= 18 and p["usg"] >= 18),
    ("connector", lambda p: p["ast"] >= 20 and p["usg"] < 18),
    ("interior_scorer", lambda p: p["position"] >= 3.6 and p["usg"] >= 21 and p["threes"] < 0.25),
    ("rim_runner", lambda p: p["rim"] >= 0.45 and p["threes"] < 0.15),
    ("stretch_big", lambda p: p["position"] >= 4.0 and p["threes"] >= 0.30),
    ("spot_up_shooter", lambda p: p["threes"] >= 0.45 and p["assisted"] >= 0.80),
    ("slasher", lambda p: p["position"] < 3.6 and p["rim"] >= 0.30 and p["usg"] >= 18),
]
DEFENSIVE_RULES: list[tuple[str, Callable[[dict[str, float]], bool]]] = [
    ("rim_protector", lambda p: p["blk"] >= 4.5),
    ("rebounder", lambda p: p["position"] >= 3.6 and p["drb"] >= 24),
    ("versatile_defender", lambda p: p["stl"] >= 1.5 and p["blk"] >= 1.8 and p["dbpm"] >= 0.5),
    ("ball_hawk", lambda p: p["stl"] >= 2.3),
    ("rebounder", lambda p: p["position"] >= 2.4 and p["drb"] >= 22),
    ("big_helper", lambda p: p["position"] >= 3.6),
]

OFFENSIVE_PROFILES: dict[str, Profile] = {
    "primary_creator": {"ast": "28", "usg": "20"},
    "go_to_scorer": {"usg": "28"},
    "secondary_handler": {"ast": "18", "usg": "18"},
    "connector": {"ast": "20", "usg": "17.9"},
    "interior_scorer": {"position": "3.6", "usg": "21", "threes": "0.249"},
    "rim_runner": {"rim": "0.450", "threes": "0.149"},
    "stretch_big": {"position": "4", "threes": "0.300"},
    "spot_up_shooter": {"threes": "0.450", "assisted": "0.800"},
    "slasher": {"position": "3.59", "rim": "0.300", "usg": "18"},
    "play_finisher": {},
}
DEFENSIVE_PROFILES: dict[str, Profile] = {
    "rim_protector": {"blk": "4.5"},
    "versatile_defender": {"stl": "1.5", "blk": "1.8", "dbpm": "0.5"},
    "ball_hawk": {"stl": "2.3"},
    "rebounder": {"position": "2.4", "drb": "22"},
    "big_helper": {"position": "3.6"},
    "perimeter_helper": {},
}


def _row(player_id: str = "player01", **changes: str | None) -> PlayerSeasonInputs:
    profile = PLAIN | changes
    columns: dict[str, str | int | None] = {
        column: profile[name] for name, column in COLUMNS.items()
    }
    position = profile["position"]
    if position is None:
        columns |= dict.fromkeys(COURT)
    else:
        # 3.6 is 40 % of the minutes at small forward (3) and 60 % at power forward (4).
        place, above = divmod(int(Decimal(position) * 100), 100)
        shares = [0] * 6
        shares[place - 1], shares[place] = 100 - above, above
        columns |= dict(zip(COURT, shares, strict=False))
    return make_row(player_id, listed_position=None, **columns)


def _roles(row: PlayerSeasonInputs) -> PlayerRoles:
    return assign_roles([row], build_cohorts([row], SeasonType.REGULAR))[row.player_id]


def _offensive(**changes: str | None) -> str | None:
    return _roles(_row(**changes)).offensive


def _defensive(**changes: str | None) -> str | None:
    return _roles(_row(**changes)).defensive


def _matches(
    rules: list[tuple[str, Callable[[dict[str, float]], bool]]], changes: Profile
) -> list[str]:
    numbers = {name: float(value) for name, value in (PLAIN | changes).items() if value is not None}
    return [role for role, rule in rules if rule(numbers)]


def test_the_rules_name_their_own_version() -> None:
    assert PLAYER_ROLES_DEFINITION_VERSION == "player-roles-v1"


def test_every_role_has_a_profile_below() -> None:
    assert list(OFFENSIVE_PROFILES) == list(OffensiveRole)
    assert set(DEFENSIVE_PROFILES) == set(DefensiveRole)


@pytest.mark.parametrize("role", list(OffensiveRole))
def test_a_player_who_matches_one_offensive_rule_gets_its_role(role: OffensiveRole) -> None:
    profile = OFFENSIVE_PROFILES[role]
    matches = {
        # Whoever passes the first rule passes the third, whose thresholds are lower.
        OffensiveRole.PRIMARY_CREATOR: ["primary_creator", "secondary_handler"],
        OffensiveRole.PLAY_FINISHER: [],
    }

    assert _matches(OFFENSIVE_RULES, profile) == matches.get(role, [role])
    assert _offensive(**profile) is role


@pytest.mark.parametrize("role", list(DefensiveRole))
def test_a_player_who_matches_one_defensive_rule_gets_its_role(role: DefensiveRole) -> None:
    profile = DEFENSIVE_PROFILES[role]

    assert _matches(DEFENSIVE_RULES, profile) == (
        [] if role is DefensiveRole.PERIMETER_HELPER else [role]
    )
    assert _defensive(**profile) is role


@pytest.mark.parametrize(
    ("first", "second", "changes"),
    [
        ("primary_creator", "go_to_scorer", {"ast": "28", "usg": "28"}),
        ("go_to_scorer", "secondary_handler", {"ast": "18", "usg": "28"}),
        ("secondary_handler", "interior_scorer", {"ast": "18", "usg": "21", "position": "4"}),
        ("connector", "rim_runner", {"ast": "20", "rim": "0.6", "threes": "0"}),
        (
            "interior_scorer", "rim_runner",
            {"position": "5", "usg": "21", "rim": "0.6", "threes": "0"},
        ),
        ("rim_runner", "slasher", {"usg": "18", "rim": "0.6", "threes": "0"}),
        ("stretch_big", "spot_up_shooter", {"position": "4", "threes": "0.5"}),
        ("spot_up_shooter", "slasher", {"threes": "0.5", "rim": "0.3", "usg": "18"}),
    ],
)  # fmt: skip
def test_the_first_offensive_rule_that_holds_decides(
    first: str, second: str, changes: Profile
) -> None:
    assert _matches(OFFENSIVE_RULES, changes)[:2] == [first, second]
    assert _offensive(**changes) == first


@pytest.mark.parametrize(
    ("first", "second", "changes"),
    [
        ("rim_protector", "rebounder", {"blk": "4.5", "position": "4", "drb": "24"}),
        (
            "rebounder", "versatile_defender",
            {"position": "4", "drb": "24", "stl": "1.5", "blk": "1.8", "dbpm": "0.5"},
        ),
        ("versatile_defender", "ball_hawk", {"stl": "2.3", "blk": "1.8", "dbpm": "0.5"}),
        ("ball_hawk", "rebounder", {"stl": "2.3", "position": "3", "drb": "22"}),
        ("rebounder", "big_helper", {"position": "4", "drb": "22"}),
    ],
)  # fmt: skip
def test_the_first_defensive_rule_that_holds_decides(
    first: str, second: str, changes: Profile
) -> None:
    assert _matches(DEFENSIVE_RULES, changes)[:2] == [first, second]
    assert _defensive(**changes) == first


@pytest.mark.parametrize(
    ("role", "name", "outside", "instead"),
    [
        ("primary_creator", "ast", "27.9", "secondary_handler"),
        ("primary_creator", "usg", "19.9", "secondary_handler"),
        ("go_to_scorer", "usg", "27.9", "play_finisher"),
        ("secondary_handler", "ast", "17.9", "play_finisher"),
        ("secondary_handler", "usg", "17.9", "play_finisher"),
        ("connector", "ast", "19.9", "play_finisher"),
        ("connector", "usg", "18", "secondary_handler"),
        ("interior_scorer", "position", "3.59", "play_finisher"),
        ("interior_scorer", "usg", "20.9", "play_finisher"),
        ("interior_scorer", "threes", "0.250", "play_finisher"),
        ("rim_runner", "rim", "0.449", "play_finisher"),
        ("rim_runner", "threes", "0.150", "play_finisher"),
        ("stretch_big", "position", "3.99", "play_finisher"),
        ("stretch_big", "threes", "0.299", "play_finisher"),
        ("spot_up_shooter", "threes", "0.449", "play_finisher"),
        ("spot_up_shooter", "assisted", "0.799", "play_finisher"),
        ("slasher", "position", "3.6", "play_finisher"),
        ("slasher", "rim", "0.299", "play_finisher"),
        ("slasher", "usg", "17.9", "play_finisher"),
    ],
)
def test_each_offensive_threshold_ends_where_the_rule_says(
    role: str, name: str, outside: str, instead: str
) -> None:
    """`OFFENSIVE_PROFILES` sit on the boundary; one step further is another role."""

    assert _offensive(**OFFENSIVE_PROFILES[role]) == role
    assert _offensive(**OFFENSIVE_PROFILES[role] | {name: outside}) == instead


@pytest.mark.parametrize(
    ("inside", "name", "outside", "role", "instead"),
    [
        ({"blk": "4.5"}, "blk", "4.4", "rim_protector", "perimeter_helper"),
        # With a ball hawk's steals, only the first `rebounder` rule comes before his own.
        ({"position": "3.6", "drb": "24", "stl": "2.3"}, "position", "3.59", "rebounder", "ball_hawk"),
        ({"position": "3.6", "drb": "24", "stl": "2.3"}, "drb", "23.9", "rebounder", "ball_hawk"),
        (DEFENSIVE_PROFILES["versatile_defender"], "stl", "1.4", "versatile_defender", "perimeter_helper"),
        (DEFENSIVE_PROFILES["versatile_defender"], "blk", "1.7", "versatile_defender", "perimeter_helper"),
        (DEFENSIVE_PROFILES["versatile_defender"], "dbpm", "0.4", "versatile_defender", "perimeter_helper"),
        ({"stl": "2.3"}, "stl", "2.2", "ball_hawk", "perimeter_helper"),
        ({"position": "2.4", "drb": "22"}, "position", "2.39", "rebounder", "perimeter_helper"),
        ({"position": "2.4", "drb": "22"}, "drb", "21.9", "rebounder", "perimeter_helper"),
        ({"position": "3.6"}, "position", "3.59", "big_helper", "perimeter_helper"),
    ],
)  # fmt: skip
def test_each_defensive_threshold_ends_where_the_rule_says(
    inside: Profile, name: str, outside: str, role: str, instead: str
) -> None:
    assert _defensive(**inside) == role
    assert _defensive(**inside | {name: outside}) == instead


@pytest.mark.parametrize("name", ["ast", "usg"])
def test_without_usage_or_assists_there_is_no_offensive_role(name: str) -> None:
    roles = _roles(_row(**{name: None}))

    assert roles == PlayerRoles(None, DefensiveRole.PERIMETER_HELPER)


@pytest.mark.parametrize("name", ["stl", "blk", "drb"])
def test_without_steals_blocks_or_rebounds_there_is_no_defensive_role(name: str) -> None:
    roles = _roles(_row(**{name: None}))

    assert roles == PlayerRoles(OffensiveRole.PLAY_FINISHER, None)


def test_a_required_blank_beats_a_rule_that_would_hold_without_it() -> None:
    assert _offensive(ast=None, usg="35") is None
    assert _defensive(stl=None, blk="6") is None


@pytest.mark.parametrize(
    ("role", "name"),
    [
        ("interior_scorer", "position"),
        ("interior_scorer", "threes"),
        ("rim_runner", "rim"),
        ("rim_runner", "threes"),
        ("stretch_big", "position"),
        ("stretch_big", "threes"),
        ("spot_up_shooter", "threes"),
        # Blank when a player made no three.
        ("spot_up_shooter", "assisted"),
        ("slasher", "position"),
        ("slasher", "rim"),
    ],
)
def test_an_offensive_rule_with_a_blank_input_does_not_match(role: str, name: str) -> None:
    assert _offensive(**OFFENSIVE_PROFILES[role] | {name: None}) == "play_finisher"


@pytest.mark.parametrize(
    ("role", "name"),
    [("versatile_defender", "dbpm"), ("rebounder", "position"), ("big_helper", "position")],
)
def test_a_defensive_rule_with_a_blank_input_does_not_match(role: str, name: str) -> None:
    assert _defensive(**DEFENSIVE_PROFILES[role] | {name: None}) == "perimeter_helper"


def test_a_missing_family_is_a_blank_input() -> None:
    row = make_row(missing=[StatFamily.ADVANCED])

    assert _roles(row) == PlayerRoles(None, None)


def test_an_unqualified_player_has_no_role() -> None:
    bench = make_row("bench01", totals__mp=499, totals__g=82)
    rows = [_row("starter01"), bench]

    assert list(assign_roles(rows, build_cohorts(rows, SeasonType.REGULAR))) == ["starter01"]


def test_the_season_query_reads_every_column_the_rules_need() -> None:
    assert set(ROLE_INPUTS) <= set(INPUT_COLUMNS)
    assert {column.replace("__", ".", 1) for column in COLUMNS.values()} == set(ROLE_INPUTS)
