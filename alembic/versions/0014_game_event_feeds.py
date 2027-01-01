"""Store versioned play-by-play feeds and require public player identity.

The upgrade refuses, changing nothing, while any player lacks a public key. The four
event tables carry feed-level provenance, so they have no per-row cache lineage and no
`0013` cache-key check. Downgrade drops the event tables with their rows, which reload
from the source archive, and makes the player key nullable again.
"""

import sqlalchemy as sa
from alembic import op

revision = "0014_game_event_feeds"
down_revision = "0013_portable_lineage_checks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    missing = op.get_bind().scalar(
        sa.text("SELECT count(*) FROM core.players WHERE basketball_reference_player_id IS NULL")
    )
    if missing:
        raise RuntimeError(
            f"0014 refused: {missing} core.players row(s) have no basketball_reference_player_id"
        )
    op.alter_column(
        "players",
        "basketball_reference_player_id",
        schema="core",
        existing_type=sa.String(32),
        nullable=False,
    )
    op.create_table(
        "play_by_play_feeds",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("game_id", sa.Integer(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("external_game_id", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("adapter_version", sa.Text(), nullable=False),
        sa.Column("source_archive", sa.Text(), nullable=False),
        sa.Column("source_feed_label", sa.Text()),
        sa.Column("source_fill", sa.Text()),
        sa.Column("event_count", sa.Integer(), nullable=False),
        sa.Column("period_count", sa.Integer(), nullable=False),
        sa.Column("home_event_points", sa.Integer(), nullable=False),
        sa.Column("visitor_event_points", sa.Integer(), nullable=False),
        sa.Column("final_score_seen", sa.Boolean(), nullable=False),
        sa.Column("periods_valid", sa.Boolean(), nullable=False),
        sa.Column("reconciliation_status", sa.Text(), nullable=False),
        sa.Column("contradictions", sa.Text()),
        sa.Column("plus_minus_compared", sa.Integer(), nullable=False),
        sa.Column("plus_minus_exact", sa.Integer(), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("id", name="pk_stats_play_by_play_feeds"),
        sa.ForeignKeyConstraint(
            ["game_id"], ["core.games.id"], name="fk_stats_play_by_play_feeds_game_id"
        ),
        sa.UniqueConstraint(
            "game_id",
            "provider",
            "content_hash",
            "adapter_version",
            name="uq_stats_play_by_play_feeds_version",
        ),
        sa.CheckConstraint(
            "reconciliation_status IN "
            "('reconciled','plus_minus_mismatch','contradicted','unverified')",
            name="ck_stats_play_by_play_feeds_status",
        ),
        sa.CheckConstraint(
            "event_count > 0 AND period_count > 0 "
            "AND home_event_points >= 0 AND visitor_event_points >= 0 "
            "AND plus_minus_exact BETWEEN 0 AND plus_minus_compared",
            name="ck_stats_play_by_play_feeds_counts",
        ),
        sa.CheckConstraint(
            "reconciliation_status = 'unverified' "
            "OR (reconciliation_status = 'contradicted') = (contradictions IS NOT NULL)",
            name="ck_stats_play_by_play_feeds_contradictions",
        ),
        schema="stats",
    )
    op.create_index(
        "uq_stats_play_by_play_feeds_current",
        "play_by_play_feeds",
        ["game_id"],
        unique=True,
        schema="stats",
        postgresql_where=sa.text("is_current"),
    )
    op.create_table(
        "play_by_play_events",
        sa.Column("feed_id", sa.Integer(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("period", sa.Integer(), nullable=False),
        sa.Column("clock", sa.Text()),
        sa.Column("seconds_remaining", sa.Float()),
        sa.Column("side", sa.Text(), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("points", sa.Integer(), nullable=False),
        sa.Column("home_score", sa.Integer()),
        sa.Column("visitor_score", sa.Integer()),
        sa.Column("description", sa.Text()),
        sa.Column("source_sequence", sa.Integer(), nullable=False),
        sa.Column("source_play_id", sa.Text()),
        sa.Column("source_type_id", sa.Integer()),
        sa.Column("source_type", sa.Text()),
        sa.Column("source_scoring_play", sa.Boolean()),
        sa.Column("source_score_value", sa.Integer()),
        sa.Column("source_shooting_play", sa.Boolean()),
        sa.Column("source_points_attempted", sa.Integer()),
        sa.Column("source_x", sa.Float()),
        sa.Column("source_y", sa.Float()),
        sa.Column("source_wallclock", sa.DateTime(timezone=True)),
        sa.PrimaryKeyConstraint("feed_id", "sequence", name="pk_stats_play_by_play_events"),
        sa.ForeignKeyConstraint(
            ["feed_id"],
            ["stats.play_by_play_feeds.id"],
            name="fk_stats_play_by_play_events_feed_id",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "feed_id", "source_sequence", name="uq_stats_play_by_play_events_source_sequence"
        ),
        sa.CheckConstraint(
            "side IN ('home','visitor','game')", name="ck_stats_play_by_play_events_side"
        ),
        sa.CheckConstraint("points BETWEEN 0 AND 3", name="ck_stats_play_by_play_events_points"),
        schema="stats",
    )
    op.create_table(
        "play_by_play_participants",
        sa.Column("feed_id", sa.Integer(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("external_actor_id", sa.Text(), nullable=False),
        sa.Column("player_id", sa.Integer()),
        sa.PrimaryKeyConstraint(
            "feed_id", "sequence", "ordinal", name="pk_stats_play_by_play_participants"
        ),
        sa.ForeignKeyConstraint(
            ["feed_id", "sequence"],
            ["stats.play_by_play_events.feed_id", "stats.play_by_play_events.sequence"],
            name="fk_stats_play_by_play_participants_event",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["player_id"], ["core.players.id"], name="fk_stats_play_by_play_participants_player_id"
        ),
        schema="stats",
    )
    op.create_index(
        "ix_stats_play_by_play_participants_player",
        "play_by_play_participants",
        ["player_id"],
        schema="stats",
    )
    op.create_table(
        "play_by_play_period_lineups",
        sa.Column("feed_id", sa.Integer(), nullable=False),
        sa.Column("period", sa.Integer(), nullable=False),
        sa.Column("team_season_id", sa.Integer(), nullable=False),
        sa.Column("player_id", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint(
            "feed_id",
            "period",
            "team_season_id",
            "player_id",
            name="pk_stats_play_by_play_period_lineups",
        ),
        sa.ForeignKeyConstraint(
            ["feed_id"],
            ["stats.play_by_play_feeds.id"],
            name="fk_stats_play_by_play_period_lineups_feed_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["team_season_id"],
            ["core.team_seasons.id"],
            name="fk_stats_play_by_play_period_lineups_team_season_id",
        ),
        sa.ForeignKeyConstraint(
            ["player_id"],
            ["core.players.id"],
            name="fk_stats_play_by_play_period_lineups_player_id",
        ),
        schema="stats",
    )


def downgrade() -> None:
    op.drop_table("play_by_play_period_lineups", schema="stats")
    op.drop_table("play_by_play_participants", schema="stats")
    op.drop_table("play_by_play_events", schema="stats")
    op.drop_table("play_by_play_feeds", schema="stats")
    op.alter_column(
        "players",
        "basketball_reference_player_id",
        schema="core",
        existing_type=sa.String(32),
        nullable=True,
    )
