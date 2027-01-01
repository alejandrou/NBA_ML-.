"""The event-feed tables: provenance lives on the feed, and a game has one current feed."""

from __future__ import annotations

import pytest
from sqlalchemy import CheckConstraint

from nba_data.db.models.play_by_play import (
    FEED_STATUSES,
    PLAY_BY_PLAY_TABLES,
    events,
    feeds,
    lineups,
    participants,
)

PER_ROW_LINEAGE = {"source_url", "cache_path", "parser_version"}


@pytest.mark.unit
def test_a_feed_names_everything_its_rows_come_from() -> None:
    provenance = (
        "provider",
        "external_game_id",
        "content_hash",
        "adapter_version",
        "source_archive",
        "created_at",
    )

    assert all(not feeds.c[name].nullable for name in provenance)
    for table in PLAY_BY_PLAY_TABLES:
        assert table.schema == "stats"
        assert not PER_ROW_LINEAGE & set(table.c.keys())


@pytest.mark.unit
def test_every_child_row_belongs_to_a_feed_and_goes_with_it() -> None:
    for table in (events, participants, lineups):
        assert table.c.feed_id.primary_key
        owners = [
            key
            for constraint in table.foreign_key_constraints
            if "feed_id" in constraint.column_keys
            for key in [constraint.ondelete]
        ]
        assert owners == ["CASCADE"]


@pytest.mark.unit
def test_a_game_has_one_current_feed_and_any_number_of_versions() -> None:
    (current,) = (index for index in feeds.indexes if index.unique)

    assert [column.name for column in current.columns] == ["game_id"]
    assert str(current.dialect_options["postgresql"]["where"]) == "is_current"


@pytest.mark.unit
def test_an_unresolved_participant_keeps_its_external_id() -> None:
    assert participants.c.player_id.nullable
    assert not participants.c.external_actor_id.nullable


@pytest.mark.unit
def test_the_status_check_lists_the_four_statuses() -> None:
    (check,) = (
        constraint
        for constraint in feeds.constraints
        if isinstance(constraint, CheckConstraint)
        and constraint.name == "ck_stats_play_by_play_feeds_status"
    )

    assert all(f"'{status}'" in str(check.sqltext) for status in FEED_STATUSES)
