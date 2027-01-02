import json
import os
import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path

import psycopg
import typer
from rich.console import Console
from sqlalchemy import Engine
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError

from nba_data import __version__
from nba_data.config.logging_config import configure_logging
from nba_data.config.settings import Settings, get_settings
from nba_data.db.load_guard import LoadTargetError, require_load_target
from nba_data.db.load_lock import LoadInProgressError, LoadLockLostError, exclusive_load
from nba_data.db.repositories.queries.game_identities import load_game_identity_keys
from nba_data.db.session import (
    LOADED_SCHEMAS,
    analyze_database,
    create_db_engine,
    create_session_factory,
)
from nba_data.domain.stat_dimensions import SeasonType
from nba_data.scraping import current_season_catch_up
from nba_data.scraping.backfill_manifest import (
    BackfillAcquisitionError,
    ManifestValidationError,
    dry_run_backfill_manifest,
    run_backfill_acquisition,
)
from nba_data.scraping.cache import CacheMetadataError, HtmlCache
from nba_data.scraping.client import BasketballReferenceClient
from nba_data.scraping.current_season_acquisition import (
    CurrentSeasonAcquisitionConfigurationError,
    CurrentSeasonAcquisitionStopped,
    build_current_season_dry_run_report,
    refresh_current_season,
    validate_current_season_acquisition_settings,
)
from nba_data.scraping.current_season_acquisition import (
    validate_settings_within_manifest_policy as validate_settings_within_current_season_policy,
)
from nba_data.scraping.current_season_manifest import (
    MAX_BOX_SCORES_PER_RUN,
    CurrentSeasonManifestError,
    load_current_season_manifest,
)
from nba_data.scraping.current_season_planning import CurrentSeasonPlanningError
from nba_data.scraping.game_pilot_acquisition import (
    GamePilotAcquisitionConfigurationError,
    GamePilotAcquisitionStopped,
    acquire_game_pilot_manifest,
    build_game_pilot_dry_run_report,
    validate_game_pilot_acquisition_settings,
    validate_settings_within_manifest_policy,
)
from nba_data.scraping.game_pilot_manifest import (
    PAGE_TYPE_PLAY_BY_PLAY,
    GamePilotManifestError,
    load_game_pilot_manifest,
)
from nba_data.scraping.game_season_acquisition import (
    GameSeasonAcquisitionConfigurationError,
    GameSeasonAcquisitionStopped,
    acquire_game_season_manifest,
    build_game_season_dry_run_report,
    validate_game_season_acquisition_settings,
)
from nba_data.scraping.game_season_acquisition import (
    validate_settings_within_manifest_policy as validate_settings_within_season_manifest_policy,
)
from nba_data.scraping.game_season_manifest import (
    GameSeasonManifestError,
    load_game_season_manifest,
)
from nba_data.scraping.game_season_planning import (
    GameSeasonPlan,
    GameSeasonPlanningError,
    default_draft_path,
    plan_game_box_scores,
    plan_game_play_by_play,
    plan_game_schedules,
    verify_play_by_play_manifest_scope,
    write_draft_manifest,
)
from nba_data.scraping.load_journal import LoadJournal, open_load_journal
from nba_data.scraping.loaders.current_season_games import run_current_season_games
from nba_data.scraping.loaders.current_season_identity import (
    CurrentSeasonLoadError,
    run_current_season_identity,
)
from nba_data.scraping.loaders.espn_play_by_play import FIRST_SEASON_END_YEAR, load_season
from nba_data.scraping.nba_team_season_acquisition import (
    NbaTeamSeasonAcquisitionConfigurationError,
    NbaTeamSeasonAcquisitionStopped,
    acquire_nba_team_season_manifest,
    build_verified_nba_team_season_acquisition_manifest,
    validate_phase_4d_acquisition_settings,
)
from nba_data.scraping.nba_team_season_manifest import (
    SEASON_END_YEAR,
    build_nba_team_season_dry_run_report,
    build_nba_team_season_manifest,
)
from nba_data.scraping.offline_backfill import run_full_offline_backfill
from nba_data.scraping.offline_games_backfill import run_offline_games_backfill
from nba_data.scraping.offline_player_postseason_stats_backfill import (
    DEFAULT_PLAYER_POSTSEASON_STATS_PARSER_VERSION,
    run_offline_player_postseason_stats_backfill,
)
from nba_data.scraping.offline_player_stats_backfill import (
    DEFAULT_PLAYER_STATS_PARSER_VERSION,
    run_offline_player_stats_backfill,
)
from nba_data.scraping.offline_stats_backfill import (
    DEFAULT_STATS_PARSER_VERSION,
    run_offline_stats_backfill,
)
from nba_data.scraping.player_page_acquisition import (
    PlayerPageAcquisitionConfigurationError,
    PlayerPageAcquisitionStopped,
    acquire_player_page_manifest,
    build_player_page_dry_run_report,
    build_player_page_manifest,
    validate_player_page_acquisition_settings,
)
from nba_data.scraping.player_page_cache import PlayerCacheRootNotFoundError
from nba_data.scraping.snapshot_cache import (
    CURRENT_SEASON_END_YEAR,
    SnapshotCache,
    SnapshotCacheError,
)
from nba_data.validation.game_pilot import (
    build_game_pilot_validation_report,
    known_player_ids_from_cache,
)
from nba_data.validation.official_stats import (
    validate_official_stats as run_official_stats_validation,
)
from nba_data.validation.offline_database import (
    validate_offline_database as run_offline_database_validation,
)
from nba_data.validation.play_by_play_cache import (
    PlayByPlayCacheCheckError,
    check_play_by_play_cache,
)
from nba_data.validation.play_by_play_store import audit_play_by_play
from nba_data.validation.stats_coverage import (
    build_stats_coverage_artifact,
    write_stats_coverage_artifact,
)

app = typer.Typer(help="Safe local utilities for the NBA data platform.")
cache_app = typer.Typer(help="HTML cache utilities.")
backfill_app = typer.Typer(help="Controlled raw HTML backfill utilities.")
acquisition_app = typer.Typer(help="Phase 4D-A acquisition planning utilities.")
validation_app = typer.Typer(help="Offline data quality validation utilities.")
ml_app = typer.Typer(help="Pre-game predictor evaluation.")
features_app = typer.Typer(help="Generated player metrics.")
app.add_typer(cache_app, name="cache")
app.add_typer(backfill_app, name="backfill")
app.add_typer(acquisition_app, name="acquisition")
app.add_typer(validation_app, name="validate")
app.add_typer(ml_app, name="ml")
app.add_typer(features_app, name="features")
console = Console()


@app.callback()
def _main() -> None:
    configure_logging(get_settings())


