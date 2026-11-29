from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from nba_data.cli.main import app
from nba_data.config.settings import get_settings
from nba_data.scraping.cache import HtmlCache
from nba_data.scraping.game_season_manifest import (
    GameSeasonManifest,
    validate_game_season_manifest,
)
from nba_data.validation.play_by_play_cache import (
    PAGE_NOT_CACHED,
    PAGE_UNREADABLE,
    PAGE_UNUSABLE,
    PlayByPlayCacheCheckError,
    check_play_by_play_cache,
)

BASE = "https://www.basketball-reference.com"
GAME_IDS = ("202310240DEN", "202310250NYK", "202312090LAL")
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "html"
NO_TABLE = "<!DOCTYPE html><html><body><p>Page not found</p></body></html>"
EMPTY_TABLE = (
    '<!DOCTYPE html><html><body><table id="pbp"><tr><th>Time</th></tr></table></body></html>'
)


def _quarters_page(team_play_quarters: tuple[int, ...]) -> str:
    """A #pbp table with a start marker for each of four quarters.

    Only the listed quarters get a team play; the others hold the marker alone.
    """

    rows = []
    for quarter, ordinal in enumerate(("1st", "2nd", "3rd", "4th"), start=1):
        rows.append(f'<tr id="q{quarter}"><th colspan="6">Quarter {quarter}</th></tr>')
        rows.append(f'<tr><td>12:00.0</td><td colspan="5">Start of {ordinal} quarter</td></tr>')
        if quarter in team_play_quarters:
            rows.append(
                "<tr><td>11:40.0</td><td>A. Player makes 2-pt jump shot</td>"
                "<td>+2</td><td>2-0</td><td></td><td></td></tr>"
            )
    body = "".join(rows)
    return f'<!DOCTYPE html><html><body><table id="pbp">{body}</table></body></html>'


def _page() -> str:
    return _quarters_page((1, 2, 3, 4))


@pytest.mark.unit
def test_the_trimmed_fixture_is_caught_missing_its_middle_quarters(tmp_path: Path) -> None:
    # The fixture keeps periods 1, 4 and 5 only: the highest period is 5, yet
    # two regulation quarters have no play, so it must not count as complete.
    cache = HtmlCache(tmp_path)
    trimmed = (FIXTURES / "play_by_play_202008170DEN_trimmed.html").read_text(encoding="utf-8")
    for game_id in GAME_IDS:
        cache.set(_url(game_id), trimmed)

    report = check_play_by_play_cache(_manifest(), cache=cache)

    assert report.unusable == 3
    assert report.problems[0].periods == 5
    assert report.problems[0].quarters_without_team_play == (2, 3)


def _url(game_id: str, page_type: str = "play_by_play") -> str:
    path = "boxscores/pbp" if page_type == "play_by_play" else "boxscores"
    return f"{BASE}/{path}/{game_id}.html"


def _raw(page_type: str = "play_by_play") -> dict[str, Any]:
    return {
        "manifest_id": "F8-041-test",
        "status": "draft",
        "approved_by_owner": False,
        "scope": {"season_end_year": 2024, "page_type": page_type, "max_urls": len(GAME_IDS)},
        "acquisition_policy": {
            "cache_first": True,
            "sequential": True,
            "stop_on_first_failure": True,
            "requests_per_minute": 10,
            "max_requests_per_minute": 20,
            "write_target": "HtmlCache .html.gz",
        },
        "entries": [
            {
                "page_type": page_type,
                "url": _url(game_id, page_type),
                "season_end_year": 2024,
                "game_id": game_id,
                "reason": "Test fixture.",
            }
            for game_id in GAME_IDS
        ],
    }


def _manifest(page_type: str = "play_by_play") -> GameSeasonManifest:
    return validate_game_season_manifest(_raw(page_type), require_approval=False)


@pytest.mark.unit
def test_every_cached_page_parsing_cleanly_passes(tmp_path: Path) -> None:
    cache = HtmlCache(tmp_path)
    for game_id in GAME_IDS:
        cache.set(_url(game_id), _page())

    report = check_play_by_play_cache(_manifest(), cache=cache)

    assert report.passed is True
    assert (report.total_pages, report.parsed, report.unusable) == (3, 3, 0)
    assert report.problems == ()


