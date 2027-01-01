"""Explicit, bounded batches of missing box scores for the current season."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from nba_data.config.settings import Settings
from nba_data.domain.team_codes import is_synthetic_team_code
from nba_data.scraping.cache import CacheMetadataError, HtmlCache
from nba_data.scraping.cache_writer import validate_html_for_cache, write_html_to_cache_safely
from nba_data.scraping.client import (
    BasketballReferenceClient,
    RateLimitExceededError,
    RequestBudgetExhaustedError,
)
from nba_data.scraping.current_season_acquisition import (
    validate_current_page,
    validate_current_season_acquisition_settings,
)
from nba_data.scraping.current_season_manifest import (
    ARCHIVE_WRITE_TARGET,
    MAX_BOX_SCORES_PER_RUN,
    _validate_approval,
)
from nba_data.scraping.current_season_planning import (
    PHASE_BOX_SCORE,
    PlannedPage,
    require_latest_month_pages,
)
from nba_data.scraping.game_pilot_manifest import box_score_url
from nba_data.scraping.snapshot_cache import (
    CURRENT_SEASON_END_YEAR,
    SnapshotCache,
    SnapshotCacheError,
)

KIND = "current_season_box_score_catch_up"


def scored_pages(snapshots: SnapshotCache) -> dict[str, PlannedPage]:
    pages = {}
    seen = set()
    for month, schedule in require_latest_month_pages(snapshots, CURRENT_SEASON_END_YEAR).items():
        for game in schedule.games:
            if game.game_id is None:
                continue
            if game.game_id in seen:
                raise ValueError(f"Duplicate scheduled game {game.game_id}")
            seen.add(game.game_id)
            if game.played:
                pages[game.game_id] = PlannedPage(
                    PHASE_BOX_SCORE,
                    box_score_url(game.game_id),
                    f"{game.game_date} {game.visitor_code} at {game.home_code}, scored on {month} snapshot",
                    month=month,
                    game_id=game.game_id,
                    visitor_code=game.visitor_code,
                )
    return dict(sorted(pages.items()))


def draft(snapshots: SnapshotCache, archive: HtmlCache, size: int) -> dict[str, Any]:
    if not 1 <= size <= MAX_BOX_SCORES_PER_RUN:
        raise ValueError("Batch size must be between 1 and 150")
    pending = [p for p in scored_pages(snapshots).values() if not archive.exists(p.url)]
    if not pending:
        raise ValueError("Every scored game has an archived box score")
    selected = pending[:size]
    return {
        "kind": KIND,
        "manifest_id": f"F8-046-{CURRENT_SEASON_END_YEAR}-{selected[0].game_id}-{len(selected)}-{datetime.now(UTC):%Y%m%d}",
        "status": "draft",
        "approved_by_owner": False,
        "approved_at": None,
        "approval_basis": None,
        "scope": {
            "season_end_year": CURRENT_SEASON_END_YEAR,
            "page_type": "box_score",
            "max_urls": size,
            "max_live_requests": size,
        },
        "backlog_at_draft": {
            "missing_box_scores": len(pending),
            "remaining_after_batch": len(pending) - len(selected),
        },
        "acquisition_policy": {
            "cache_first": True,
            "sequential": True,
            "stop_on_first_failure": True,
            "requests_per_minute": 10,
            "max_requests_per_minute": 20,
            "archive_write_target": ARCHIVE_WRITE_TARGET,
        },
        "entries": [
            {
                "game_id": p.game_id,
                "url": p.url,
                "reason": p.reason,
                "season_end_year": CURRENT_SEASON_END_YEAR,
                "page_type": "box_score",
            }
            for p in selected
        ],
    }


def _limit(value: Any, maximum: int) -> int:
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f"A batch limit must be an integer between 1 and {maximum}")
    return value


def read_batch(path: Path, require_approval: bool) -> dict[str, Any]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(raw, dict)
        or raw.get("kind") != KIND
        or not isinstance(raw.get("manifest_id"), str)
        or not raw["manifest_id"].strip()
    ):
        raise ValueError("Expected a named current-season catch-up manifest")
    _validate_approval(raw, require_approval=require_approval)
    scope, policy, entries = raw.get("scope"), raw.get("acquisition_policy"), raw.get("entries")
    if (
        not isinstance(scope, dict)
        or scope.get("season_end_year") != CURRENT_SEASON_END_YEAR
        or scope.get("page_type") != "box_score"
    ):
        raise ValueError("Batch must target current-season box scores")
    ceiling = _limit(scope.get("max_urls"), 150)
    budget = _limit(scope.get("max_live_requests"), 150)
    if not isinstance(entries, list) or not 1 <= len(entries) <= min(ceiling, budget):
        raise ValueError("Entry count is outside the approved bounds")
    if (
        not isinstance(policy, dict)
        or policy.get("archive_write_target") != ARCHIVE_WRITE_TARGET
        or any(
            policy.get(k) is not True
            for k in ("cache_first", "sequential", "stop_on_first_failure")
        )
    ):
        raise ValueError("Invalid acquisition policy")
    if _limit(policy.get("requests_per_minute"), 10) > _limit(
        policy.get("max_requests_per_minute"), 20
    ):
        raise ValueError("Requested pace exceeds the policy maximum")
    previous = ""
    for entry in entries:
        gid = entry.get("game_id") if isinstance(entry, dict) else None
        if (
            not isinstance(gid, str)
            or not re.fullmatch(r"\d{8}0[A-Z]{3}", gid)
            or is_synthetic_team_code(gid[-3:])
            or gid <= previous
            or entry.get("url") != box_score_url(gid)
            or entry.get("page_type") != "box_score"
            or entry.get("season_end_year") != CURRENT_SEASON_END_YEAR
        ):
            raise ValueError(f"Invalid, duplicate or out-of-order entry {gid!r}")
        previous = gid
    return raw


def coverage(pages: Mapping[str, PlannedPage], archive: HtmlCache) -> dict[str, Any]:
    missing = [gid for gid, page in pages.items() if not archive.exists(page.url)]
    return {
        "scored_games": len(pages),
        "archived": len(pages) - len(missing),
        "missing": len(missing),
        "next_game_id": missing[0] if missing else None,
    }


def run_batch(
    path: Path,
    settings: Settings,
    *,
    live: bool,
    max_fetches: int | None = None,
    before_requests: Callable[[], None] = lambda: None,
) -> dict[str, Any]:
    raw = read_batch(path, require_approval=live)
    archive = HtmlCache(settings.scraper_cache_dir)
    pages = scored_pages(SnapshotCache(settings.scraper_snapshot_dir))
    entries = raw["entries"]
    for entry in entries:
        if entry["game_id"] not in pages:
            raise ValueError(f"{entry['game_id']} is no longer scored on the latest schedule")
    before = coverage(pages, archive)
    budget = raw["scope"]["max_live_requests"]
    if max_fetches is not None:
        if max_fetches < 1:
            raise ValueError("Request budget must be positive")
        budget = min(budget, max_fetches)
    report: dict[str, Any] = {
        "manifest_id": raw["manifest_id"],
        "max_live_requests": budget,
        "coverage": before,
        "live_request_count": 0,
        "fetched": 0,
        "cache_hits": 0,
        "completed": False,
        "stopped_reason": None,
    }
    if not live:
        report["planned_fetches"] = sum(not archive.exists(e["url"]) for e in entries)
        return report
    validate_current_season_acquisition_settings(settings)
    if settings.scraper_max_requests_per_minute > raw["acquisition_policy"]["requests_per_minute"]:
        raise ValueError("Configured pace exceeds approved batch pace")
    before_requests()
    with BasketballReferenceClient(
        settings, max_429_retries=0, max_requests=budget, follow_redirects=False
    ) as client:
        for entry in entries:
            page = pages[entry["game_id"]]
            if archive.exists(page.url):
                report["cache_hits"] += 1
                continue
            try:
                fetched = client.fetch(page.url, force_refresh=False)
                validate_html_for_cache(fetched.html)
                validate_current_page(fetched.html, page)
                if fetched.metadata is None:
                    raise ValueError("Fetch metadata missing")
                write_html_to_cache_safely(
                    archive, page.url, fetched.html, metadata=fetched.metadata
                )
                report["fetched"] += 1
            except RequestBudgetExhaustedError:
                report.update(stopped_reason="max_fetches", stopped_at_url=page.url)
                break
            except RateLimitExceededError as exc:
                report.update(
                    stopped_reason="rate_limited",
                    stopped_at_url=page.url,
                    retry_after_seconds=exc.retry_after_seconds,
                )
                break
            except Exception as exc:
                report.update(
                    stopped_reason="failed", stopped_at_url=page.url, error_details=str(exc)
                )
                break
        else:
            report["completed"] = True
        report["live_request_count"] = client.request_count
    try:
        after = coverage(scored_pages(SnapshotCache(settings.scraper_snapshot_dir)), archive)
        report["coverage"] = {
            **after,
            "missing_before": before["missing"],
            "missing_after": after["missing"],
        }
    except (OSError, ValueError, SnapshotCacheError, CacheMetadataError) as exc:
        report.update(
            coverage=None, coverage_error=str(exc), completed=False, stopped_reason="failed"
        )
    return report