_ML_OUTPUT_OPTION = typer.Option(
    ...,
    "--output",
    help="Where to write the evaluation JSON report. Never replaces a different report.",
)
_ML_ARTIFACT_DIR_OPTION = typer.Option(
    ...,
    "--artifact-dir",
    help="Directory that receives the versioned model artifact.",
)
_ML_REGISTER_ARTIFACT_ARGUMENT = typer.Argument(..., help="The artifact directory to register.")
_ML_ACTIVATE_OPTION = typer.Option(False, "--activate", help="Make this the single active model.")
_ML_PREDICT_FROM_OPTION = typer.Option(
    ..., "--from", formats=["%Y-%m-%d"], help="First game date."
)
_ML_PREDICT_TO_OPTION = typer.Option(..., "--to", formats=["%Y-%m-%d"], help="Last game date.")
_ML_PREDICT_MODEL_OPTION = typer.Option(
    None, "--model", help="A registered model to prepare instead of the active one."
)
_ML_PREDICT_ARTIFACT_DIR_OPTION = typer.Option(
    Path("data/models"), "--artifact-dir", help="Directory holding the registered artifacts."
)
_FEATURES_SEASON_OPTION = typer.Option(
    ..., "--season", help="Season end year, e.g. 2026 for 2025-26."
)
_FEATURES_SEASON_TYPE_OPTION = typer.Option(
    SeasonType.REGULAR, "--season-type", help="Which official aggregate rows to read."
)
_FEATURES_OUTPUT_OPTION = typer.Option(
    ...,
    "--output",
    file_okay=False,
    help="Directory for the JSON report. Never replaces a different report.",
)
_ACQUISITION_OUTPUT_OPTION = typer.Option(
    None,
    "--output",
    help="Optional path to write the acquisition JSON report.",
)
_GAME_SEASON_OPTION = typer.Option(
    ...,
    "--season",
    help="Season end year, e.g. 2024 for 2023-24.",
)
_GAME_SEASON_DRAFT_OUTPUT_OPTION = typer.Option(
    None,
    "--output",
    help="Where to write the draft manifest; defaults under reports/game-season/. Never overwrites.",
)
_OFFLINE_BACKFILL_OUTPUT_OPTION = typer.Option(
    None,
    "--output",
    help="Optional path to write the offline backfill JSON report.",
)
_GAMES_BACKFILL_SEASON_OPTION = typer.Option(
    ...,
    "--season",
    help="Season end year to load, e.g. 2024 for 2023-24. Repeat for several seasons.",
)
_GAMES_BACKFILL_OUTPUT_OPTION = typer.Option(
    None,
    "--output",
    help="Directory to write one JSON report per season, NBA_<season>_games-backfill.json.",
)
_STATS_BACKFILL_OUTPUT_OPTION = typer.Option(
    None,
    "--output",
    help="Optional path to write the offline stats backfill JSON report.",
)
_OFFLINE_DATABASE_BACKFILL_REPORT_OPTION = typer.Option(
    ...,
    "--backfill-report",
    exists=True,
    dir_okay=False,
    readable=True,
    help="Path to the Phase 4D offline backfill JSON report.",
)
_TEAM_STATS_REPORT_OPTION = typer.Option(
    None,
    "--team-stats-report",
    exists=True,
    dir_okay=False,
    readable=True,
    help="Optional path to the Phase 4E team-season stats backfill JSON report.",
)
_PLAYER_STATS_REPORT_OPTION = typer.Option(
    None,
    "--player-stats-report",
    exists=True,
    dir_okay=False,
    readable=True,
    help="Optional path to the Phase 4E player regular-season stats backfill JSON report.",
)
_PLAYER_POSTSEASON_STATS_REPORT_OPTION = typer.Option(
    None,
    "--player-postseason-stats-report",
    exists=True,
    dir_okay=False,
    readable=True,
    help="Optional path to the Phase 4E player postseason stats backfill JSON report.",
)
_REMOVED_OFFICIAL_STATS_BACKFILL_REPORT_OPTION = typer.Option(
    None,
    "--stats-backfill-report",
    hidden=True,
    help="Removed compatibility trap; use --team-stats-report instead.",
)
_COVERAGE_ARTIFACT_OPTION = typer.Option(
    None,
    "--coverage-artifact",
    exists=True,
    dir_okay=False,
    readable=True,
    help="Optional path to the F4E-017 stats-coverage JSON artifact (F4E-018).",
)
_COVERAGE_CACHE_ROOT_OPTION = typer.Option(
    None,
    "--coverage-cache-root",
    help=(
        "Optional cache root to verify the coverage artifact's fingerprint against "
        "before comparing keys. Without it, comparison still runs and freshness is "
        "reported as unverified."
    ),
)
_STATS_COVERAGE_OUTPUT_OPTION = typer.Option(
    ...,
    "--output",
    help="Required path to write the cache-derived stats-coverage JSON artifact.",
)
_STATS_COVERAGE_CACHE_ROOT_OPTION = typer.Option(
    None,
    "--cache-root",
    help="Optional cache-root override for offline fixtures. Defaults to Settings.scraper_cache_dir.",
)
_GAME_PILOT_MANIFEST_OPTION = typer.Option(
    ...,
    "--manifest",
    exists=True,
    dir_okay=False,
    readable=True,
    help="An approved F8-001 pilot manifest; repeat for each manifest.",
)
_GAME_PILOT_ACQUISITION_REPORT_OPTION = typer.Option(
    None,
    "--acquisition-report",
    exists=True,
    dir_okay=False,
    readable=True,
    help="Optional acquire-game-pilot JSON report whose requests and wall time to join; repeatable.",
)
_GAME_PILOT_OUTPUT_OPTION = typer.Option(
    None,
    "--output",
    help="Optional path to write the full game-pilot validation JSON report.",
)
_SERVE_HOST_OPTION = typer.Option(
    "127.0.0.1",
    "--host",
    help="Bind address for the API server. Defaults to loopback only.",
)
_SERVE_PORT_OPTION = typer.Option(
    8000,
    "--port",
    help="Bind port for the API server.",
)
_SERVE_RELOAD_OPTION = typer.Option(
    False,
    "--reload",
    help="Enable uvicorn autoreload for local development.",
)


@app.command()
def info() -> None:
    """Show project information."""

    console.print(f"nba-data-platform {__version__}")
    console.print("Phase 1 foundation CLI. No live scraping commands are enabled.")


@app.command()
def serve(
    host: str = _SERVE_HOST_OPTION,
    port: int = _SERVE_PORT_OPTION,
    reload: bool = _SERVE_RELOAD_OPTION,
) -> None:
    """Serve the read-only API locally with uvicorn."""

    import uvicorn

    uvicorn.run(
        "nba_data.api:create_app",
        factory=True,
        host=host,
        port=port,
        reload=reload,
    )


@app.command("settings")
def show_settings() -> None:
    """Show non-secret runtime settings."""

    settings = get_settings()
    console.print(
        {
            "app_env": settings.app_env,
            "log_level": settings.log_level,
            "scraper_max_requests_per_minute": settings.scraper_max_requests_per_minute,
            "scraper_min_delay_seconds": settings.scraper_min_delay_seconds,
            "scraper_timeout_seconds": settings.scraper_timeout_seconds,
            "scraper_cache_dir": str(settings.scraper_cache_dir),
            "scraper_force_refresh": settings.scraper_force_refresh,
        }
    )


@cache_app.command("path")
def cache_path(url: str) -> None:
    """Show the local cache path for a URL without downloading it."""

    settings = get_settings()
    cache = HtmlCache(settings.scraper_cache_dir)
    path: Path = cache.path_for_url(url)
    console.print(str(path))


@backfill_app.command("dry-run")
def backfill_dry_run(manifest_path: Path) -> None:
    """Validate and plan an approved manifest without downloading anything."""

    settings = get_settings()
    cache = HtmlCache(settings.scraper_cache_dir)
    try:
        report = dry_run_backfill_manifest(manifest_path, cache=cache)
    except ManifestValidationError as exc:
        raise typer.BadParameter(str(exc)) from exc
    console.print_json(data=report.to_dict())


@backfill_app.command("acquire")
def backfill_acquire(
    manifest_path: Path,
    execute_approved_manifest: bool = typer.Option(
        False,
        "--execute-approved-manifest",
        help="Required explicit confirmation for an approved manifest acquisition.",
    ),
) -> None:
    """Run a controlled cache-first acquisition for an approved manifest."""

    if not execute_approved_manifest:
        msg = "Refusing acquisition without --execute-approved-manifest"
        console.print(msg)
        raise typer.Exit(code=1)

    settings = get_settings()
    cache = HtmlCache(settings.scraper_cache_dir)
    try:
        with BasketballReferenceClient(settings) as client:
            report = run_backfill_acquisition(manifest_path, cache=cache, client=client)
    except ManifestValidationError as exc:
        raise typer.BadParameter(str(exc)) from exc
    except BackfillAcquisitionError as exc:
        console.print_json(data=exc.report.to_dict())
        raise typer.Exit(code=1) from exc

    console.print_json(data=report.to_dict())


@backfill_app.command("offline")
def backfill_offline(
    execute_approved_backfill: bool = typer.Option(
        False,
        "--execute-approved-backfill",
        help="Required explicit confirmation to write PostgreSQL rows from cached HTML.",
    ),
    max_workers: int = typer.Option(
        1,
        "--max-workers",
        help="Local worker count for processing already-cached HTML files.",
    ),
    output: Path | None = _OFFLINE_BACKFILL_OUTPUT_OPTION,
) -> None:
    """Run Phase 4D full offline backfill from cached inventory entries."""

    if not execute_approved_backfill:
        msg = "Refusing offline backfill without --execute-approved-backfill"
        console.print(msg)
        raise typer.Exit(code=1)
    if max_workers < 1:
        raise typer.BadParameter("max_workers must be at least 1")

    settings = get_settings()
    _require_write_target(settings.database_url)
    cache = HtmlCache(settings.scraper_cache_dir)
    with _locked_load(settings) as bind:
        session_factory = create_session_factory(bind)
        with session_factory() as session, session.begin():
            report = run_full_offline_backfill(
                cache=cache,
                session=session,
                max_workers=max_workers,
            )
        _refresh_planner_statistics(bind)

    _print_and_optionally_write_json(report.to_dict(), output)


