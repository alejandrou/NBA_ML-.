"""Provider-versioned event feeds linked to Basketball Reference game identity.

Provenance is per feed, not per row: a feed names its provider, external game, source
archive, adapter version, and the hash of everything it was built from. Its events,
participants, and lineups belong to that feed and carry no lineage columns of their own,
unlike the cached-page tables in `stats.py`.

`source_*` columns hold the provider's own values. The unprefixed event columns are this
project's reading of them (`scraping/espn_events.py`).
"""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKeyConstraint,
    Index,
    Integer,
    PrimaryKeyConstraint,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
    text,
)

from nba_data.db.base import Base

FEED_STATUSES = ("reconciled", "plus_minus_mismatch", "contradicted", "unverified")

feeds = Table(
    "play_by_play_feeds",
    Base.metadata,
    Column("id", Integer, nullable=False),
    Column("game_id", Integer, nullable=False),
    Column("provider", Text, nullable=False),
    Column("external_game_id", Text, nullable=False),
    Column("content_hash", String(64), nullable=False),
    Column("adapter_version", Text, nullable=False),
    Column("source_archive", Text, nullable=False),
    Column("source_feed_label", Text),
    Column("source_fill", Text),
    Column("event_count", Integer, nullable=False),
    Column("period_count", Integer, nullable=False),
    Column("home_event_points", Integer, nullable=False),
    Column("visitor_event_points", Integer, nullable=False),
    Column("final_score_seen", Boolean, nullable=False),
    Column("periods_valid", Boolean, nullable=False),
    Column("reconciliation_status", Text, nullable=False),
    Column("contradictions", Text),
    Column("plus_minus_compared", Integer, nullable=False),
    Column("plus_minus_exact", Integer, nullable=False),
    Column("is_current", Boolean, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("id", name="pk_stats_play_by_play_feeds"),
    ForeignKeyConstraint(
        ["game_id"], ["core.games.id"], name="fk_stats_play_by_play_feeds_game_id"
    ),
    UniqueConstraint(
        "game_id",
        "provider",
        "content_hash",
        "adapter_version",
        name="uq_stats_play_by_play_feeds_version",
    ),
    CheckConstraint(
        "reconciliation_status IN ('reconciled','plus_minus_mismatch','contradicted','unverified')",
        name="ck_stats_play_by_play_feeds_status",
    ),
    CheckConstraint(
        "event_count > 0 AND period_count > 0 "
        "AND home_event_points >= 0 AND visitor_event_points >= 0 "
        "AND plus_minus_exact BETWEEN 0 AND plus_minus_compared",
        name="ck_stats_play_by_play_feeds_counts",
    ),
    CheckConstraint(
        "reconciliation_status = 'unverified' "
        "OR (reconciliation_status = 'contradicted') = (contradictions IS NOT NULL)",
        name="ck_stats_play_by_play_feeds_contradictions",
    ),
    Index(
        "uq_stats_play_by_play_feeds_current",
        "game_id",
        unique=True,
        postgresql_where=text("is_current"),
    ),
    schema="stats",
)

events = Table(
    "play_by_play_events",
    Base.metadata,
    Column("feed_id", Integer, nullable=False),
    Column("sequence", Integer, nullable=False),
    Column("period", Integer, nullable=False),
    Column("clock", Text),
    Column("seconds_remaining", Float),
    Column("side", Text, nullable=False),
    Column("event_type", Text, nullable=False),
    Column("points", Integer, nullable=False),
    Column("home_score", Integer),
    Column("visitor_score", Integer),
    Column("description", Text),
    Column("source_sequence", Integer, nullable=False),
    Column("source_play_id", Text),
    Column("source_type_id", Integer),
    Column("source_type", Text),
    Column("source_scoring_play", Boolean),
    Column("source_score_value", Integer),
    Column("source_shooting_play", Boolean),
    Column("source_points_attempted", Integer),
    Column("source_x", Float),
    Column("source_y", Float),
    Column("source_wallclock", DateTime(timezone=True)),
    PrimaryKeyConstraint("feed_id", "sequence", name="pk_stats_play_by_play_events"),
    ForeignKeyConstraint(
        ["feed_id"],
        ["stats.play_by_play_feeds.id"],
        name="fk_stats_play_by_play_events_feed_id",
        ondelete="CASCADE",
    ),
    UniqueConstraint(
        "feed_id", "source_sequence", name="uq_stats_play_by_play_events_source_sequence"
    ),
    CheckConstraint("side IN ('home','visitor','game')", name="ck_stats_play_by_play_events_side"),
    CheckConstraint("points BETWEEN 0 AND 3", name="ck_stats_play_by_play_events_points"),
    schema="stats",
)

participants = Table(
    "play_by_play_participants",
    Base.metadata,
    Column("feed_id", Integer, nullable=False),
    Column("sequence", Integer, nullable=False),
    Column("ordinal", Integer, nullable=False),
    Column("role", Text, nullable=False),
    Column("external_actor_id", Text, nullable=False),
    Column("player_id", Integer),
    PrimaryKeyConstraint(
        "feed_id", "sequence", "ordinal", name="pk_stats_play_by_play_participants"
    ),
    ForeignKeyConstraint(
        ["feed_id", "sequence"],
        ["stats.play_by_play_events.feed_id", "stats.play_by_play_events.sequence"],
        name="fk_stats_play_by_play_participants_event",
        ondelete="CASCADE",
    ),
    ForeignKeyConstraint(
        ["player_id"], ["core.players.id"], name="fk_stats_play_by_play_participants_player_id"
    ),
    Index("ix_stats_play_by_play_participants_player", "player_id"),
    schema="stats",
)

lineups = Table(
    "play_by_play_period_lineups",
    Base.metadata,
    Column("feed_id", Integer, nullable=False),
    Column("period", Integer, nullable=False),
    Column("team_season_id", Integer, nullable=False),
    Column("player_id", Integer, nullable=False),
    PrimaryKeyConstraint(
        "feed_id",
        "period",
        "team_season_id",
        "player_id",
        name="pk_stats_play_by_play_period_lineups",
    ),
    ForeignKeyConstraint(
        ["feed_id"],
        ["stats.play_by_play_feeds.id"],
        name="fk_stats_play_by_play_period_lineups_feed_id",
        ondelete="CASCADE",
    ),
    ForeignKeyConstraint(
        ["team_season_id"],
        ["core.team_seasons.id"],
        name="fk_stats_play_by_play_period_lineups_team_season_id",
    ),
    ForeignKeyConstraint(
        ["player_id"], ["core.players.id"], name="fk_stats_play_by_play_period_lineups_player_id"
    ),
    schema="stats",
)

PLAY_BY_PLAY_TABLES = (feeds, events, participants, lineups)
