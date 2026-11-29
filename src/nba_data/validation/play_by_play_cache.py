"""Offline check that a play-by-play manifest's cached pages are usable (F8-041).

The acquisition counts any cached page as done, so a rerun that fetches nothing
reports `completed: true` even if a cached page holds no play-by-play. This
check parses every page a play-by-play season manifest lists, from the cache
only, and reports each page that is missing, cannot be read, has no `#pbp`
table, has no events, lacks a team play in any of the four quarters, or parses
with issues. A quarter counts only through a visitor or home play: a bare
"Start of 4th quarter" marker proves nothing about the quarter's events.

A file that cannot be read is reported for its game and the scan continues, so
one corrupt file never hides the rest of the season.

It counts problems, it fixes none. Pure reading: no network, no writes.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass

from nba_data.scraping.cache import HtmlCache
from nba_data.scraping.game_pilot_manifest import PAGE_TYPE_PLAY_BY_PLAY
from nba_data.scraping.game_season_manifest import GameSeasonManifest
from nba_data.scraping.parsers.play_by_play import (
    REGULATION_PERIODS,
    SIDE_HOME,
    SIDE_VISITOR,
    parse_play_by_play_page,
)

PAGE_PARSED = "parsed"
PAGE_NOT_CACHED = "not_cached"
PAGE_UNUSABLE = "unusable"
PAGE_UNREADABLE = "unreadable"

# gzip.BadGzipFile is an OSError; a truncated stream raises EOFError.
_UNREADABLE_ERRORS = (OSError, EOFError, UnicodeDecodeError, zlib.error)


class PlayByPlayCacheCheckError(ValueError):
    """Raised when the manifest cannot be checked as play-by-play."""


@dataclass(frozen=True)
class PlayByPlayPageCheck:
    game_id: str | None
    url: str
    status: str
    events: int
    periods: int
    issue_codes: tuple[str, ...]
    quarters_without_team_play: tuple[int, ...] = ()
    detail: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "game_id": self.game_id,
            "url": self.url,
            "status": self.status,
            "events": self.events,
            "periods": self.periods,
            "issue_codes": list(self.issue_codes),
            "quarters_without_team_play": list(self.quarters_without_team_play),
            "detail": self.detail,
        }


@dataclass(frozen=True)
class PlayByPlayCacheReport:
    manifest_id: str
    season_end_year: int
    total_pages: int
    parsed: int
    not_cached: int
    unusable: int
    unreadable: int
    problems: tuple[PlayByPlayPageCheck, ...]

    @property
    def passed(self) -> bool:
        return self.total_pages > 0 and self.parsed == self.total_pages

    def to_dict(self) -> dict[str, object]:
        return {
            "manifest_id": self.manifest_id,
            "season_end_year": self.season_end_year,
            "total_pages": self.total_pages,
            "parsed": self.parsed,
            "not_cached": self.not_cached,
            "unusable": self.unusable,
            "unreadable": self.unreadable,
            "passed": self.passed,
            "problems": [problem.to_dict() for problem in self.problems],
        }


def check_play_by_play_cache(
    manifest: GameSeasonManifest,
    *,
    cache: HtmlCache,
) -> PlayByPlayCacheReport:
    """Parse every page of a play-by-play manifest from the cache and report the bad ones."""

    if manifest.page_type != PAGE_TYPE_PLAY_BY_PLAY:
        msg = f"{manifest.manifest_id} is a {manifest.page_type} manifest, not play_by_play"
        raise PlayByPlayCacheCheckError(msg)

    checks = [_check_page(entry.url, entry.game_id, cache) for entry in manifest.entries]
    return PlayByPlayCacheReport(
        manifest_id=manifest.manifest_id,
        season_end_year=manifest.season_end_year,
        total_pages=len(checks),
        parsed=sum(check.status == PAGE_PARSED for check in checks),
        not_cached=sum(check.status == PAGE_NOT_CACHED for check in checks),
        unusable=sum(check.status == PAGE_UNUSABLE for check in checks),
        unreadable=sum(check.status == PAGE_UNREADABLE for check in checks),
        problems=tuple(check for check in checks if check.status != PAGE_PARSED),
    )


def _check_page(url: str, game_id: str | None, cache: HtmlCache) -> PlayByPlayPageCheck:
    try:
        html = cache.get(url)
    except _UNREADABLE_ERRORS as exc:
        detail = f"{type(exc).__name__}: {exc}"
        return PlayByPlayPageCheck(
            game_id, url, PAGE_UNREADABLE, 0, 0, ("cache_file_unreadable",), detail=detail
        )
    if html is None:
        return PlayByPlayPageCheck(game_id, url, PAGE_NOT_CACHED, 0, 0, ())

    parsed = parse_play_by_play_page(html)
    codes = sorted({issue.code for issue in parsed.issues})
    if not parsed.events:
        codes.append("no_events")
    played = {
        event.period for event in parsed.events if event.side in (SIDE_VISITOR, SIDE_HOME)
    }
    missing = tuple(q for q in range(1, REGULATION_PERIODS + 1) if q not in played)
    if missing:
        codes.append("quarter_without_team_play")
    status = PAGE_UNUSABLE if codes else PAGE_PARSED
    return PlayByPlayPageCheck(
        game_id,
        url,
        status,
        len(parsed.events),
        parsed.periods,
        tuple(dict.fromkeys(codes)),
        quarters_without_team_play=missing,
    )


__all__ = [
    "PAGE_NOT_CACHED",
    "PAGE_PARSED",
    "PAGE_UNREADABLE",
    "PAGE_UNUSABLE",
    "PlayByPlayCacheCheckError",
    "PlayByPlayCacheReport",
    "PlayByPlayPageCheck",
    "check_play_by_play_cache",
]