@backfill_app.command("stats")
def backfill_stats(
    execute_approved_stats_backfill: bool = typer.Option(
        False,
        "--execute-approved-stats-backfill",
        help="Required explicit confirmation to write stats rows from cached HTML.",
    ),
    max_workers: int = typer.Option(
        1,
        "--max-workers",
        help="Local worker count for processing already-cached HTML files.",
    ),
    limit: int | None = typer.Option(
        None,
        "--limit",
        help="Optional positive limit for smoke-test sized offline stats backfills.",
    ),
    team: str | None = typer.Option(
        None,
        "--team",
        help="Optional real team abbreviation filter.",
    ),
    start_year: int | None = typer.Option(
        None,
        "--start-year",
        help="Optional first season end year to include.",
    ),
    end_year: int | None = typer.Option(
        None,
        "--end-year",
        help="Optional last season end year to include.",
    ),
    parser_version: str = typer.Option(
        DEFAULT_STATS_PARSER_VERSION,
        "--parser-version",
        help="Parser/normalizer contract label to store in stats lineage.",
    ),
    output: Path | None = _STATS_BACKFILL_OUTPUT_OPTION,
) -> None:
    """Run Phase 4E offline stats backfill from cached inventory entries."""

    if not execute_approved_stats_backfill:
        msg = "Refusing stats backfill without --execute-approved-stats-backfill"
        console.print(msg)
        raise typer.Exit(code=1)

    settings = get_settings()
    _require_write_target(settings.database_url)
    cache = HtmlCache(settings.scraper_cache_dir)
    with (
        _locked_load(settings) as bind,
        _progress_journal(
            "backfill-stats",
            {
                "max_workers": max_workers,
                "limit": limit,
                "team": team,
                "start_year": start_year,
                "end_year": end_year,
                "parser_version": parser_version,
            },
            output,
        ) as journal,
    ):
        session_factory = create_session_factory(bind)
        with session_factory() as session:
            try:
                report = run_offline_stats_backfill(
                    session,
                    cache=cache,
                    max_workers=max_workers,
                    limit=limit,
                    team=team,
                    start_year=start_year,
                    end_year=end_year,
                    parser_version=parser_version,
                    commit_each_page=True,
                    on_page_committed=journal.page_committed,
                )
            except ValueError as exc:
                raise typer.BadParameter(str(exc)) from exc
        _refresh_planner_statistics(bind)

    _print_backfill_report_and_exit_if_failed(
        report.to_dict(),
        output,
        failure_fields=(
            "entries_failed",
            "rows_failed",
            "processing_failed_sources",
            "stats_failed_rows",
            "stats_quarantined_rows",
        ),
    )


@backfill_app.command("player-stats")
def backfill_player_stats(
    execute_approved_player_stats_backfill: bool = typer.Option(
        False,
        "--execute-approved-player-stats-backfill",
        help="Required explicit confirmation to write player-page stats rows from cached HTML.",
    ),
    limit: int | None = typer.Option(
        None,
        "--limit",
        help="Optional positive limit for smoke-test sized player-page stats backfills.",
    ),
    player: str | None = typer.Option(
        None,
        "--player",
        help="Optional basketball_reference_player_id filter.",
    ),
    start_year: int | None = typer.Option(
        None,
        "--start-year",
        help="Optional first season end year to include.",
    ),
    end_year: int | None = typer.Option(
        None,
        "--end-year",
        help="Optional last season end year to include.",
    ),
    parser_version: str = typer.Option(
        DEFAULT_PLAYER_STATS_PARSER_VERSION,
        "--parser-version",
        help="Parser/normalizer contract label to store in stats lineage.",
    ),
    output: Path | None = _STATS_BACKFILL_OUTPUT_OPTION,
) -> None:
    """Run cache-only player-page regular-season aggregate stats backfill."""

    if not execute_approved_player_stats_backfill:
        msg = (
            "Refusing player-page stats backfill without "
            "--execute-approved-player-stats-backfill"
        )
        console.print(msg)
        raise typer.Exit(code=1)

    settings = get_settings()
    _require_write_target(settings.database_url)
    cache = HtmlCache(settings.scraper_cache_dir)
    with (
        _locked_load(settings) as bind,
        _progress_journal(
            "backfill-player-stats",
            {
                "limit": limit,
                "player": player,
                "start_year": start_year,
                "end_year": end_year,
                "parser_version": parser_version,
            },
            output,
        ) as journal,
    ):
        session_factory = create_session_factory(bind)
        with session_factory() as session:
            try:
                report = run_offline_player_stats_backfill(
                    session,
                    cache=cache,
                    limit=limit,
                    player=player,
                    start_year=start_year,
                    end_year=end_year,
                    parser_version=parser_version,
                    commit_each_page=True,
                    on_page_committed=journal.page_committed,
                )
            except ValueError as exc:
                raise typer.BadParameter(str(exc)) from exc
        _refresh_planner_statistics(bind)

    _print_backfill_report_and_exit_if_failed(
        report.to_dict(),
        output,
        failure_fields=(
            "entries_failed",
            "rows_failed",
            "unresolved_players_or_seasons",
        ),
    )


@backfill_app.command("player-postseason-stats")
def backfill_player_postseason_stats(
    execute_approved_player_postseason_stats_backfill: bool = typer.Option(
        False,
        "--execute-approved-player-postseason-stats-backfill",
        help="Required explicit confirmation to write player-page postseason stats rows from cached HTML.",
    ),
    limit: int | None = typer.Option(
        None,
        "--limit",
        help="Optional positive limit for smoke-test sized player-page postseason backfills.",
    ),
    player: str | None = typer.Option(
        None,
        "--player",
        help="Optional basketball_reference_player_id filter.",
    ),
    start_year: int | None = typer.Option(
        None,
        "--start-year",
        help="Optional first season end year to include.",
    ),
    end_year: int | None = typer.Option(
        None,
        "--end-year",
        help="Optional last season end year to include.",
    ),
    parser_version: str = typer.Option(
        DEFAULT_PLAYER_POSTSEASON_STATS_PARSER_VERSION,
        "--parser-version",
        help="Parser/normalizer contract label to store in postseason stats lineage.",
    ),
    output: Path | None = _STATS_BACKFILL_OUTPUT_OPTION,
) -> None:
    """Run cache-only player-page postseason stats backfill."""

    if not execute_approved_player_postseason_stats_backfill:
        msg = (
            "Refusing player-page postseason stats backfill without "
            "--execute-approved-player-postseason-stats-backfill"
        )
        console.print(msg)
        raise typer.Exit(code=1)

    settings = get_settings()
    _require_write_target(settings.database_url)
    cache = HtmlCache(settings.scraper_cache_dir)
    with (
        _locked_load(settings) as bind,
        _progress_journal(
            "backfill-player-postseason-stats",
            {
                "limit": limit,
                "player": player,
                "start_year": start_year,
                "end_year": end_year,
                "parser_version": parser_version,
            },
            output,
        ) as journal,
    ):
        session_factory = create_session_factory(bind)
        with session_factory() as session:
            try:
                report = run_offline_player_postseason_stats_backfill(
                    session,
                    cache=cache,
                    limit=limit,
                    player=player,
                    start_year=start_year,
                    end_year=end_year,
                    parser_version=parser_version,
                    commit_each_page=True,
                    on_page_committed=journal.page_committed,
                )
            except ValueError as exc:
                raise typer.BadParameter(str(exc)) from exc
        _refresh_planner_statistics(bind)

    _print_backfill_report_and_exit_if_failed(
        report.to_dict(),
        output,
        failure_fields=(
            "entries_failed",
            "rows_failed",
            "unresolved_players_or_seasons_or_team_stints",
        ),
    )


@backfill_app.command("games")
def backfill_games(
    seasons: list[int] = _GAMES_BACKFILL_SEASON_OPTION,
    output: Path | None = _GAMES_BACKFILL_OUTPUT_OPTION,
    execute_approved_games_backfill: bool = typer.Option(
        False,
        "--execute-approved-games-backfill",
        help="Required explicit approval to write cached games to DATABASE_URL.",
    ),
    require_complete: bool = typer.Option(
        False,
        "--require-complete",
        help="Also fail when any selected game's box score is not cached.",
    ),
) -> None:
    """Load cached schedules and box scores into the game tables (cache only, no network)."""

    if not execute_approved_games_backfill:
        raise typer.BadParameter(
            "Refusing games backfill without --execute-approved-games-backfill"
        )
    if output is not None:
        if output.exists() and not output.is_dir():
            raise typer.BadParameter("--output must be a directory")
        output.mkdir(parents=True, exist_ok=True)
    settings = get_settings()
    _require_write_target(settings.database_url)
    cache = HtmlCache(settings.scraper_cache_dir)
    with _locked_load(settings) as bind:
        session_factory = create_session_factory(bind)
        with session_factory() as session:
            report = run_offline_games_backfill(session, cache=cache, season_end_years=seasons)
        _refresh_planner_statistics(bind)

    data = report.to_dict()
    if output is None:
        console.print_json(data=data)
    else:
        paths = []
        for season in report.seasons:
            path = output / f"NBA_{season.season_end_year}_games-backfill.json"
            with path.open("w", encoding="utf-8") as handle:
                json.dump(season.to_dict(), handle, indent=2)
                handle.write("\n")
            paths.append(str(path.resolve()))
        summary = {key: value for key, value in data.items() if key != "seasons"}
        console.print_json(data={**summary, "report_paths": paths})
    if report.failed(require_complete=require_complete):
        raise typer.Exit(code=1)


