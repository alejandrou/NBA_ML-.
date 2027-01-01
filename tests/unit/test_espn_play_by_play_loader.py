"""Actor resolution, game matching, and the CLI guards of the event-feed load.

The writes themselves run in `tests/integration/test_play_by_play_postgres.py`.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import psycopg
import pytest
from sqlalchemy import create_engine
from typer.testing import CliRunner

from nba_data.cli import main as cli
from nba_data.scraping.cache import HtmlCache
from nba_data.scraping.loaders import espn_play_by_play as loader
from nba_data.scraping.loaders.espn_play_by_play import (
    SOURCE_COUNTERS,
    TARGET_COUNTERS,
    ActorVotes,
    compatible_name,
    match_games,
    same_name,
)
from nba_data.scraping.snapshot_cache import CURRENT_SEASON_END_YEAR

SHA = "a" * 64


def _line(athlete: int, name: str, *counters: int) -> dict[str, Any]:
    values = [*counters, *[0] * (len(SOURCE_COUNTERS) - len(counters))]
    return {"athlete_id": athlete, "name": name, **dict(zip(SOURCE_COUNTERS, values, strict=True))}


def _roster(player: int, name: str, *counters: int) -> dict[str, Any]:
    values = [*counters, *[0] * (len(TARGET_COUNTERS) - len(counters))]
    return {
        "player_id": player,
        "full_name": name,
        **dict(zip(TARGET_COUNTERS, values, strict=True)),
    }


@pytest.mark.unit
@pytest.mark.parametrize(
    ("first", "second", "same", "compatible"),
    [
        ("Nikola Jokić", "Nikola Jokic", True, True),
        ("Trey Jemison III", "Trey Jemison", True, True),
        ("P.J. Washington", "PJ Washington", True, True),
        ("Vincent Edwards", "Vince Edwards", False, True),
        ("Marcus Morris", "Markieff Morris", False, True),
        ("Jalen Williams", "Jaylin Williams", False, True),
        ("Jalen Green", "Jalen Brown", False, False),
        ("Nene", "Nene", True, False),
        ("", "", False, False),
    ],
)
def test_names_compare_without_accents_punctuation_or_suffixes(
    first: str, second: str, same: bool, compatible: bool
) -> None:
    assert (same_name(first, second), compatible_name(first, second)) == (same, compatible)


@pytest.mark.unit
def test_a_shared_line_and_name_identify_a_player_in_one_game() -> None:
    votes = ActorVotes()
    votes.add(1, _line(50, "Trey Jemison III", 4, 2, 2), [_roster(7, "Trey Jemison", 4, 2, 2)])

    assert votes.resolve() == {50: 7}


@pytest.mark.unit
def test_a_name_without_a_shared_line_identifies_nobody() -> None:
    votes = ActorVotes()
    votes.add(1, _line(50, "John Smith", 9, 3, 5), [_roster(7, "John Smith", 4, 2, 2)])
    votes.add(2, _line(51, "Empty Line"), [_roster(8, "Empty Line")])

    assert votes.resolve() == {}


@pytest.mark.unit
def test_a_line_under_another_name_needs_two_games_and_enough_shots() -> None:
    roster = [_roster(7, "Current Name", 9, 3, 5), _roster(8, "Someone Else", 2, 1, 1)]
    once, twice, few_shots = ActorVotes(), ActorVotes(), ActorVotes()
    once.add(1, _line(50, "Old Alias", 9, 3, 5), roster)
    for game in (1, 2):
        twice.add(game, _line(50, "Old Alias", 9, 3, 5), roster)
        few_shots.add(game, _line(50, "Old Alias", 2, 1, 1), roster)

    assert once.resolve() == {}
    assert twice.resolve() == {50: 7}
    assert few_shots.resolve() == {}


@pytest.mark.unit
def test_teammates_with_the_same_initial_and_line_cast_no_vote() -> None:
    votes = ActorVotes()
    votes.add(
        1,
        _line(50, "M. Morris", 9, 3, 5),
        [_roster(7, "Marcus Morris", 9, 3, 5), _roster(8, "Markieff Morris", 9, 3, 5)],
    )

    assert votes.resolve() == {}


@pytest.mark.unit
def test_conflicting_votes_resolve_to_nobody() -> None:
    votes = ActorVotes()
    votes.add(1, _line(50, "Same Name", 9, 3, 5), [_roster(7, "Same Name", 9, 3, 5)])
    votes.add(2, _line(50, "Same Name", 8, 3, 5), [_roster(8, "Same Name", 8, 3, 5)])

    assert votes.resolve() == {}


@pytest.mark.unit
def test_a_reissued_id_is_the_same_player_unless_both_lines_differ_in_one_game() -> None:
    def votes(shared_line: tuple[int, ...]) -> ActorVotes:
        result = ActorVotes()
        result.add(1, _line(50, "Isaiah Canaan", 5, 2, 7), [_roster(7, "Isaiah Canaan", 5, 2, 7)])
        result.add(2, _line(51, "Isaiah Canaan", 6, 2, 7), [_roster(7, "Isaiah Canaan", 6, 2, 7)])
        # 201811110: both ids are listed in one game.
        result.add(2, _line(50, "Isaiah Canaan", *shared_line), [])
        return result

    assert votes((6, 2, 7)).resolve() == {50: 7, 51: 7}
    assert votes(()).resolve() == {50: 7, 51: 7}
    assert votes((1, 0, 2)).resolve() == {}


GAME = {
    "id": 1, "bref": "202610210BOS", "game_date": date(2026, 10, 21), "home": "BOS",
    "away": "BRK", "home_tid": 10, "away_tid": 20, "hp": 101, "ap": 99,
}  # fmt: skip
SOURCE = {
    "game_id": 900, "periods": 4, "game_day": "2026-10-21", "home_team_id": 2,
    "away_team_id": 17, "home_team_abbr": "BOS", "away_team_abbr": "BKN", "home_score": 101,
    "away_score": 99, "pbp_source": "full", "nba_stats_fill": None, "play_count": 3,
}  # fmt: skip


def _match(
    monkeypatch: pytest.MonkeyPatch,
    games: list[dict[str, Any]],
    sources: list[dict[str, Any]],
    *,
    year: int = CURRENT_SEASON_END_YEAR,
    selected: list[str] | None = None,
) -> Any:
    result = SimpleNamespace(mappings=lambda: SimpleNamespace(all=lambda: games))
    bind = SimpleNamespace(execute=lambda *_args: result)
    monkeypatch.setattr(loader, "source_rows", lambda *_args: iter(sources))
    chosen = SimpleNamespace(games=[SimpleNamespace(game_id=g) for g in selected or []])
    monkeypatch.setattr(loader, "select_season_games", lambda *_args, **_kwargs: chosen)
    return match_games(bind, "archive", year, HtmlCache("unused"))  # type: ignore[arg-type]


@pytest.mark.unit
def test_games_match_by_date_teams_and_both_scores(monkeypatch: pytest.MonkeyPatch) -> None:
    other = {**SOURCE, "game_id": 901, "game_day": "2026-10-22"}

    matched, missing, documented = _match(monkeypatch, [GAME], [other, SOURCE])

    assert {gid: game["bref"] for gid, (game, _) in matched.items()} == {900: "202610210BOS"}
    assert (missing, documented) == ([], [])


@pytest.mark.unit
def test_a_score_disagreement_or_a_second_match_stops_the_season(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ValueError, match="final score differs"):
        _match(monkeypatch, [GAME], [{**SOURCE, "home_score": SOURCE["home_score"] + 3}])
    with pytest.raises(ValueError, match="two source games match"):
        _match(monkeypatch, [GAME], [SOURCE, {**SOURCE, "game_id": 901}])
    with pytest.raises(ValueError, match="no final game"):
        _match(monkeypatch, [], [SOURCE])


@pytest.mark.unit
def test_only_the_season_in_progress_may_lack_source_games(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, missing, _ = _match(monkeypatch, [GAME], [])
    assert missing == ["202610210BOS"]

    with pytest.raises(ValueError, match="lacks 1 core games"):
        _match(monkeypatch, [GAME], [], year=2026, selected=["202610210BOS"])


@pytest.mark.unit
def test_a_finished_season_must_be_exactly_the_reviewed_selection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    quarantined = "201703250LAC"
    _, _, documented = _match(
        monkeypatch, [GAME], [SOURCE], year=2017, selected=["202610210BOS", quarantined]
    )
    assert documented == [quarantined]

    with pytest.raises(ValueError, match="differ from the reviewed"):
        _match(monkeypatch, [GAME], [SOURCE], year=2017, selected=["202610210BOS", "201703260LAC"])


@pytest.mark.unit
def test_the_four_date_exceptions_match_one_day_late_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    game = {**GAME, "bref": "202002230POR", "game_date": date(2020, 2, 23), "home": "POR"}
    source = {**SOURCE, "game_id": 401161490, "home_team_abbr": "POR", "game_day": "2020-02-24"}

    matched, missing, _ = _match(monkeypatch, [game], [source])
    assert (list(matched), missing) == ([401161490], [])

    _, missing, _ = _match(monkeypatch, [game], [{**source, "game_day": "2020-02-26"}])
    assert missing == ["202002230POR"]


APPROVED = "--execute-approved-play-by-play-backfill"


def _args(*extra: str, season: str = "2026", sha: str = SHA, container: str = "box") -> list[str]:
    return [
        "backfill", "play-by-play", "--season", season, "--source-container", container,
        "--archive-sha256", sha, *extra,
    ]  # fmt: skip


@pytest.mark.unit
@pytest.mark.parametrize(
    "args",
    [
        _args(),
        _args(APPROVED, sha="A" * 64),
        _args(APPROVED, container="box; rm"),
        _args(APPROVED, season="2014"),
        _args(APPROVED, season=str(CURRENT_SEASON_END_YEAR + 1)),
    ],
)
def test_cli_refuses_before_connecting(monkeypatch: pytest.MonkeyPatch, args: list[str]) -> None:
    monkeypatch.setattr(cli, "create_db_engine", lambda *_: pytest.fail("connected"))

    assert CliRunner().invoke(cli.app, args).exit_code == 2


@pytest.mark.unit
def test_cli_refuses_a_persistent_target_from_unmerged_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(_url: str) -> None:
        raise cli.LoadTargetError("HEAD is not on origin/main")

    monkeypatch.setattr(cli, "require_load_target", refuse)
    monkeypatch.setattr(cli, "create_db_engine", lambda *_: pytest.fail("connected"))

    assert CliRunner().invoke(cli.app, _args(APPROVED)).exit_code == 1


@pytest.mark.unit
@pytest.mark.parametrize("error", [ValueError, psycopg.errors.CheckViolation])
def test_cli_reports_the_committed_seasons_when_a_later_one_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, error: type[Exception]
) -> None:
    engine = create_engine("sqlite://")

    def locked(_settings: Any) -> Iterator[Any]:
        with engine.connect() as connection:
            yield connection

    def season(_bind: Any, _container: str, year: int, *_args: Any) -> dict[str, Any]:
        if year == 2017:
            raise error("the source lacks a game")
        return {"added": 3, "reactivated": 0, "unchanged": 1}

    monkeypatch.setattr(cli, "_locked_load", cli.contextmanager(locked))
    monkeypatch.setattr(cli, "require_load_target", lambda _url: None)
    monkeypatch.setattr(cli, "load_season", season)
    output = tmp_path / "report.json"

    result = CliRunner().invoke(
        cli.app,
        _args("--season", "2017", "--season", "2016", APPROVED, "--output", str(output)),
    )

    assert result.exit_code == 1
    report = json.loads(output.read_text(encoding="utf-8"))
    assert [entry["season"] for entry in report["seasons"]] == [2016]
    assert report["completed"] is False
    assert report["error"] == "Season 2017 rolled back: the source lacks a game"
