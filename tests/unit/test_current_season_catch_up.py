"""Bounded catch-up batches: the contract, the pre-request refusals, and every way to stop.

No test touches the network: the real client runs over `httpx.MockTransport`.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from nba_data.cli.main import app
from nba_data.config.settings import MINIMUM_SCRAPER_DELAY_SECONDS, Settings, get_settings
from nba_data.scraping import current_season_catch_up as catch_up
from nba_data.scraping.cache import CacheFetchMetadata, HtmlCache
from nba_data.scraping.client import BasketballReferenceClient
from nba_data.scraping.current_season_manifest import (
    CurrentSeasonManifestError,
    validate_current_season_manifest,
)
from nba_data.scraping.game_pilot_manifest import box_score_url
from nba_data.scraping.game_season_manifest import validate_game_season_manifest
from nba_data.scraping.snapshot_cache import SnapshotCache

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "html"
SEASON_PAGE = (FIXTURES / "league_schedule_2027_trimmed.html").read_text(encoding="utf-8")
BASE = "https://www.basketball-reference.com"
USER_AGENT = "nba-data-tests/0.1 contact:tests@nba-data.invalid"
MONTHS = ("october", "november", "december", "january", "february", "march", "april")
# 30 real codes, so 15 games a day.
TEAMS = [
    "ATL",
    "BOS",
    "BRK",
    "CHI",
    "CHO",
    "CLE",
    "DAL",
    "DEN",
    "DET",
    "GSW",
    "HOU",
    "IND",
    "LAC",
    "LAL",
    "MEM",
    "MIA",
    "MIL",
    "MIN",
    "NOP",
    "NYK",
    "OKC",
    "ORL",
    "PHI",
    "PHO",
    "POR",
    "SAC",
    "SAS",
    "TOR",
    "UTA",
    "WAS",
]

Game = tuple[date, str, str]


def _games(count: int, first: date = date(2026, 10, 20)) -> list[Game]:
    return [
        (first + timedelta(days=i // 15), TEAMS[2 * (i % 15)], TEAMS[2 * (i % 15) + 1])
        for i in range(count)
    ]


def _id(game: Game) -> str:
    return f"{game[0]:%Y%m%d}0{game[2]}"


def _row(game: Game, *, scored: bool) -> str:
    day, visitor, home = game
    points, box = (
        ("100", f'<a href="/boxscores/{_id(game)}.html">Box Score</a>') if scored else ("", "")
    )
    return (
        f'<tr><th csk="{_id(game)}" data-stat="date_game" scope="row"><a href="/boxscores/index.fcgi'
        f'?month={day.month}&amp;day={day.day}&amp;year={day.year}">{day:%a, %b} {day.day}, {day.year}'
        '</a></th><td data-stat="game_start_time">7:00p</td>'
        f'<td data-stat="visitor_team_name"><a href="/teams/{visitor}/2027.html">{visitor}</a></td>'
        f'<td data-stat="visitor_pts">{points}</td>'
        f'<td data-stat="home_team_name"><a href="/teams/{home}/2027.html">{home}</a></td>'
        f'<td data-stat="home_pts">{points and "101"}</td>'
        f'<td data-stat="box_score_text">{box}</td><td data-stat="overtimes"></td>'
        '<td data-stat="attendance"></td><td data-stat="game_duration"></td>'
        '<td data-stat="arena_name">Arena</td><td data-stat="game_remarks"></td></tr>'
    )


def _page(rows: str) -> str:
    head, _, rest = SEASON_PAGE.partition("<tbody>")
    return f"{head}<tbody>{rows}</tbody>{rest.partition('</tbody>')[2]}"


def _box(game: Game) -> str:
    _, visitor, home = game
    return (
        f'<!DOCTYPE html><html><head><link rel="canonical" href="{box_score_url(_id(game))}"></head>'
        f'<body><div class="scorebox"><div><a href="/teams/{visitor}/2027.html">{visitor}</a></div>'
        f'<div><a href="/teams/{home}/2027.html">{home}</a></div></div></body></html>'
    )


class World:
    """Snapshots and an archive on disk, and the site a mock transport serves."""

    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.root = root
        self.snapshots = SnapshotCache(root / "snapshots")
        self.archive = HtmlCache(root / "html")
        self.stamp = datetime(2026, 12, 31, tzinfo=UTC)
        self.responses: dict[str, Callable[[], httpx.Response]] = {}
        self.sent: list[tuple[float, str]] = []
        self.now = 1000.0
        self.settings = Settings(
            _env_file=None,
            scraper_user_agent=USER_AGENT,
            scraper_max_requests_per_minute=10,
            scraper_cache_dir=str(root / "html"),
            scraper_snapshot_dir=str(root / "snapshots"),
        )
        monkeypatch.setattr(catch_up, "BasketballReferenceClient", self._client)

    def _client(self, settings: Settings, **options: Any) -> BasketballReferenceClient:
        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            self.sent.append((self.now, url))
            return self.responses[url]()

        def sleep(seconds: float) -> None:
            self.now += seconds

        return BasketballReferenceClient(
            settings,
            http_client=httpx.Client(transport=httpx.MockTransport(handler)),
            sleeper=sleep,
            clock=lambda: self.now,
            **options,
        )

    def schedule(self, scored: list[Game], unscored: list[Game] | None = None) -> None:
        rows: dict[str, str] = {}
        for games, is_scored in ((scored, True), (unscored or [], False)):
            for game in games:
                month = f"{game[0]:%B}".lower()
                rows[month] = rows.get(month, "") + _row(game, scored=is_scored)
                if is_scored:
                    self.serve(game, _box(game))
        # Every linked month needs a game, or the plan fails closed.
        for index, month in enumerate(MONTHS):
            if month not in rows:
                day = date(2026 + (index > 2), (10 + index - 1) % 12 + 1, 15)
                rows[month] = _row((day, "ATL", "BOS"), scored=False)
        self.stamp += timedelta(days=1)
        for url, html in (
            (f"{BASE}/leagues/NBA_2027_games.html", SEASON_PAGE),
            *((f"{BASE}/leagues/NBA_2027_games-{m}.html", _page(r)) for m, r in rows.items()),
        ):
            metadata = CacheFetchMetadata(fetched_at=self.stamp, http_status=200, final_url=url)
            self.snapshots.write(url, html, metadata)

    def serve(self, game: Game, html: str) -> None:
        self.responses[box_score_url(_id(game))] = lambda: httpx.Response(200, text=html)

    def batch(self, size: int = 150, **changes: Any) -> Path:
        raw = catch_up.draft(self.snapshots, self.archive, size)
        raw.update(
            status="approved",
            approved_by_owner=True,
            approved_at="2026-12-31T12:00:00+00:00",
            approval_basis="Test fixture approval.",
        )
        raw.update(changes)
        path = self.root / f"batch-{len(list(self.root.glob('batch-*')))}.json"
        path.write_text(json.dumps(raw), encoding="utf-8")
        return path

    def run(self, path: Path, **options: Any) -> dict[str, Any]:
        return catch_up.run_batch(path, self.settings, live=True, **options)


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    get_settings.cache_clear()
    return World(tmp_path, monkeypatch)


@pytest.mark.unit
@pytest.mark.parametrize("count", [150, 151, 400])
def test_a_draft_takes_the_oldest_missing_games_up_to_the_ceiling(world: World, count: int) -> None:
    games = _games(count)
    world.schedule(games)

    raw = catch_up.draft(world.snapshots, world.archive, 150)

    assert [entry["game_id"] for entry in raw["entries"]] == sorted(map(_id, games))[:150]
    assert raw["backlog_at_draft"] == {
        "missing_box_scores": count,
        "remaining_after_batch": count - 150,
    }
    assert (raw["status"], raw["approved_by_owner"]) == ("draft", False)


@pytest.mark.unit
@pytest.mark.parametrize("size", [0, 151])
def test_a_batch_size_outside_the_ceiling_is_refused(world: World, size: int) -> None:
    world.schedule(_games(2))

    with pytest.raises(ValueError, match="between 1 and 150"):
        catch_up.draft(world.snapshots, world.archive, size)


@pytest.mark.unit
def test_an_empty_backlog_or_a_missing_month_writes_no_draft(world: World) -> None:
    with pytest.raises(ValueError):
        catch_up.draft(world.snapshots, world.archive, 150)
    world.schedule([])
    with pytest.raises(ValueError, match="archived box score"):
        catch_up.draft(world.snapshots, world.archive, 150)


def _change(path: str, value: Any) -> Callable[[dict[str, Any]], None]:
    def apply(raw: dict[str, Any]) -> None:
        target: Any = raw
        *parents, last = path.split(".")
        for key in parents:
            target = target[int(key) if key.isdigit() else key]
        target[last] = value

    return apply


def _repeat_first(raw: dict[str, Any]) -> None:
    raw["entries"][1] = raw["entries"][0]


def _reverse(raw: dict[str, Any]) -> None:
    raw["entries"].reverse()


@pytest.mark.unit
@pytest.mark.parametrize(
    "change",
    [
        _change("kind", "current_season_refresh"),
        _change("manifest_id", " "),
        _change("status", "draft"),
        _change("approved_by_owner", False),
        _change("approved_at", "2026-12-31T12:00:00"),
        _change("approval_basis", ""),
        _change("scope.season_end_year", 2026),
        _change("scope.page_type", "team"),
        _change("scope.max_urls", 151),
        _change("scope.max_urls", True),
        _change("scope.max_live_requests", 151),
        _change("scope.max_live_requests", 2),
        _change("acquisition_policy.cache_first", False),
        _change("acquisition_policy.stop_on_first_failure", False),
        _change("acquisition_policy.requests_per_minute", 11),
        _change("acquisition_policy.max_requests_per_minute", 21),
        _change("acquisition_policy.archive_write_target", "elsewhere"),
        _change("entries", []),
        _change("entries.0.url", "https://example.com/boxscores/202610200BOS.html"),
        _change("entries.0.game_id", "202610200TOT"),
        _change("entries.0.game_id", "2026-10-20BOS"),
        _change("entries.0.season_end_year", 2026),
        _change("entries.0.page_type", "play_by_play"),
        _repeat_first,
        _reverse,
    ],
)
def test_every_contract_violation_is_refused_before_a_client_exists(
    world: World, monkeypatch: pytest.MonkeyPatch, change: Callable[[dict[str, Any]], None]
) -> None:
    world.schedule(_games(3))
    path = world.batch()
    raw = json.loads(path.read_text(encoding="utf-8"))
    change(raw)
    path.write_text(json.dumps(raw), encoding="utf-8")
    monkeypatch.setattr(
        catch_up, "BasketballReferenceClient", lambda *_a, **_k: pytest.fail("client created")
    )

    with pytest.raises(ValueError):
        world.run(path)


@pytest.mark.unit
def test_151_entries_are_refused_whatever_the_scope_says(world: World) -> None:
    world.schedule(_games(151))
    path = world.batch()
    raw = json.loads(path.read_text(encoding="utf-8"))
    last = sorted(map(_id, _games(151)))[-1]
    raw["entries"].append({**raw["entries"][0], "game_id": last, "url": box_score_url(last)})
    path.write_text(json.dumps(raw), encoding="utf-8")

    with pytest.raises(ValueError, match="outside the approved bounds"):
        world.run(path)
    assert world.sent == []


@pytest.mark.unit
def test_manifest_kinds_are_not_interchangeable(world: World) -> None:
    world.schedule(_games(1))
    raw = json.loads(world.batch().read_text(encoding="utf-8"))

    with pytest.raises(CurrentSeasonManifestError):
        validate_current_season_manifest(raw, require_approval=True)
    with pytest.raises(ValueError):
        validate_game_season_manifest(raw, require_approval=True)


@pytest.mark.unit
def test_a_game_no_longer_scored_makes_the_batch_stale(world: World) -> None:
    games = _games(3)
    world.schedule(games)
    path = world.batch()
    world.schedule(games[:2], unscored=[games[2]])

    with pytest.raises(ValueError, match="no longer scored"):
        world.run(path)
    assert world.sent == []


@pytest.mark.unit
def test_settings_faster_than_the_batch_or_without_a_contact_are_refused(world: World) -> None:
    world.schedule(_games(1))
    path = world.batch()
    world.settings = world.settings.model_copy(update={"scraper_max_requests_per_minute": 11})
    with pytest.raises(ValueError):
        world.run(path)
    default_agent = str(Settings.model_fields["scraper_user_agent"].default)
    world.settings = world.settings.model_copy(
        update={"scraper_max_requests_per_minute": 10, "scraper_user_agent": default_agent}
    )
    with pytest.raises(ValueError):
        world.run(path)
    assert world.sent == []


@pytest.mark.unit
def test_batches_drain_the_backlog_and_a_rerun_requests_nothing(world: World) -> None:
    world.schedule(_games(400))

    for missing in (250, 100, 0):
        path = world.batch()
        entries = json.loads(path.read_text(encoding="utf-8"))["entries"]
        before = len(world.sent)
        report = world.run(path)
        assert report["completed"] and report["stopped_reason"] is None
        assert report["coverage"]["missing_after"] == missing
        assert world.sent[before][1] == entries[0]["url"]
        next_id = report["coverage"]["next_game_id"]
        sent = len(world.sent)
        again = world.run(path)
        assert (again["live_request_count"], len(world.sent)) == (0, sent)
        assert again["cache_hits"] == len(entries)
        if next_id:
            draft = catch_up.draft(world.snapshots, world.archive, 150)
            assert draft["entries"][0]["game_id"] == next_id

    times = [moment for moment, _ in world.sent]
    gaps = [b - a for a, b in zip(times, times[1:], strict=False) if b > a]
    assert min(gaps) >= MINIMUM_SCRAPER_DELAY_SECONDS


@pytest.mark.unit
def test_the_budget_counts_retries_and_a_rerun_resumes(world: World) -> None:
    games = _games(3)
    world.schedule(games)
    first = box_score_url(sorted(map(_id, games))[0])
    good = world.responses[first]
    world.responses[first] = lambda: httpx.Response(503)
    path = world.batch()

    report = world.run(path, max_fetches=2)

    assert (report["live_request_count"], len(world.sent)) == (2, 2)
    assert report["coverage"]["missing_after"] == 3
    assert report["stopped_reason"] == "max_fetches"
    world.responses[first] = good
    assert world.run(path)["completed"]

    with pytest.raises(ValueError, match="positive"):
        world.run(path, max_fetches=0)


@pytest.mark.unit
def test_max_fetches_stops_cleanly_between_pages(world: World) -> None:
    world.schedule(_games(3))

    report = world.run(world.batch(), max_fetches=2)

    assert (report["stopped_reason"], report["fetched"]) == ("max_fetches", 2)
    assert report["completed"] is False
    assert report["coverage"]["missing_after"] == 1


@pytest.mark.unit
def test_the_first_429_ends_the_batch(world: World) -> None:
    games = _games(3)
    world.schedule(games)
    second = box_score_url(sorted(map(_id, games))[1])
    world.responses[second] = lambda: httpx.Response(429, headers={"Retry-After": "300"})

    report = world.run(world.batch())

    assert [url for _, url in world.sent].count(second) == 1
    assert world.sent[-1][1] == second
    assert report["stopped_reason"] == "rate_limited"
    assert (report["stopped_at_url"], report["retry_after_seconds"]) == (second, 300.0)
    assert report["coverage"]["missing_after"] == 2


@pytest.mark.unit
@pytest.mark.parametrize(
    "bad",
    [
        "<!DOCTYPE html><html><body>Checking your browser</body></html>",
        "not html at all",
        _box((date(2026, 10, 20), "BOS", "ATL")),
        _box((date(2026, 10, 20), "ATL", "BOS")).replace("/teams/ATL/", "/teams/CHI/"),
    ],
    ids=["challenge page", "not html", "another game", "wrong visitor"],
)
def test_a_page_that_is_not_the_requested_game_is_never_archived(world: World, bad: str) -> None:
    game = (date(2026, 10, 20), "ATL", "BOS")
    world.schedule([game])
    path = world.batch()
    world.serve(game, bad)

    report = world.run(path)

    assert report["stopped_reason"] == "failed"
    assert not world.archive.exists(box_score_url(_id(game)))
    assert report["coverage"]["missing_after"] == 1
    world.serve(game, _box(game))
    assert world.run(path)["completed"]


@pytest.mark.unit
def test_a_failed_write_stops_the_batch_without_claiming_coverage(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.schedule(_games(2))

    def full_disk(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("disk full")

    with monkeypatch.context() as patched:
        patched.setattr(catch_up, "write_html_to_cache_safely", full_disk)
        report = world.run(world.batch())

    assert (report["stopped_reason"], report["fetched"]) == ("failed", 0)
    assert report["error_details"] == "disk full"
    assert (len(world.sent), report["coverage"]["missing_after"]) == (1, 2)


@pytest.mark.unit
@pytest.mark.parametrize("error", [ValueError, catch_up.SnapshotCacheError, catch_up.CacheMetadataError])
def test_unreadable_coverage_is_reported_as_unknown_not_zero(
    world: World, monkeypatch: pytest.MonkeyPatch, error: type[Exception]
) -> None:
    world.schedule(_games(1))
    path = world.batch()
    real, calls = catch_up.coverage, []

    def second_call_fails(*args: Any) -> Any:
        calls.append(args)
        if len(calls) > 1:
            raise error("snapshot unreadable")
        return real(*args)

    monkeypatch.setattr(catch_up, "coverage", second_call_fails)

    report = world.run(path)

    assert report["coverage"] is None
    assert (report["coverage_error"], report["completed"]) == ("snapshot unreadable", False)


def _env(monkeypatch: pytest.MonkeyPatch, world: World) -> None:
    monkeypatch.setenv("SCRAPER_CACHE_DIR", str(world.root / "html"))
    monkeypatch.setenv("SCRAPER_SNAPSHOT_DIR", str(world.root / "snapshots"))
    monkeypatch.setenv("SCRAPER_MAX_REQUESTS_PER_MINUTE", "10")
    monkeypatch.setenv("SCRAPER_USER_AGENT", USER_AGENT)


@pytest.mark.unit
@pytest.mark.parametrize("flags", [[], ["--owner-approved"], ["--execute-approved-manifest"]])
def test_cli_needs_both_flags_before_it_reads_the_manifest(
    world: World, monkeypatch: pytest.MonkeyPatch, flags: list[str]
) -> None:
    _env(monkeypatch, world)
    command = ["acquisition", "acquire-current-season-catch-up", "does-not-exist.json", *flags]

    assert CliRunner().invoke(app, command).exit_code == 1
    assert world.sent == []


@pytest.mark.unit
def test_cli_plans_dry_runs_and_refuses_a_draft(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    _env(monkeypatch, world)
    world.schedule(_games(3))
    draft = world.root / "drafts" / "one.json"
    runner = CliRunner()
    plan = ["acquisition", "plan-current-season-catch-up", "--output", str(draft)]

    assert runner.invoke(app, [*plan, "--batch-size", "2"]).exit_code == 0
    written = draft.read_text(encoding="utf-8")
    assert len(json.loads(written)["entries"]) == 2
    assert runner.invoke(app, plan).exit_code == 2
    assert draft.read_text(encoding="utf-8") == written

    dry = runner.invoke(app, ["acquisition", "dry-run-current-season-catch-up", str(draft)])
    assert dry.exit_code == 0
    assert json.loads(dry.stdout)["planned_fetches"] == 2
    repeated = runner.invoke(
        app, ["acquisition", "dry-run-current-season-catch-up", str(draft), "--output", str(draft)]
    )
    assert repeated.exit_code == 2
    assert draft.read_text(encoding="utf-8") == written

    live = ["acquisition", "acquire-current-season-catch-up", str(draft)]
    flags = ["--owner-approved", "--execute-approved-manifest"]
    assert runner.invoke(app, [*live, *flags]).exit_code == 2
    assert world.sent == []


@pytest.mark.unit
def test_cli_exit_code_separates_a_failure_from_a_spent_budget(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    _env(monkeypatch, world)
    games = _games(3)
    world.schedule(games)
    path = world.batch()
    live = [
        "acquisition", "acquire-current-season-catch-up", str(path),
        "--owner-approved", "--execute-approved-manifest",
    ]  # fmt: skip
    runner = CliRunner()

    assert runner.invoke(app, [*live, "--max-fetches", "1"]).exit_code == 0
    last = box_score_url(sorted(map(_id, games))[2])
    world.responses[last] = lambda: httpx.Response(429, headers={"Retry-After": "60"})
    assert runner.invoke(app, live).exit_code == 1


@pytest.mark.unit
def test_cli_requests_nothing_unless_the_report_can_be_kept(
    world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _env(monkeypatch, world)
    world.schedule(_games(2))
    report = tmp_path / "batch-1.json"
    live = [
        "acquisition", "acquire-current-season-catch-up", str(world.batch()),
        "--owner-approved", "--execute-approved-manifest", "--output", str(report),
    ]  # fmt: skip
    report.write_text("an earlier batch", encoding="utf-8")

    assert CliRunner().invoke(app, live).exit_code == 2
    assert world.sent == []
    assert report.read_text(encoding="utf-8") == "an earlier batch"

    live[-1] = str(tmp_path / "batch-2.json")
    assert CliRunner().invoke(app, live).exit_code == 0
    assert json.loads(Path(live[-1]).read_text(encoding="utf-8"))["fetched"] == 2