@validation_app.command("offline-database")
def validate_offline_database(
    backfill_report: Path = _OFFLINE_DATABASE_BACKFILL_REPORT_OPTION,
) -> None:
    """Validate the local Phase 4D PostgreSQL core database state."""

    try:
        backfill_data = json.loads(backfill_report.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise typer.BadParameter(f"Invalid backfill report JSON: {exc}") from exc

    settings = get_settings()
    engine = create_db_engine(settings)
    try:
        session_factory = create_session_factory(engine)
        with session_factory() as session:
            report = run_offline_database_validation(session, backfill_data)
    finally:
        engine.dispose()

    console.print_json(data=report.to_dict())
    if not report.passed:
        raise typer.Exit(code=1)


@validation_app.command("official-stats")
def validate_official_stats(
    team_stats_reports: list[Path] | None = _TEAM_STATS_REPORT_OPTION,
    player_stats_reports: list[Path] | None = _PLAYER_STATS_REPORT_OPTION,
    player_postseason_stats_reports: list[Path] | None = _PLAYER_POSTSEASON_STATS_REPORT_OPTION,
    coverage_artifact_paths: list[Path] | None = _COVERAGE_ARTIFACT_OPTION,
    coverage_cache_root: Path | None = _COVERAGE_CACHE_ROOT_OPTION,
    removed_stats_backfill_report: Path | None = _REMOVED_OFFICIAL_STATS_BACKFILL_REPORT_OPTION,
) -> None:
    """Validate the local Phase 4E official stats state."""

    if removed_stats_backfill_report is not None:
        raise typer.BadParameter(
            "--stats-backfill-report was removed; use --team-stats-report instead."
        )

    report_paths = (
        (
            "team_stats",
            "team stats",
            _single_report_path(team_stats_reports, "--team-stats-report"),
        ),
        (
            "player_stats",
            "player stats",
            _single_report_path(player_stats_reports, "--player-stats-report"),
        ),
        (
            "player_postseason_stats",
            "player postseason stats",
            _single_report_path(
                player_postseason_stats_reports,
                "--player-postseason-stats-report",
            ),
        ),
    )
    backfill_data: dict[str, object] = {}
    for report_kind, label, report_path in report_paths:
        if report_path is not None:
            backfill_data[report_kind] = _read_json_object(report_path, label)

    coverage_artifact_path = _single_report_path(coverage_artifact_paths, "--coverage-artifact")
    coverage_artifact = (
        _read_json_object(coverage_artifact_path, "stats-coverage artifact")
        if coverage_artifact_path is not None
        else None
    )

    settings = get_settings()
    engine = create_db_engine(settings)
    try:
        session_factory = create_session_factory(engine)
        with session_factory() as session:
            report = run_official_stats_validation(
                session,
                backfill_data or None,
                coverage_artifact=coverage_artifact,
                coverage_cache_root=coverage_cache_root,
            )
    finally:
        engine.dispose()

    console.print_json(data=report.to_dict())
    if not report.passed:
        raise typer.Exit(code=1)


@validation_app.command("build-stats-coverage")
def validate_build_stats_coverage(
    output: Path = _STATS_COVERAGE_OUTPUT_OPTION,
    cache_root: Path | None = _STATS_COVERAGE_CACHE_ROOT_OPTION,
) -> None:
    """Build the cache-derived official-stats coverage artifact (F4E-017).

    Database-free: traverses cached team-season and player pages only. Always
    writes the artifact, then exits non-zero if any season could not be
    classified or any cached candidate was unreadable.
    """

    settings = get_settings()
    root = cache_root if cache_root is not None else settings.scraper_cache_dir
    try:
        artifact = build_stats_coverage_artifact(cache_root=root)
    except PlayerCacheRootNotFoundError as exc:
        raise typer.BadParameter(str(exc)) from exc

    write_stats_coverage_artifact(artifact, output)
    console.print_json(data=_summarize_report(artifact.to_dict(), output))
    if not artifact.is_complete:
        raise typer.Exit(code=1)


@validation_app.command("game-pilot")
def validate_game_pilot(
    manifest_paths: list[Path] = _GAME_PILOT_MANIFEST_OPTION,
    acquisition_report_paths: list[Path] | None = _GAME_PILOT_ACQUISITION_REPORT_OPTION,
    cache_root: Path | None = _STATS_COVERAGE_CACHE_ROOT_OPTION,
    output: Path | None = _GAME_PILOT_OUTPUT_OPTION,
    database_identities: bool = typer.Option(
        False, "--database-identities",
        help="Read identity keys from DATABASE_URL instead of the cache and archive catalog.",
    ),
) -> None:
    """Reconcile cached pilot pages; optionally resolve identities against the database."""

    try:
        manifests = [load_game_pilot_manifest(path) for path in manifest_paths]
    except GamePilotManifestError as exc:
        raise typer.BadParameter(str(exc)) from exc
    acquisition_reports = [
        _read_json_object(path, "acquisition report") for path in acquisition_report_paths or []
    ]

    settings = get_settings()
    root = cache_root if cache_root is not None else settings.scraper_cache_dir
    known_team_seasons = frozenset(
        (entry.team, entry.season_end_year) for entry in build_nba_team_season_manifest().entries
    )
    known_player_ids = known_player_ids_from_cache(root)
    if database_identities:
        engine = create_db_engine(settings)
        try:
            with create_session_factory(engine)() as session:
                known_player_ids, known_team_seasons = load_game_identity_keys(session)
        finally:
            engine.dispose()
    report = build_game_pilot_validation_report(
        manifests,
        cache=HtmlCache(root),
        known_player_ids=known_player_ids,
        known_team_seasons=known_team_seasons,
        archive_last_season=SEASON_END_YEAR,
        acquisition_reports=acquisition_reports,
    )
    data = report.to_dict()
    data["identity_source"] = "database" if database_identities else "cache_and_catalog"
    _print_and_optionally_write_json(data, output)
    if not report.passed:
        raise typer.Exit(code=1)


_PLAY_BY_PLAY_CACHE_OUTPUT_OPTION = typer.Option(
    None, "--output", help="File for the JSON report."
)


@validation_app.command("play-by-play-cache")
def validate_play_by_play_cache(
    manifest_path: Path,
    output: Path | None = _PLAY_BY_PLAY_CACHE_OUTPUT_OPTION,
) -> None:
    """Parse every cached page of a play-by-play season manifest; offline, never fetches."""

    try:
        manifest = load_game_season_manifest(manifest_path, require_approval=False)
        report = check_play_by_play_cache(
            manifest, cache=HtmlCache(get_settings().scraper_cache_dir)
        )
    except (GameSeasonManifestError, PlayByPlayCacheCheckError) as exc:
        raise typer.BadParameter(str(exc)) from exc

    _print_and_optionally_write_json(report.to_dict(), output)
    if not report.passed:
        raise typer.Exit(code=1)


@ml_app.command("evaluate")
def ml_evaluate(
    output: Path = _ML_OUTPUT_OPTION,
    artifact_dir: Path = _ML_ARTIFACT_DIR_OPTION,
) -> None:
    """Run the Stage 3 protocol over the loaded games; reads the database, never writes it."""

    # The numerical stack loads only for this command, not for every CLI start.
    from nba_data.ml.artifact import ArtifactConflictError
    from nba_data.ml.evaluation import run_and_publish
    from nba_data.ml.team_games import load_team_game_history

    settings = get_settings()
    engine = create_db_engine(settings)
    try:
        with create_session_factory(engine)() as session:
            # One snapshot for both reads, and the database refuses any write.
            session.connection(
                execution_options={
                    "isolation_level": "REPEATABLE READ",
                    "postgresql_readonly": True,
                }
            )
            summary = run_and_publish(
                lambda season: load_team_game_history(session, through_season=season),
                output=output,
                artifact_dir=artifact_dir,
            )
    except (ArtifactConflictError, ValueError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    finally:
        engine.dispose()

    console.print_json(data=summary)


@ml_app.command("register-model")
def ml_register_model(
    artifact: Path = _ML_REGISTER_ARTIFACT_ARGUMENT,
    activate: bool = _ML_ACTIVATE_OPTION,
) -> None:
    """Verify a saved model and record it in ml.model_versions."""

    from nba_data.ml.artifact import ArtifactIntegrityError
    from nba_data.ml.register import register_model

    settings = get_settings()
    _require_write_target(settings.database_url)
    engine = create_db_engine(settings)
    try:
        with create_session_factory(engine)() as session:
            registered = register_model(session, artifact, activate=activate)
            session.commit()
    except (ArtifactIntegrityError, OSError, ValueError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    finally:
        engine.dispose()

    console.print_json(data=registered.to_dict())


@ml_app.command("activate")
def ml_activate(name: str) -> None:
    """Make a registered model active, once it covers every forecast being served."""

    from nba_data.ml.register import activate_model

    settings = get_settings()
    _require_write_target(settings.database_url)
    engine = create_db_engine(settings)
    try:
        with create_session_factory(engine)() as session:
            activated = activate_model(session, name)
            session.commit()
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    finally:
        engine.dispose()

    console.print_json(data=activated.to_dict())


@ml_app.command("predict")
def ml_predict(
    start: datetime = _ML_PREDICT_FROM_OPTION,
    end: datetime = _ML_PREDICT_TO_OPTION,
    artifact_dir: Path = _ML_PREDICT_ARTIFACT_DIR_OPTION,
    model: str | None = _ML_PREDICT_MODEL_OPTION,
) -> None:
    """Write the active or the named model's forecasts for the games in a window."""

    from nba_data.ml.artifact import ArtifactIntegrityError
    from nba_data.ml.predict import publish_predictions

    settings = get_settings()
    _require_write_target(settings.database_url)
    engine = create_db_engine(settings)
    try:
        with create_session_factory(engine)() as session:
            # One snapshot, so the cutoff and the history it bounds agree.
            session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
            report = publish_predictions(
                session,
                start=start.date(),
                end=end.date(),
                artifact_dir=artifact_dir,
                model_name=model,
            )
            session.commit()
    except (ArtifactIntegrityError, OSError, ValueError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    finally:
        engine.dispose()

    console.print_json(data=report.to_dict())


@features_app.command("report-player-metrics")
def features_report_player_metrics(
    season: int = _FEATURES_SEASON_OPTION,
    output: Path = _FEATURES_OUTPUT_OPTION,
    season_type: SeasonType = _FEATURES_SEASON_TYPE_OPTION,
) -> None:
    """Compute one season's player metrics and report them; never writes the database."""

    from nba_data.features.player_season_inputs import load_player_season_inputs
    from nba_data.features.report import build_player_metrics_report
    from nba_data.ml.artifact import ArtifactConflictError, publish_text

    report_path = output / f"player-metrics-{season}-{season_type.value}.json"
    engine = create_db_engine(get_settings())
    try:
        with create_session_factory(engine)() as session:
            # The database itself refuses any write.
            session.connection(execution_options={"postgresql_readonly": True})
            rows = load_player_season_inputs(session, season_year=season, season_type=season_type)
        report = build_player_metrics_report(rows, season_year=season, season_type=season_type)
        publish_text(report_path, json.dumps(report, indent=2) + "\n")
    except (ArtifactConflictError, OSError, ValueError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    finally:
        engine.dispose()

    summary = _summarize_report(report, report_path)
    # These maps already contain counts. Their lengths only count the keys.
    for key in ("missing_family_rows", "cohort_sizes", "position_sources", "roles"):
        summary[key] = report[key]
    console.print_json(data=summary)


@features_app.command("evaluate-shrinkage")
def features_evaluate_shrinkage(output: Path = _FEATURES_OUTPUT_OPTION) -> None:
    """Measure which shrinkage priors best predict the next season; never writes the database."""

    from nba_data.features.player_season_inputs import load_player_season_inputs
    from nba_data.features.shrinkage_evaluation import SEASONS, evaluate_shrinkage
    from nba_data.ml.artifact import ArtifactConflictError, publish_text

    report_path = output / "shrinkage-evaluation.json"
    engine = create_db_engine(get_settings())
    try:
        with create_session_factory(engine)() as session:
            # One snapshot for every season, and the database refuses any write.
            session.connection(
                execution_options={
                    "isolation_level": "REPEATABLE READ",
                    "postgresql_readonly": True,
                }
            )
            seasons = {
                season: load_player_season_inputs(
                    session, season_year=season, season_type=SeasonType.REGULAR
                )
                for season in SEASONS
            }
        report = evaluate_shrinkage(seasons)
        publish_text(report_path, json.dumps(report, indent=2) + "\n")
    except (ArtifactConflictError, OSError, ValueError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    finally:
        engine.dispose()

    shown = ("pairs", "rows_skipped", "site_prior", "best_fit_prior", "outcome", "prior")
    console.print_json(
        data={
            **{rate: {key: entry[key] for key in shown} for rate, entry in report["rates"].items()},
            "output_path": str(report_path.resolve()),
        }
    )


def _refresh_planner_statistics(
    bind: Engine | Connection, schemas: tuple[str, ...] = LOADED_SCHEMAS
) -> None:
    """ANALYZE the schemas a load wrote. The rows are already committed, so a failure
    here warns on stderr, keeping stdout's JSON report intact, instead of failing the load."""

    try:
        analyze_database(bind, schemas)
    except SQLAlchemyError as exc:
        typer.echo(
            f"Warning: the load committed, but ANALYZE failed ({exc}). "
            "Run ANALYZE before relying on query plans.",
            err=True,
        )


@contextmanager
def _progress_journal(
    command: str, parameters: dict[str, object], output: Path | None
) -> Iterator[LoadJournal]:
    """The durable record of a page-committing load's committed pages (R-03).

    The report is written only when the run ends; if it never ends cleanly, the
    journal still says which pages are in the database and how the run stopped.
    """

    with open_load_journal(command=command, parameters=parameters, output=output) as journal:
        typer.echo(f"Progress journal: {journal.path}", err=True)
        yield journal


@contextmanager
def _locked_load(settings: Settings) -> Iterator[Engine | Connection]:
    """What a load writes through, holding the database's load lock.

    On PostgreSQL that is the very connection holding the lock, so the lock and
    the writes cannot part ways. A second load started while this one runs exits
    1 at once instead of colliding with it halfway, and a load whose locked
    connection is lost stops instead of writing unlocked (R-02). The ANALYZE
    that follows a load runs inside the lock too.
    """

    engine = create_db_engine(settings)
    try:
        with exclusive_load(engine) as bind:
            yield bind
    except (LoadInProgressError, LoadLockLostError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    finally:
        engine.dispose()


def _require_write_target(database_url: str) -> None:
    """Refuse, before any connection, a write to a persistent database from unmerged code."""

    try:
        require_load_target(database_url)
    except LoadTargetError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc


@acquisition_app.command("dry-run-nba-team-seasons")
def acquisition_dry_run_nba_team_seasons() -> None:
    """Plan the Phase 4D-A NBA team-season manifest without downloading anything."""

    settings = get_settings()
    cache = HtmlCache(settings.scraper_cache_dir)
    report = build_nba_team_season_dry_run_report(cache=cache)
    console.print_json(data=report.to_dict())


@acquisition_app.command("acquire-nba-team-seasons")
def acquisition_acquire_nba_team_seasons(
    start_year: int,
    end_year: int,
    owner_approved: bool = typer.Option(
        False,
        "--owner-approved",
        help="Required explicit owner approval for the deterministic NBA team-season manifest.",
    ),
    execute_approved_manifest: bool = typer.Option(
        False,
        "--execute-approved-manifest",
        help="Required explicit confirmation to execute the approved acquisition.",
    ),
    output: Path | None = _ACQUISITION_OUTPUT_OPTION,
) -> None:
    """Run controlled Phase 4D-A NBA team-season cache acquisition."""

    if not owner_approved or not execute_approved_manifest:
        msg = "Refusing acquisition without --owner-approved and --execute-approved-manifest"
        console.print(msg)
        raise typer.Exit(code=1)

    settings = get_settings()
    try:
        validate_phase_4d_acquisition_settings(settings)
        manifest = build_verified_nba_team_season_acquisition_manifest(
            start_year=start_year,
            end_year=end_year,
        )
    except NbaTeamSeasonAcquisitionConfigurationError as exc:
        raise typer.BadParameter(str(exc)) from exc

    cache = HtmlCache(settings.scraper_cache_dir)
    try:
        with BasketballReferenceClient(settings, max_429_retries=0) as client:
            report = acquire_nba_team_season_manifest(manifest, cache=cache, client=client)
    except NbaTeamSeasonAcquisitionStopped as exc:
        _print_and_optionally_write_json(exc.report.to_dict(), output)
        raise typer.Exit(code=1) from exc

    _print_and_optionally_write_json(report.to_dict(), output)


@acquisition_app.command("dry-run-player-pages")
def acquisition_dry_run_player_pages(
    limit: int | None = typer.Option(
        None,
        "--limit",
        help="Optional positive limit for deterministic player-page manifest entries.",
    ),
    player: str | None = typer.Option(
        None,
        "--player",
        help="Optional basketball_reference_player_id filter.",
    ),
    start_year: int | None = typer.Option(
        None,
        "--start-year",
        help="Optional first season year to include via core.player_seasons.",
    ),
    end_year: int | None = typer.Option(
        None,
        "--end-year",
        help="Optional last season year to include via core.player_seasons.",
    ),
    output: Path | None = _ACQUISITION_OUTPUT_OPTION,
) -> None:
    """Plan the deterministic Phase 4E player-page manifest without downloading anything."""

    settings = get_settings()
    cache = HtmlCache(settings.scraper_cache_dir)
    engine = create_db_engine(settings)
    try:
        session_factory = create_session_factory(engine)
        with session_factory() as session:
            try:
                report = build_player_page_dry_run_report(
                    session,
                    cache=cache,
                    limit=limit,
                    player=player,
                    start_year=start_year,
                    end_year=end_year,
                )
            except PlayerPageAcquisitionConfigurationError as exc:
                raise typer.BadParameter(str(exc)) from exc
    finally:
        engine.dispose()

    _print_and_optionally_write_json(report.to_dict(), output)


@acquisition_app.command("acquire-player-pages")
def acquisition_acquire_player_pages(
    owner_approved: bool = typer.Option(
        False,
        "--owner-approved",
        help="Required explicit owner approval for deterministic player-page acquisition.",
    ),
    execute_approved_manifest: bool = typer.Option(
        False,
        "--execute-approved-manifest",
        help="Required explicit confirmation to execute the approved acquisition.",
    ),
    limit: int | None = typer.Option(
        None,
        "--limit",
        help="Optional positive limit for deterministic player-page manifest entries.",
    ),
    player: str | None = typer.Option(
        None,
        "--player",
        help="Optional basketball_reference_player_id filter.",
    ),
    start_year: int | None = typer.Option(
        None,
        "--start-year",
        help="Optional first season year to include via core.player_seasons.",
    ),
    end_year: int | None = typer.Option(
        None,
        "--end-year",
        help="Optional last season year to include via core.player_seasons.",
    ),
    output: Path | None = _ACQUISITION_OUTPUT_OPTION,
) -> None:
    """Run controlled Phase 4E player-page cache acquisition."""

    if not owner_approved or not execute_approved_manifest:
        msg = "Refusing acquisition without --owner-approved and --execute-approved-manifest"
        console.print(msg)
        raise typer.Exit(code=1)

    settings = get_settings()
    try:
        validate_player_page_acquisition_settings(settings)
    except PlayerPageAcquisitionConfigurationError as exc:
        raise typer.BadParameter(str(exc)) from exc

    engine = create_db_engine(settings)
    try:
        session_factory = create_session_factory(engine)
        with session_factory() as session:
            try:
                manifest = build_player_page_manifest(
                    session,
                    limit=limit,
                    player=player,
                    start_year=start_year,
                    end_year=end_year,
                )
            except PlayerPageAcquisitionConfigurationError as exc:
                raise typer.BadParameter(str(exc)) from exc
    finally:
        engine.dispose()

    cache = HtmlCache(settings.scraper_cache_dir)
    try:
        with BasketballReferenceClient(settings, max_429_retries=0) as client:
            report = acquire_player_page_manifest(manifest, cache=cache, client=client)
    except PlayerPageAcquisitionStopped as exc:
        _print_and_optionally_write_json(exc.report.to_dict(), output)
        raise typer.Exit(code=1) from exc

    _print_and_optionally_write_json(report.to_dict(), output)


@acquisition_app.command("dry-run-game-pilot")
def acquisition_dry_run_game_pilot(
    manifest_path: Path,
    output: Path | None = _ACQUISITION_OUTPUT_OPTION,
) -> None:
    """Plan an approved F8-001 per-game pilot manifest without downloading anything."""

    settings = get_settings()
    try:
        manifest = load_game_pilot_manifest(manifest_path)
    except GamePilotManifestError as exc:
        raise typer.BadParameter(str(exc)) from exc

    cache = HtmlCache(settings.scraper_cache_dir)
    report = build_game_pilot_dry_run_report(manifest, cache=cache, settings=settings)
    _print_and_optionally_write_json(report.to_dict(), output)


@acquisition_app.command("acquire-game-pilot")
def acquisition_acquire_game_pilot(
    manifest_path: Path,
    owner_approved: bool = typer.Option(
        False,
        "--owner-approved",
        help="Required explicit owner approval for the F8-001 per-game pilot manifest.",
    ),
    execute_approved_manifest: bool = typer.Option(
        False,
        "--execute-approved-manifest",
        help="Required explicit confirmation to execute the approved acquisition.",
    ),
    output: Path | None = _ACQUISITION_OUTPUT_OPTION,
) -> None:
    """Run controlled F8-001 per-game pilot cache acquisition."""

    if not owner_approved or not execute_approved_manifest:
        msg = "Refusing acquisition without --owner-approved and --execute-approved-manifest"
        console.print(msg)
        raise typer.Exit(code=1)

    settings = get_settings()
    try:
        validate_game_pilot_acquisition_settings(settings)
        manifest = load_game_pilot_manifest(manifest_path)
        validate_settings_within_manifest_policy(settings, manifest)
    except (GamePilotAcquisitionConfigurationError, GamePilotManifestError) as exc:
        raise typer.BadParameter(str(exc)) from exc

    cache = HtmlCache(settings.scraper_cache_dir)
    try:
        with BasketballReferenceClient(settings, max_429_retries=0) as client:
            report = acquire_game_pilot_manifest(manifest, cache=cache, client=client)
    except GamePilotAcquisitionStopped as exc:
        _print_and_optionally_write_json(exc.report.to_dict(), output)
        raise typer.Exit(code=1) from exc

    _print_and_optionally_write_json(report.to_dict(), output)


@acquisition_app.command("plan-game-schedules")
def acquisition_plan_game_schedules(
    season: int = _GAME_SEASON_OPTION,
    output: Path | None = _GAME_SEASON_DRAFT_OUTPUT_OPTION,
) -> None:
    """Write a draft manifest of one season's schedule pages, from the cache only."""

    settings = get_settings()
    try:
        plan = plan_game_schedules(
            season,
            cache=HtmlCache(settings.scraper_cache_dir),
            planned_at=datetime.now(UTC),
        )
    except (GameSeasonPlanningError, GameSeasonManifestError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    _write_game_season_draft(plan, season, output)


@acquisition_app.command("plan-game-box-scores")
def acquisition_plan_game_box_scores(
    season: int = _GAME_SEASON_OPTION,
    output: Path | None = _GAME_SEASON_DRAFT_OUTPUT_OPTION,
) -> None:
    """Write a draft manifest of one season's box scores, selected from cached schedule pages."""

    settings = get_settings()
    try:
        plan = plan_game_box_scores(
            season,
            cache=HtmlCache(settings.scraper_cache_dir),
            planned_at=datetime.now(UTC),
        )
    except (GameSeasonPlanningError, GameSeasonManifestError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    _write_game_season_draft(plan, season, output)


@acquisition_app.command("plan-game-play-by-play")
def acquisition_plan_game_play_by_play(
    season: int = _GAME_SEASON_OPTION,
    output: Path | None = _GAME_SEASON_DRAFT_OUTPUT_OPTION,
) -> None:
    """Write a draft manifest of the play-by-play pages of one season's selected games.

    Reads the cache only, and refuses while any selected game's box score is not cached.
    """

    settings = get_settings()
    try:
        plan = plan_game_play_by_play(
            season,
            cache=HtmlCache(settings.scraper_cache_dir),
            planned_at=datetime.now(UTC),
        )
    except (GameSeasonPlanningError, GameSeasonManifestError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    _write_game_season_draft(plan, season, output)


@acquisition_app.command("dry-run-game-season")
def acquisition_dry_run_game_season(
    manifest_path: Path,
    output: Path | None = _ACQUISITION_OUTPUT_OPTION,
) -> None:
    """Plan a draft or approved Stage 2 season manifest without downloading anything."""

    settings = get_settings()
    cache = HtmlCache(settings.scraper_cache_dir)
    try:
        manifest = load_game_season_manifest(manifest_path, require_approval=False)
        if manifest.page_type == PAGE_TYPE_PLAY_BY_PLAY:
            # The same scope check the live command runs, so a manifest that
            # strays from the Stage 2 selection fails before anyone approves it.
            verify_play_by_play_manifest_scope(manifest, cache=cache)
    except (GameSeasonManifestError, GameSeasonPlanningError) as exc:
        raise typer.BadParameter(str(exc)) from exc

    report = build_game_season_dry_run_report(manifest, cache=cache, settings=settings)
    _print_and_optionally_write_json(report.to_dict(), output)


@acquisition_app.command("acquire-game-season")
def acquisition_acquire_game_season(
    manifest_path: Path,
    owner_approved: bool = typer.Option(
        False,
        "--owner-approved",
        help="Required explicit owner approval for this Stage 2 season manifest.",
    ),
    execute_approved_manifest: bool = typer.Option(
        False,
        "--execute-approved-manifest",
        help="Required explicit confirmation to execute the approved acquisition.",
    ),
    max_fetches: int | None = typer.Option(
        None,
        "--max-fetches",
        min=1,
        help="Stop cleanly after this many live requests; rerun to resume from the cache.",
    ),
    output: Path | None = _ACQUISITION_OUTPUT_OPTION,
) -> None:
    """Run controlled Stage 2 cache acquisition of one approved season manifest."""

    if not owner_approved or not execute_approved_manifest:
        msg = "Refusing acquisition without --owner-approved and --execute-approved-manifest"
        console.print(msg)
        raise typer.Exit(code=1)

    settings = get_settings()
    cache = HtmlCache(settings.scraper_cache_dir)
    try:
        if output is not None and output.exists():
            # Each batch keeps its own report: counts, timings, and failures.
            msg = f"{output} already exists; give each batch its own --output"
            raise GameSeasonAcquisitionConfigurationError(msg)
        validate_game_season_acquisition_settings(settings)
        manifest = load_game_season_manifest(manifest_path, require_approval=True)
        validate_settings_within_season_manifest_policy(settings, manifest)
        if manifest.page_type == PAGE_TYPE_PLAY_BY_PLAY:
            verify_play_by_play_manifest_scope(manifest, cache=cache)
        # Claim the report file before any request, so a batch never fetches
        # pages and then has nowhere to record them.
        _reserve_report_output(output)
    except (
        GameSeasonAcquisitionConfigurationError,
        GameSeasonManifestError,
        GameSeasonPlanningError,
    ) as exc:
        # Keep validation diagnostics intact in logs and redirected stderr.
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc

    try:
        with BasketballReferenceClient(
            settings, max_429_retries=0, max_requests=max_fetches, follow_redirects=False
        ) as client:
            report = acquire_game_season_manifest(
                manifest, cache=cache, client=client, max_fetches=max_fetches
            )
    except GameSeasonAcquisitionStopped as exc:
        _publish_reserved_report(exc.report.to_dict(), output)
        raise typer.Exit(code=1) from exc

    _publish_reserved_report(report.to_dict(), output)


_AS_OF_OPTION = typer.Option(
    ...,
    "--as-of",
    help="The refresh date, YYYY-MM-DD. Required: the refresh never reads the clock.",
)
_AS_OF_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


def _parse_as_of(value: str) -> date:
    try:
        if _AS_OF_RE.fullmatch(value) is None:
            raise ValueError(value)
        return date.fromisoformat(value)
    except ValueError as exc:
        raise typer.BadParameter(f"--as-of must be a YYYY-MM-DD date, not {value!r}") from exc


_CURRENT_SEASON_OPTION = typer.Option(..., "--season", help="The season in progress, by end year.")
_CURRENT_SEASON_GAMES_OUTPUT_OPTION = typer.Option(
    None, "--output", help="File for the JSON report."
)
_CURRENT_SEASON_LOAD_ERRORS = (
    CurrentSeasonLoadError,
    CurrentSeasonPlanningError,
    SnapshotCacheError,
    CacheMetadataError,
)


_CURRENT_SEASON_LOAD_APPROVAL_OPTION = typer.Option(
    False,
    "--execute-approved-current-season-load",
    help="Required explicit approval to write the season in progress to DATABASE_URL.",
)


def _require_current_season_load_allowed(approved: bool, database_url: str) -> None:
    if not approved:
        msg = "Refusing current-season load without --execute-approved-current-season-load"
        raise typer.BadParameter(msg)
    try:
        require_load_target(database_url)
    except LoadTargetError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


_PLAY_BY_PLAY_SEASON_OPTION = typer.Option(
    ..., "--season", help="Season end year; repeat for several. Each is one transaction."
)
_PLAY_BY_PLAY_CONTAINER_OPTION = typer.Option(
    ..., "--source-container", help="Local container holding the restored ESPN archive."
)
_PLAY_BY_PLAY_ARCHIVE_OPTION = typer.Option(
    ...,
    "--archive-sha256",
    help="SHA-256 of the dump that archive was restored from, recorded on every feed. "
    "Only its format is checked here.",
)


@backfill_app.command("play-by-play")
def backfill_play_by_play(
    season: list[int] = _PLAY_BY_PLAY_SEASON_OPTION,
    source_container: str = _PLAY_BY_PLAY_CONTAINER_OPTION,
    archive_sha256: str = _PLAY_BY_PLAY_ARCHIVE_OPTION,
    execute_approved: bool = typer.Option(
        False,
        "--execute-approved-play-by-play-backfill",
        help="Required explicit approval to write event feeds to DATABASE_URL.",
    ),
    output: Path | None = _ACQUISITION_OUTPUT_OPTION,
) -> None:
    """Load event feeds from a restored local archive, one transaction per season, offline."""

    if not execute_approved:
        raise typer.BadParameter(
            "Refusing play-by-play backfill without --execute-approved-play-by-play-backfill"
        )
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", source_container):
        raise typer.BadParameter("--source-container must be a container name")
    if not re.fullmatch(r"[0-9a-f]{64}", archive_sha256):
        raise typer.BadParameter("--archive-sha256 must be 64 lowercase hexadecimal digits")
    if any(not FIRST_SEASON_END_YEAR <= year <= CURRENT_SEASON_END_YEAR for year in season):
        raise typer.BadParameter(
            f"--season must be between {FIRST_SEASON_END_YEAR} and {CURRENT_SEASON_END_YEAR}"
        )
    settings = get_settings()
    _require_write_target(settings.database_url)
    cache = HtmlCache(settings.scraper_cache_dir)
    reports: list[dict[str, object]] = []
    error: str | None = None
    with _locked_load(settings) as bind:
        if not isinstance(bind, Connection):
            raise typer.BadParameter("The event feeds require PostgreSQL")
        for year in sorted(set(season)):
            try:
                with bind.begin():
                    result = load_season(bind, source_container, year, archive_sha256, cache)
            except (OSError, RuntimeError, ValueError, SQLAlchemyError, psycopg.Error) as exc:
                # COPY uses the driver directly, so its errors arrive unwrapped. This season
                # rolled back whole; the seasons before it are committed.
                error = f"Season {year} rolled back: {exc}"
                break
            reports.append({"season": year, **result})
            typer.echo(
                f"Committed season {year}: {result['added']} added, "
                f"{result['reactivated']} reactivated, {result['unchanged']} unchanged",
                err=True,
            )
        if any(report["added"] for report in reports):
            _refresh_planner_statistics(bind)
    _print_and_optionally_write_json(
        {"completed": error is None, "error": error, "seasons": reports}, output
    )
    if error is not None:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(code=1)


@validation_app.command("play-by-play")
def validate_play_by_play(output: Path | None = _ACQUISITION_OUTPUT_OPTION) -> None:
    """Audit the stored event feeds read-only; report the lineup gate without enforcing it."""

    engine = create_db_engine(get_settings())
    try:
        with engine.connect() as connection:
            report = audit_play_by_play(connection)
    finally:
        engine.dispose()
    _print_and_optionally_write_json(report, output)
    if not report["passed"]:
        raise typer.Exit(code=1)


@backfill_app.command("current-season-identity")
def backfill_current_season_identity(
    season: int = _CURRENT_SEASON_OPTION,
    execute_approved: bool = _CURRENT_SEASON_LOAD_APPROVAL_OPTION,
) -> None:
    """Load the season in progress and its team-seasons from the latest snapshots, offline."""

    settings = get_settings()
    _require_current_season_load_allowed(execute_approved, settings.database_url)
    try:
        with _locked_load(settings) as bind:
            with create_session_factory(bind)() as session:
                report = run_current_season_identity(
                    session,
                    snapshots=SnapshotCache(settings.scraper_snapshot_dir),
                    season_end_year=season,
                )
            _refresh_planner_statistics(bind, ("core",))
    except _CURRENT_SEASON_LOAD_ERRORS as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    console.print_json(data=report.to_dict())


@backfill_app.command("current-season-games")
def backfill_current_season_games(
    season: int = _CURRENT_SEASON_OPTION,
    as_of: str = _AS_OF_OPTION,
    output: Path | None = _CURRENT_SEASON_GAMES_OUTPUT_OPTION,
    execute_approved: bool = _CURRENT_SEASON_LOAD_APPROVAL_OPTION,
) -> None:
    """Apply the latest schedule snapshots and cached box scores to core.games, offline."""

    as_of_date = _parse_as_of(as_of)
    settings = get_settings()
    _require_current_season_load_allowed(execute_approved, settings.database_url)
    try:
        with _locked_load(settings) as bind:
            with create_session_factory(bind)() as session:
                report = run_current_season_games(
                    session,
                    snapshots=SnapshotCache(settings.scraper_snapshot_dir),
                    archive=HtmlCache(settings.scraper_cache_dir),
                    season_end_year=season,
                    as_of=as_of_date,
                )
            _refresh_planner_statistics(bind)
    except _CURRENT_SEASON_LOAD_ERRORS as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    _print_and_optionally_write_json(report.to_dict(), output)
    if report.run_failed:
        raise typer.Exit(code=1)


@acquisition_app.command("dry-run-current-season")
def acquisition_dry_run_current_season(
    manifest_path: Path,
    as_of: str = _AS_OF_OPTION,
    output: Path | None = _ACQUISITION_OUTPUT_OPTION,
) -> None:
    """Print the current-season refresh plan from the latest snapshots, offline."""

    as_of_date = _parse_as_of(as_of)
    settings = get_settings()
    try:
        manifest = load_current_season_manifest(manifest_path, require_approval=False)
        report = build_current_season_dry_run_report(
            manifest,
            as_of=as_of_date,
            snapshots=SnapshotCache(settings.scraper_snapshot_dir),
            archive=HtmlCache(settings.scraper_cache_dir),
            settings=settings,
        )
    except (CurrentSeasonManifestError, CurrentSeasonPlanningError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc
    _print_and_optionally_write_json(report.to_dict(), output)


@acquisition_app.command("acquire-current-season")
def acquisition_acquire_current_season(
    manifest_path: Path,
    as_of: str = _AS_OF_OPTION,
    owner_approved: bool = typer.Option(
        False,
        "--owner-approved",
        help="Required explicit owner approval for this current-season refresh.",
    ),
    execute_approved_manifest: bool = typer.Option(
        False,
        "--execute-approved-manifest",
        help="Required explicit confirmation to execute the approved refresh.",
    ),
    max_fetches: int | None = typer.Option(
        None,
        "--max-fetches",
        min=1,
        help="Stop cleanly after this many live requests; rerun to resume.",
    ),
    output: Path | None = _ACQUISITION_OUTPUT_OPTION,
) -> None:
    """Run one gated refresh of the current season: schedule, team pages, new box scores."""

    if not owner_approved or not execute_approved_manifest:
        msg = "Refusing acquisition without --owner-approved and --execute-approved-manifest"
        console.print(msg)
        raise typer.Exit(code=1)

    as_of_date = _parse_as_of(as_of)
    settings = get_settings()
    try:
        validate_current_season_acquisition_settings(settings)
        manifest = load_current_season_manifest(manifest_path, require_approval=True)
        validate_settings_within_current_season_policy(settings, manifest)
    except (CurrentSeasonAcquisitionConfigurationError, CurrentSeasonManifestError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc

    try:
        with BasketballReferenceClient(
            settings, max_429_retries=0, max_requests=max_fetches, follow_redirects=False
        ) as client:
            report = refresh_current_season(
                manifest,
                as_of=as_of_date,
                snapshots=SnapshotCache(settings.scraper_snapshot_dir),
                archive=HtmlCache(settings.scraper_cache_dir),
                client=client,
                max_fetches=max_fetches,
            )
    except CurrentSeasonAcquisitionConfigurationError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc
    except CurrentSeasonAcquisitionStopped as exc:
        _print_and_optionally_write_json(exc.report.to_dict(), output)
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    _print_and_optionally_write_json(report.to_dict(), output)


_CATCH_UP_OUTPUT_OPTION = typer.Option(
    ..., "--output", help="New batch manifest path; an existing file is never replaced."
)
_CATCH_UP_BATCH_SIZE_OPTION = typer.Option(
    MAX_BOX_SCORES_PER_RUN, "--batch-size", help="Oldest missing box scores to list, 1 to 150."
)


@acquisition_app.command("plan-current-season-catch-up")
def plan_current_season_catch_up(
    output: Path = _CATCH_UP_OUTPUT_OPTION, batch_size: int = _CATCH_UP_BATCH_SIZE_OPTION
) -> None:
    """Draft one batch of the oldest scored games with no archived box score, offline."""

    settings = get_settings()
    try:
        plan = current_season_catch_up.draft(
            SnapshotCache(settings.scraper_snapshot_dir),
            HtmlCache(settings.scraper_cache_dir),
            batch_size,
        )
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("x", encoding="utf-8") as handle:
            json.dump(plan, handle, indent=2)
            handle.write("\n")
    except (OSError, ValueError, SnapshotCacheError, CacheMetadataError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc
    console.print_json(data={"output": str(output), **plan["backlog_at_draft"]})


@acquisition_app.command("dry-run-current-season-catch-up")
def dry_run_current_season_catch_up(
    manifest_path: Path, output: Path | None = _ACQUISITION_OUTPUT_OPTION
) -> None:
    """Check a batch against the latest snapshots and cache, offline. Accepts a draft."""

    try:
        report = current_season_catch_up.run_batch(manifest_path, get_settings(), live=False)
        _reserve_report_output(output)
    except (OSError, ValueError, SnapshotCacheError, CacheMetadataError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc
    _publish_reserved_report(report, output)


@acquisition_app.command("acquire-current-season-catch-up")
def acquire_current_season_catch_up(
    manifest_path: Path,
    owner_approved: bool = typer.Option(
        False, "--owner-approved", help="Confirm the owner instructed this run."
    ),
    execute_approved_manifest: bool = typer.Option(
        False, "--execute-approved-manifest", help="Confirm this manifest is the approved one."
    ),
    max_fetches: int | None = typer.Option(
        None, "--max-fetches", help="Lower this run's request budget."
    ),
    output: Path | None = _ACQUISITION_OUTPUT_OPTION,
) -> None:
    """Acquire one approved batch live, cache-first, stopping at the first failure."""

    if not owner_approved or not execute_approved_manifest:
        typer.echo(
            "Refusing live acquisition without --owner-approved and --execute-approved-manifest",
            err=True,
        )
        raise typer.Exit(code=1)
    try:
        report = current_season_catch_up.run_batch(
            manifest_path,
            get_settings(),
            live=True,
            max_fetches=max_fetches,
            before_requests=lambda: _reserve_report_output(output),
        )
    except (
        GameSeasonAcquisitionConfigurationError,
        OSError,
        ValueError,
        SnapshotCacheError,
        CacheMetadataError,
    ) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc
    _publish_reserved_report(report, output)
    if report["stopped_reason"] not in (None, "max_fetches"):
        raise typer.Exit(code=1)


def _write_game_season_draft(plan: GameSeasonPlan, season: int, output: Path | None) -> None:
    path = output or default_draft_path(season, plan.kind)
    try:
        write_draft_manifest(plan.manifest, path)
    except GameSeasonPlanningError as exc:
        raise typer.BadParameter(str(exc)) from exc
    console.print_json(data={**plan.summary, "draft_path": str(path.resolve())})


def _read_json_object(path: Path, label: str) -> dict[str, object]:
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise typer.BadParameter(f"Invalid {label} report JSON: {exc}") from exc
    if not isinstance(loaded, dict):
        raise typer.BadParameter(f"{label.capitalize()} report JSON must be an object.")
    return loaded


def _single_report_path(paths: list[Path] | None, option_name: str) -> Path | None:
    if not paths:
        return None
    if len(paths) > 1:
        raise typer.BadParameter(f"{option_name} accepts at most one path.")
    return paths[0]


def _print_backfill_report_and_exit_if_failed(
    data: dict[str, object],
    output: Path | None,
    *,
    failure_fields: tuple[str, ...],
) -> None:
    _print_and_optionally_write_json(data, output)
    nonzero_failures = {
        field_name: value
        for field_name in failure_fields
        if (value := data.get(field_name)) is not None
        and isinstance(value, int | float)
        and not isinstance(value, bool)
        and value != 0
    }
    if nonzero_failures:
        raise typer.Exit(code=1)


_RESERVED_REPORT_PLACEHOLDER = {"report_status": "reserved", "completed": False}


def _reserve_report_output(output: Path | None) -> None:
    """Create the report file exclusively, holding a placeholder; never reuse a path.

    The placeholder stays if the run dies before its report is published, so an
    interrupted batch is visible and its path is never handed out again.
    """

    if output is None:
        return
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        msg = f"cannot create the report file {output}: {exc}"
        raise GameSeasonAcquisitionConfigurationError(msg) from exc
    try:
        handle = output.open("x", encoding="utf-8")
    except FileExistsError as exc:
        msg = f"{output} already exists; give each batch its own --output"
        raise GameSeasonAcquisitionConfigurationError(msg) from exc
    except OSError as exc:
        msg = f"cannot create the report file {output}: {exc}"
        raise GameSeasonAcquisitionConfigurationError(msg) from exc
    try:
        with handle:
            json.dump(_RESERVED_REPORT_PLACEHOLDER, handle)
            handle.write("\n")
    except OSError as exc:
        # Only the file this call just created is removed.
        output.unlink(missing_ok=True)
        msg = f"cannot write the report file {output}: {exc}"
        raise GameSeasonAcquisitionConfigurationError(msg) from exc


def _publish_reserved_report(data: dict[str, object], output: Path | None) -> None:
    """Replace the reservation placeholder with the finished report, atomically.

    The report is written to a temporary file beside it and moved over the
    placeholder in one step, so a failed write leaves the readable placeholder,
    never a truncated report. On failure the full report goes to stdout and the
    command exits 1.
    """

    if output is None:
        console.print_json(data=data)
        return
    temp_path = output.with_name(f".{output.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temp_path.open("x", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, output)
    except OSError as exc:
        temp_path.unlink(missing_ok=True)
        typer.echo(
            f"Error: could not publish the report to {output} ({exc}); it still holds the "
            "reservation placeholder. The full report follows on stdout.",
            err=True,
        )
        console.print_json(data=data)
        raise typer.Exit(code=1) from exc
    console.print_json(data=_summarize_report(data, output))


def _print_and_optionally_write_json(data: dict[str, object], output: Path | None) -> None:
    if output is None:
        console.print_json(data=data)
        return
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
        handle.write("\n")
    console.print_json(data=_summarize_report(data, output))


def _summarize_report(data: dict[str, object], output: Path) -> dict[str, object]:
    """Reduce a report to its scalars plus lengths, so stdout stays small.

    Generic over the report's shape: no field name of any specific report is
    referenced here, so a new report type needs no change to this function.
    """

    summary: dict[str, object] = {
        key: len(value) if isinstance(value, list | tuple | dict) else value
        for key, value in data.items()
    }
    summary["output_path"] = str(output.resolve())
    return summary
