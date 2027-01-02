"""The dictionary is complete, readable, and free of the packages it must not need."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

import nba_data.features
from nba_data.db.repositories.queries.player_stats import AGGREGATE_TABLES
from nba_data.domain.stat_dimensions import SeasonType, StatFamily
from nba_data.features.dictionary import (
    DEFENSIVE_ROLES,
    METRICS,
    OFFENSIVE_ROLES,
    DefensiveRole,
    Direction,
    MetricCategory,
    MetricUnit,
    OffensiveRole,
)
from nba_data.features.player_season_inputs import INPUT_COLUMNS
from nba_data.features.player_season_metrics import FORMULAS

FEATURES_DIR = Path(nba_data.features.__file__).parent
FORBIDDEN = (
    "sklearn",
    "numpy",
    "scipy",
    "joblib",
    "nba_data.api",
    "nba_data.scraping",
    "nba_data.ml",
)


def test_there_are_37_metrics_each_with_a_formula() -> None:
    assert len(METRICS) == 37
    assert list(METRICS) == list(FORMULAS)


def test_every_entry_is_complete_and_keyed_by_itself() -> None:
    for key, metric in METRICS.items():
        assert metric.key == key
        assert metric.label and metric.formula and metric.inputs
        assert metric.description.endswith(".") and metric.description.count(". ") == 0
        assert metric.decimals in range(5)
    assert [metric.display_order for metric in METRICS.values()] == list(range(1, 38))
    assert len({metric.label for metric in METRICS.values()}) == 37


def test_categories_are_contiguous_and_in_their_declared_order() -> None:
    order = list(dict.fromkeys(metric.category for metric in METRICS.values()))
    sizes = [sum(m.category is category for m in METRICS.values()) for category in MetricCategory]

    assert order == list(MetricCategory)
    assert sizes == [6, 5, 5, 4, 3, 4, 10]


def test_direction_says_which_end_is_good() -> None:
    def keys(direction: Direction) -> set[str]:
        return {key for key, metric in METRICS.items() if metric.direction is direction}

    assert keys(Direction.LOWER) == {"tov", "drtg", "pg_tov"}
    assert keys(Direction.NEUTRAL) == {"rim_rate", "fg3r", "corner3"}


def test_the_units_separate_fractions_from_percentages_published_as_0_to_100() -> None:
    percent = {key for key, metric in METRICS.items() if metric.unit is MetricUnit.PERCENT}

    assert percent == {"load", "ast", "tov", "stl", "blk", "drb", "orb"}


def test_every_role_has_a_label_and_one_sentence() -> None:
    assert list(OFFENSIVE_ROLES) == list(OffensiveRole)
    assert list(DEFENSIVE_ROLES) == list(DefensiveRole)
    assert (len(OFFENSIVE_ROLES), len(DEFENSIVE_ROLES)) == (10, 6)
    roles = [*OFFENSIVE_ROLES.values(), *DEFENSIVE_ROLES.values()]
    for role in roles:
        assert role.description.endswith(".") and role.description.count(". ") == 0
    assert len({role.label for role in roles}) == 16


def test_no_weight_is_negative_and_only_scored_categories_have_one() -> None:
    assert all(metric.weight >= 0 for metric in METRICS.values())
    weighted = {metric.category for metric in METRICS.values() if metric.weight}
    assert weighted == set(MetricCategory) - {MetricCategory.BOX}


@pytest.mark.parametrize("season_type", list(SeasonType))
def test_every_input_is_a_column_of_an_aggregate_table(season_type: SeasonType) -> None:
    for name in INPUT_COLUMNS:
        family, column = name.split(".")
        table = AGGREGATE_TABLES[season_type][StatFamily(family)].__table__
        assert column in table.c, name


def _is_forbidden(name: str) -> bool:
    return any(name == module or name.startswith(f"{module}.") for module in FORBIDDEN)


def test_no_features_module_names_a_forbidden_import() -> None:
    """Lazy imports included, which the runtime check below cannot see."""

    paths = sorted(FEATURES_DIR.rglob("*.py"))
    assert len(paths) >= 6
    for path in paths:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                assert node.level == 0, f"{path.name}: relative import"
                names = [f"{node.module}.{alias.name}" for alias in node.names]
            else:
                continue
            assert not [name for name in names if _is_forbidden(name)], path.name


def test_importing_every_features_module_loads_nothing_forbidden() -> None:
    modules = [f"nba_data.features.{path.stem}" for path in FEATURES_DIR.glob("[!_]*.py")]
    code = f"import sys, {', '.join(modules)}\nprint(*sys.modules, sep='\\n')"

    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=60
    )

    loaded = result.stdout.split()
    assert "nba_data.features.report" in loaded
    assert not [name for name in loaded if _is_forbidden(name)]
