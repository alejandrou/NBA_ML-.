"""`nba-data features`: read-only reports that never overwrite a different one."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from metric_rows import RESERVE, make_row
from typer.testing import CliRunner

from nba_data.cli import main
from nba_data.domain.stat_dimensions import SeasonType, StatFamily
from nba_data.features import player_season_inputs
from nba_data.features.dictionary import METRICS, DefensiveRole, OffensiveRole
from nba_data.features.player_season_metrics import PlayerSeasonInputs

runner = CliRunner()


class _FakeEngine:
    disposed = False

    def dispose(self) -> None:
        self.disposed = True


class _FakeSession:
    options: dict[str, Any] | None = None

    def connection(self, execution_options: dict[str, Any]) -> None:
        type(self).options = execution_options

    def __enter__(self) -> _FakeSession:
        return self

    def __exit__(self, *args: object) -> None:
        return None


class _Database:
    """What the command reads, and how it asked for it."""

    def __init__(self) -> None:
        self.engine = _FakeEngine()
        self.rows: list[PlayerSeasonInputs] = []
        self.request: dict[str, Any] = {}
        self.seasons: list[int] = []
        self.empty_season: int | None = None

    def load(self, session: object, **request: Any) -> list[PlayerSeasonInputs]:
        # The read-only transaction is open before the first read.
        assert _FakeSession.options is not None
        assert _FakeSession.options["postgresql_readonly"] is True
        self.request = request
        self.seasons.append(request["season_year"])
        return [] if request["season_year"] == self.empty_season else self.rows


@pytest.fixture
def database(monkeypatch: pytest.MonkeyPatch) -> _Database:
    fake = _Database()
    _FakeSession.options = None
    monkeypatch.setattr(main, "create_db_engine", lambda settings: fake.engine)
    monkeypatch.setattr(main, "create_session_factory", lambda engine: _FakeSession)
    monkeypatch.setattr(player_season_inputs, "load_player_season_inputs", fake.load)
    return fake


def _rows() -> list[PlayerSeasonInputs]:
    rows = [
        make_row(f"player{place:02d}", totals__g=82, totals__mp=1000, advanced__bpm=place)
        for place in range(24)
    ]
    rows.append(make_row("big01", totals__mp=900, totals__fg3=0, totals__fg3a=0))
    rows.append(make_row("bench01", missing=[StatFamily.PBP], totals__mp=40))
    return rows


def _run(output: Path, *extra: str) -> Any:
    return runner.invoke(
        main.app,
        ["features", "report-player-metrics", "--season", "2026", "--output", str(output), *extra],
    )


def test_the_report_covers_the_season(database: _Database, tmp_path: Path) -> None:
    database.rows = _rows()

    result = _run(tmp_path / "new" / "reports")

    assert result.exit_code == 0, result.output
    assert database.request == {"season_year": 2026, "season_type": SeasonType.REGULAR}
    assert database.engine.disposed
    (path,) = (tmp_path / "new" / "reports").iterdir()
    assert path.name == "player-metrics-2026-regular.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["definition_version"] == "player-season-metrics-v1"
    assert report["player_rows"] == 26
    assert report["missing_family_rows"]["pbp"] == 1
    assert (report["most_games"], report["season_games"]) == (82, 82)
    assert report["qualification_minutes"] == 500
    assert report["qualified_players"] == 25
    assert report["cohort_sizes"] == {"league": 25, "guards": 25, "wings": 0, "bigs": 0}
    assert report["position_sources"] == {"court_share": 25, "listed_position": 1}
    summary = json.loads(result.stdout)
    for key in ("missing_family_rows", "cohort_sizes", "position_sources", "roles"):
        assert summary[key] == report[key]
    assert report["league_rates"]["fg3"] == {"value": "0.4000", "rows_skipped": 0}
    assert list(report["metrics"]) == list(METRICS)

    onoff, fg3 = report["metrics"]["onoff"], report["metrics"]["fg3"]
    assert onoff["nulls"]["missing_input"] == 1
    assert onoff["qualified_nulls"]["missing_input"] == 0
    assert fg3["nulls"] == {"missing_input": 0, "zero_denominator": 0, "no_attempts": 1}
    assert fg3["qualified_nulls"]["no_attempts"] == 1


def test_the_report_counts_the_roles_of_qualified_players(
    database: _Database, tmp_path: Path
) -> None:
    database.rows = [
        *_rows(),
        make_row("unknown01", totals__mp=900, advanced__ast_pct=None, advanced__stl_pct=None),
        make_row("blocker01", totals__mp=900, advanced__usg_pct=10, advanced__blk_pct=5),
    ]

    _run(tmp_path)

    roles = json.loads((tmp_path / "player-metrics-2026-regular.json").read_text("utf-8"))["roles"]
    assert roles["definition_version"] == "player-roles-v1"
    assert list(roles["offensive"]) == [*OffensiveRole, "null"]
    assert list(roles["defensive"]) == [*DefensiveRole, "null"]
    # `bench01` did not qualify, so it is in no count.
    assert {role: n for role, n in roles["offensive"].items() if n} == {
        "primary_creator": 25, "connector": 1, "null": 1,
    }  # fmt: skip
    assert {role: n for role, n in roles["defensive"].items() if n} == {
        "rim_protector": 1, "perimeter_helper": 25, "null": 1,
    }  # fmt: skip


def test_the_report_gives_the_distribution_of_each_category_score(
    database: _Database, tmp_path: Path
) -> None:
    database.rows = _rows()

    _run(tmp_path)

    report = json.loads((tmp_path / "player-metrics-2026-regular.json").read_text("utf-8"))
    scores = report["category_scores"]
    assert list(scores) == ["scoring", "shooting", "creation", "defense", "interior", "impact"]
    # 25 different `bpm`, percentiles 2 to 98 in steps of 4, and everyone tied in the rest:
    # (2 × bpm + 2.5 × 50) / 4.5. The quarters are the 7th, 13th, and 19th players.
    everyone = {
        "scored": 25, "null": 0,
        "min": "28.67", "p25": "39.33", "p50": "50.00", "p75": "60.67", "max": "71.33",
    }  # fmt: skip
    nobody = dict.fromkeys(("min", "p25", "p50", "p75", "max"))
    assert scores["impact"] == {
        "league": everyone,
        "guards": everyone,
        "wings": {"scored": 0, "null": 0, **nobody},
        "bigs": {"scored": 0, "null": 0, **nobody},
    }


def test_the_report_excludes_null_scores_from_the_quartiles(
    database: _Database, tmp_path: Path
) -> None:
    database.rows = [*_rows()[:24], make_row("missing01", missing=[StatFamily.ADVANCED])]

    result = _run(tmp_path)

    assert result.exit_code == 0, result.output
    report = json.loads((tmp_path / "player-metrics-2026-regular.json").read_text("utf-8"))
    league = report["category_scores"]["impact"]["league"]
    # The twelfth of 24 has a BPM percentile of 47.92 and two tied metrics at 50.
    assert (league["scored"], league["null"], league["p50"]) == (24, 1, "49.08")


def test_a_cohort_too_small_to_rank_reports_null_scores(
    database: _Database, tmp_path: Path
) -> None:
    database.rows = _rows()[:19]

    _run(tmp_path)

    report = json.loads((tmp_path / "player-metrics-2026-regular.json").read_text("utf-8"))
    league = report["category_scores"]["impact"]["league"]
    assert (league["scored"], league["null"], league["p50"]) == (0, 19, None)


def test_the_extremes_name_five_players_from_each_end(database: _Database, tmp_path: Path) -> None:
    database.rows = _rows()

    _run(tmp_path)

    report = json.loads((tmp_path / "player-metrics-2026-regular.json").read_text("utf-8"))
    bpm = report["metrics"]["bpm"]
    assert [entry["player_id"] for entry in bpm["top"]] == [f"player{n}" for n in range(23, 18, -1)]
    assert [entry["player_id"] for entry in bpm["bottom"]] == [f"player0{n}" for n in range(5)]
    assert bpm["top"][0] == {
        "player_id": "player23", "value": "23.0000", "rank": 1, "percentile": "98.00",
    }  # fmt: skip


def test_a_small_cohort_reports_no_extremes(database: _Database, tmp_path: Path) -> None:
    database.rows = _rows()[:19]

    _run(tmp_path, "--season-type", "postseason")

    report = json.loads((tmp_path / "player-metrics-2026-postseason.json").read_text("utf-8"))
    assert database.request["season_type"] is SeasonType.POSTSEASON
    assert report["qualification_minutes"] == 100
    assert report["qualified_players"] == 19
    assert report["metrics"]["bpm"]["top"] == report["metrics"]["bpm"]["bottom"] == []


def test_a_season_without_rows_fails_and_writes_nothing(
    database: _Database, tmp_path: Path
) -> None:
    result = _run(tmp_path)

    assert result.exit_code == 1
    assert "no regular aggregate rows" in result.output
    assert list(tmp_path.iterdir()) == []
    assert database.engine.disposed


def test_a_rerun_is_accepted_and_a_different_report_is_never_replaced(
    database: _Database, tmp_path: Path
) -> None:
    database.rows = _rows()
    assert _run(tmp_path).exit_code == 0
    path = tmp_path / "player-metrics-2026-regular.json"
    first = path.read_bytes()

    assert _run(tmp_path).exit_code == 0
    database.rows = _rows()[:22]
    result = _run(tmp_path)

    assert result.exit_code == 1
    assert "different content" in " ".join(result.output.split())
    assert path.read_bytes() == first
    assert list(tmp_path.iterdir()) == [path]


def test_an_unknown_season_type_is_a_usage_error(database: _Database, tmp_path: Path) -> None:
    assert _run(tmp_path, "--season-type", "play_in").exit_code == 2


def _evaluate(output: Path) -> Any:
    return runner.invoke(main.app, ["features", "evaluate-shrinkage", "--output", str(output)])


def test_the_shrinkage_report_reads_every_regular_season_in_one_snapshot(
    database: _Database, tmp_path: Path
) -> None:
    database.rows = [make_row("star01"), make_row("reserve01", RESERVE)]

    result = _evaluate(tmp_path / "new")

    assert result.exit_code == 0, result.output
    assert _FakeSession.options == {
        "isolation_level": "REPEATABLE READ",
        "postgresql_readonly": True,
    }
    assert database.seasons == list(range(2000, 2027))
    assert database.request["season_type"] is SeasonType.REGULAR
    assert database.engine.disposed
    (path,) = (tmp_path / "new").iterdir()
    assert path.name == "shrinkage-evaluation.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    summary = json.loads(result.stdout)
    for rate, site_prior in {"fg3": 100, "ft": 50, "rim_fg": 50}.items():
        assert report["rates"][rate]["site_prior"] == site_prior
        assert report["rates"][rate]["pairs"] == {"fit": 46, "held_out": 6}
        for key, value in summary[rate].items():
            assert report["rates"][rate][key] == value


def test_a_shrinkage_rerun_is_accepted_and_a_different_report_is_never_replaced(
    database: _Database, tmp_path: Path
) -> None:
    database.rows = [make_row("star01"), make_row("reserve01", RESERVE)]
    assert _evaluate(tmp_path).exit_code == 0
    path = tmp_path / "shrinkage-evaluation.json"
    first = path.read_bytes()

    assert _evaluate(tmp_path).exit_code == 0
    database.rows = [make_row("star01"), make_row("reserve01")]
    result = _evaluate(tmp_path)

    assert result.exit_code == 1
    assert "different content" in " ".join(result.output.split())
    assert path.read_bytes() == first


def test_a_missing_season_stops_the_shrinkage_evaluation(
    database: _Database, tmp_path: Path
) -> None:
    database.rows = [make_row("star01"), make_row("reserve01", RESERVE)]
    database.empty_season = 2013

    result = _evaluate(tmp_path)

    assert result.exit_code == 1
    assert "[2013]" in result.output
    assert list(tmp_path.iterdir()) == []