@pytest.mark.unit
def test_unusable_and_missing_pages_are_reported_not_passed(tmp_path: Path) -> None:
    cache = HtmlCache(tmp_path)
    cache.set(_url(GAME_IDS[0]), _page())
    cache.set(_url(GAME_IDS[1]), NO_TABLE)

    report = check_play_by_play_cache(_manifest(), cache=cache)

    assert report.passed is False
    assert (report.parsed, report.unusable, report.not_cached) == (1, 1, 1)
    unusable, missing = report.problems
    assert (unusable.game_id, unusable.status) == (GAME_IDS[1], PAGE_UNUSABLE)
    assert unusable.issue_codes == (
        "play_by_play_table_missing",
        "no_events",
        "quarter_without_team_play",
    )
    assert unusable.quarters_without_team_play == (1, 2, 3, 4)
    assert (missing.game_id, missing.status) == (GAME_IDS[2], PAGE_NOT_CACHED)


@pytest.mark.unit
def test_a_table_without_events_is_unusable(tmp_path: Path) -> None:
    cache = HtmlCache(tmp_path)
    for game_id in GAME_IDS:
        cache.set(_url(game_id), EMPTY_TABLE if game_id == GAME_IDS[0] else _page())

    report = check_play_by_play_cache(_manifest(), cache=cache)

    assert report.unusable == 1
    assert report.problems[0].issue_codes == ("no_events", "quarter_without_team_play")


@pytest.mark.unit
def test_a_bare_fourth_quarter_marker_does_not_make_a_page_complete(tmp_path: Path) -> None:
    cache = HtmlCache(tmp_path)
    marker_only = (
        '<!DOCTYPE html><html><body><table id="pbp">'
        '<tr><td>12:00.0</td><td colspan="5">Start of 4th quarter</td></tr>'
        "</table></body></html>"
    )
    cache.set(_url(GAME_IDS[0]), marker_only)
    cache.set(_url(GAME_IDS[1]), _quarters_page((1, 2, 3)))
    cache.set(_url(GAME_IDS[2]), _quarters_page((1, 2, 3, 4)))

    report = check_play_by_play_cache(_manifest(), cache=cache)

    marker, three_quarters = report.problems
    assert (marker.periods, marker.issue_codes) == (4, ("quarter_without_team_play",))
    assert marker.quarters_without_team_play == (1, 2, 3, 4)
    assert three_quarters.periods == 4
    assert three_quarters.quarters_without_team_play == (4,)
    assert (report.parsed, report.unusable) == (1, 2)


@pytest.mark.unit
def test_a_corrupt_cache_file_is_reported_and_the_scan_continues(tmp_path: Path) -> None:
    cache = HtmlCache(tmp_path)
    for game_id in GAME_IDS:
        cache.set(_url(game_id), _page())
    cache.path_for_url(_url(GAME_IDS[0])).write_bytes(b"not gzip at all")
    truncated = cache.path_for_url(_url(GAME_IDS[1]))
    truncated.write_bytes(truncated.read_bytes()[:40])

    report = check_play_by_play_cache(_manifest(), cache=cache)

    assert report.passed is False
    assert (report.unreadable, report.parsed) == (2, 1)
    assert [check.status for check in report.problems] == [PAGE_UNREADABLE, PAGE_UNREADABLE]
    assert all(check.issue_codes == ("cache_file_unreadable",) for check in report.problems)
    assert all(check.detail for check in report.problems)


@pytest.mark.unit
def test_a_box_score_manifest_is_refused(tmp_path: Path) -> None:
    with pytest.raises(PlayByPlayCacheCheckError, match="not play_by_play"):
        check_play_by_play_cache(_manifest("box_score"), cache=HtmlCache(tmp_path))


@pytest.mark.unit
def test_cli_fails_on_an_unusable_page_and_writes_the_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SCRAPER_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    cache = HtmlCache(tmp_path / "cache")
    for game_id in GAME_IDS:
        cache.set(_url(game_id), _page())
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(_raw()), encoding="utf-8")
    output = tmp_path / "check.json"
    args = ["validate", "play-by-play-cache", str(manifest_path), "--output", str(output)]

    try:
        clean = CliRunner().invoke(app, args)
        assert clean.exit_code == 0, clean.output
        assert json.loads(output.read_text(encoding="utf-8"))["passed"] is True

        cache.path_for_url(_url(GAME_IDS[1])).unlink()
        cache.set(_url(GAME_IDS[1]), NO_TABLE)
        failed = CliRunner().invoke(app, args)
        assert failed.exit_code == 1
        written = json.loads(output.read_text(encoding="utf-8"))
        assert written["unusable"] == 1
        assert written["problems"][0]["game_id"] == GAME_IDS[1]

        cache.path_for_url(_url(GAME_IDS[2])).write_bytes(b"corrupt")
        corrupt = CliRunner().invoke(app, args)
        assert corrupt.exit_code == 1
        written = json.loads(output.read_text(encoding="utf-8"))
        assert (written["unusable"], written["unreadable"]) == (1, 1)
    finally:
        get_settings.cache_clear()
