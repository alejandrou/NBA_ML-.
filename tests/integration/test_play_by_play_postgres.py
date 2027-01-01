"""The event-feed load against real PostgreSQL: COPY, versions, constraints, and the audit.

The archive is replaced by in-memory rows; everything after it is the production path.
Each test runs inside the lane's rolled-back outer transaction, and a season's own
transaction is a savepoint within it.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError

from nba_data.scraping.loaders import espn_play_by_play as loader
from nba_data.scraping.loaders.espn_play_by_play import (
    SOURCE_COUNTERS,
    TARGET_COUNTERS,
    load_season,
)
from nba_data.scraping.snapshot_cache import CURRENT_SEASON_END_YEAR
from nba_data.validation.play_by_play_store import audit_play_by_play

pytestmark = pytest.mark.integration

YEAR = CURRENT_SEASON_END_YEAR
BREF = f"{YEAR - 1}10210BOS"
SHA = "a" * 64
HOME, AWAY = 2, 17
GID = 900
LINEAGE = (
    "'https://www.basketball-reference.com/boxscores/x.html','basketball-reference/x.html.gz','t'"
)


def _rows(connection: Connection, sql: str, **params: Any) -> list[tuple[Any, ...]]:
    return [tuple(row) for row in connection.execute(text(sql), params)]


def _one(connection: Connection, sql: str, **params: Any) -> Any:
    return connection.execute(text(sql), params).scalar_one()


class Archive:
    """One source game: home athletes 101-106, visitors 201-205, six plays."""

    def __init__(self) -> None:
        self.game = {
            "game_id": GID, "periods": 1, "game_day": f"{YEAR - 1}-10-21",
            "home_team_id": HOME, "away_team_id": AWAY, "home_team_abbr": "BOS",
            "away_team_abbr": "BKN", "home_score": 5, "away_score": 2, "pbp_source": "full",
            "nba_stats_fill": None, "play_count": 6,
        }  # fmt: skip
        self.plays = [
            self._play(1, 720, "Jumpball", "Jump ball", None),
            self._play(2, 600, "Jump Shot", "makes three point jumper", HOME, 101, 102, points=3, score=(3, 0)),
            self._play(3, 500, "Free Throw - 1 of 1", "makes free throw", AWAY, 201, points=1, raw=0, score=(3, 1)),
            self._play(4, 500, "Free Throw - 1 of 1", "makes free throw", AWAY, 201, points=1, raw=0, score=(3, 2)),
            self._play(5, 400, "Substitution", "F enters the game for E", HOME, 106, 105, score=(3, 2)),
            self._play(6, 300, "Jump Shot", "makes jumper", HOME, 106, 999, points=2, score=(5, 2)),
        ]  # fmt: skip

    @staticmethod
    def _play(
        sequence: int, clock: float, label: str, words: str, team: int | None, *who: int,
        points: int = 0, raw: int | None = None, score: tuple[int, int] = (0, 0),
    ) -> dict[str, Any]:  # fmt: skip
        people = [*who, None, None, None]
        return {
            "sequence": sequence, "play_id": f"p{sequence}", "period": 1, "clock": str(clock),
            "clock_seconds": clock, "type_id": 7, "type_text": label, "text": words,
            "team_id": team, "athlete_1_id": people[0], "athlete_2_id": people[1],
            "athlete_3_id": people[2], "home_score": score[0], "away_score": score[1],
            "scoring_play": points > 0, "score_value": points if raw is None else raw,
            "shooting_play": points > 0, "points_attempted": points, "coord_x": 1.5,
            "coord_y": -2.0, "wallclock": "2026-10-21T23:10:00+00:00", "home_win_pct": 0.5,
        }  # fmt: skip

    def source_rows(self, _container: str, query: str) -> Iterator[Any]:
        if "player_game_stats" in query:
            yield (
                GID,
                [
                    {
                        "athlete_id": 100 * side + n,
                        "team_id": team,
                        "name": f"Player {side}{n}",
                        **dict.fromkeys(SOURCE_COUNTERS, 0),
                        "points": 10 * side + n,
                    }
                    for side, team, count in ((1, HOME, 6), (2, AWAY, 5))
                    for n in range(1, count + 1)
                ],
            )
        elif "json_agg" in query:
            yield GID, copy.deepcopy(self.plays)
        else:
            yield dict(self.game)


# What the box score publishes for the six plays above.
PLUS_MINUS = {
    "p11": 3, "p12": 3, "p13": 3, "p14": 3, "p15": 1, "p16": 2,
    "p21": -3, "p22": -3, "p23": -3, "p24": -3, "p25": -3,
}  # fmt: skip


class Box:
    """Stands in for the page cache: one box score whose only period is one the walk needs."""

    def __init__(self) -> None:
        self.html: str | None = "".join(
            f'<table id="box-{code}-q1-basic"><tbody>'
            + "".join(
                f'<tr><th data-append-csv="p{side}{n}"></th><td data-stat="mp">6:00</td></tr>'
                for n in range(1, count + 1)
            )
            + "</tbody></table>"
            for code, side, count in (("BOS", 1, 6), ("BRK", 2, 5))
        )

    def get(self, _url: str) -> str | None:
        return self.html


@pytest.fixture
def archive(postgres_connection: Connection, monkeypatch: pytest.MonkeyPatch) -> Archive:
    connection = postgres_connection
    season = _one(
        connection,
        "INSERT INTO core.seasons (season_year, league) VALUES (:y, 'NBA') RETURNING id",
        y=YEAR,
    )
    sides = {}
    for code in ("BOS", "BRK"):
        team = _one(
            connection,
            "INSERT INTO core.teams (basketball_reference_team_id, current_name) "
            "VALUES (:c, :c) RETURNING id",
            c=code,
        )
        sides[code] = _one(
            connection,
            "INSERT INTO core.team_seasons (team_id, season_id, team_abbreviation) "
            "VALUES (:t, :s, :c) RETURNING id",
            t=team, s=season, c=code,
        )  # fmt: skip
    game = _one(
        connection,
        "INSERT INTO core.games (basketball_reference_game_id, season_id, home_team_season_id, "
        "away_team_season_id, game_date, game_type, status) VALUES "
        "(:b, :s, :h, :a, :d, 'regular_season', 'final') RETURNING id",
        b=BREF, s=season, h=sides["BOS"], a=sides["BRK"], d=f"{YEAR - 1}-10-21",
    )  # fmt: skip
    for code, is_home, points in (("BOS", True, 5), ("BRK", False, 2)):
        connection.execute(
            text(
                "INSERT INTO stats.team_game_totals (game_id, team_season_id, is_home, "
                "seconds_played, pts, source_url, cache_path, parser_version, created_at, "
                f"updated_at) VALUES (:g, :t, :h, 14400, :p, {LINEAGE}, now(), now())"
            ),
            {"g": game, "t": sides[code], "h": is_home, "p": points},
        )
    counters = ",".join(TARGET_COUNTERS)
    for bref, plus_minus in PLUS_MINUS.items():
        player = _one(
            connection,
            "INSERT INTO core.players (basketball_reference_player_id, full_name) "
            "VALUES (:b, :n) RETURNING id",
            b=bref, n=f"Player {bref[1:]}",
        )  # fmt: skip
        connection.execute(
            text(
                "INSERT INTO stats.player_game_totals (game_id, player_id, team_season_id, "
                f"starter, participation, seconds_played, plus_minus, {counters}, source_url, "
                "cache_path, parser_version, created_at, updated_at) VALUES (:g, :p, :t, false, "
                f"'played', 360, :pm, :pts{',0' * (len(TARGET_COUNTERS) - 1)}, {LINEAGE}, "
                "now(), now())"
            ),
            {
                "g": game,
                "p": player,
                "t": sides["BOS" if bref[1] == "1" else "BRK"],
                "pm": plus_minus,
                "pts": int(bref[1:]),
            },  # fmt: skip
        )
    result = Archive()
    monkeypatch.setattr(loader, "source_rows", result.source_rows)
    return result


def _load(connection: Connection, box: Any = None) -> dict[str, Any]:
    with connection.begin_nested():
        return load_season(connection, "archive", YEAR, SHA, box or Box())


def _state(connection: Connection) -> tuple[int, ...]:
    return tuple(
        _one(connection, f"SELECT count(*) FROM stats.play_by_play_{table}")
        for table in ("feeds", "events", "participants", "period_lineups")
    )


def test_a_game_is_stored_with_its_evidence_and_source_values(
    postgres_connection: Connection, archive: Archive
) -> None:
    report = _load(postgres_connection)

    assert (report["added"], report["events"]) == (1, 6)
    assert report["added_by_status"] == {"reconciled": 1}
    assert _state(postgres_connection) == (1, 6, 8, 10)
    assert _rows(
        postgres_connection,
        "SELECT provider, external_game_id, source_archive, source_feed_label, event_count, "
        "period_count, home_event_points, visitor_event_points, final_score_seen, periods_valid, "
        "contradictions, plus_minus_compared, plus_minus_exact, is_current "
        "FROM stats.play_by_play_feeds",
    ) == [("espn_archive", "900", SHA, "full", 6, 1, 5, 2, True, True, None, 11, 11, True)]
    # The normalized free throw is worth one; the source's own zero is kept beside it.
    assert _rows(
        postgres_connection,
        "SELECT side, event_type, points, source_score_value, source_scoring_play, source_type, "
        "source_play_id, source_x, source_y FROM stats.play_by_play_events WHERE sequence = 3",
    ) == [("visitor", "free_throw", 1, 0, True, "Free Throw - 1 of 1", "p3", 1.5, -2.0)]
    # Athlete 999 is unknown: its id is kept and it resolves to nobody.
    assert _rows(
        postgres_connection,
        "SELECT p.role, p.external_actor_id, c.basketball_reference_player_id "
        "FROM stats.play_by_play_participants p LEFT JOIN core.players c ON c.id = p.player_id "
        "WHERE p.sequence IN (5, 6) ORDER BY p.sequence, p.ordinal",
    ) == [
        ("entering", "106", "p16"),
        ("leaving", "105", "p15"),
        ("shooter", "106", "p16"),
        ("other", "999", None),
    ]


def test_an_unchanged_rerun_writes_nothing(
    postgres_connection: Connection, archive: Archive
) -> None:
    _load(postgres_connection)
    before = _rows(postgres_connection, "SELECT id, xmin::text FROM stats.play_by_play_feeds")
    state = _state(postgres_connection)

    report = _load(postgres_connection)

    assert (report["added"], report["reactivated"], report["unchanged"]) == (0, 0, 1)
    assert _state(postgres_connection) == state
    after = _rows(postgres_connection, "SELECT id, xmin::text FROM stats.play_by_play_feeds")
    assert after == before


def test_a_changed_team_season_rebuilds_the_lineup_references(
    postgres_connection: Connection, archive: Archive, monkeypatch: pytest.MonkeyPatch
) -> None:
    _load(postgres_connection)
    match = loader.match_games

    def corrected(*args: Any) -> Any:
        games, missing, exceptions = match(*args)
        game, source = games[GID]
        games[GID] = ({**game, "home_tid": game["away_tid"], "away_tid": game["home_tid"]}, source)
        return games, missing, exceptions

    monkeypatch.setattr(loader, "match_games", corrected)
    assert _load(postgres_connection)["added"] == 1


def test_a_correction_adds_a_version_and_its_reversal_reactivates_the_first(
    postgres_connection: Connection, archive: Archive
) -> None:
    _load(postgres_connection)
    original = archive.plays[1]["text"]
    archive.plays[1]["text"] = "makes 30-foot three point jumper"

    assert _load(postgres_connection)["added"] == 1

    versions = "SELECT is_current FROM stats.play_by_play_feeds ORDER BY id"
    assert _rows(postgres_connection, versions) == [(False,), (True,)]
    assert _state(postgres_connection) == (2, 12, 16, 20)

    archive.plays[1]["text"] = original
    report = _load(postgres_connection)
    assert (report["added"], report["reactivated"]) == (0, 1)
    assert _rows(postgres_connection, versions) == [(True,), (False,)]


def test_a_new_adapter_version_replaces_feeds_of_the_same_content(
    postgres_connection: Connection, archive: Archive, monkeypatch: pytest.MonkeyPatch
) -> None:
    _load(postgres_connection)
    monkeypatch.setattr(loader, "ADAPTER", "next")

    assert _load(postgres_connection)["added"] == 1
    assert _rows(
        postgres_connection,
        "SELECT adapter_version FROM stats.play_by_play_feeds WHERE is_current",
    ) == [("next",)]


@pytest.mark.parametrize("fault", ["play count", "box score", "no plays"])
def test_a_failed_season_keeps_the_state_before_it(
    postgres_connection: Connection, archive: Archive, fault: str
) -> None:
    _load(postgres_connection)
    before = _state(postgres_connection)
    box = Box()
    archive.plays[1]["text"] = "changed, so the game would be rewritten"
    if fault == "play count":
        archive.game["play_count"] = 7
    elif fault == "box score":
        box.html = None
    else:
        archive.plays.clear()
        archive.game["play_count"] = 1

    with pytest.raises(ValueError):
        _load(postgres_connection, box)

    assert _state(postgres_connection) == before
    current = "SELECT count(*) FROM stats.play_by_play_feeds WHERE is_current"
    assert _one(postgres_connection, current) == 1


@pytest.mark.parametrize(
    ("sql", "constraint"),
    [
        (
            "INSERT INTO stats.play_by_play_feeds (game_id, provider, external_game_id, "
            "content_hash, adapter_version, source_archive, event_count, period_count, "
            "home_event_points, visitor_event_points, final_score_seen, periods_valid, "
            "reconciliation_status, plus_minus_compared, plus_minus_exact, is_current) "
            "SELECT game_id, 'other', external_game_id, content_hash, adapter_version, "
            "source_archive, 1, 1, 0, 0, true, true, 'unverified', 0, 0, true "
            "FROM stats.play_by_play_feeds",
            "uq_stats_play_by_play_feeds_current",
        ),
        (
            "UPDATE stats.play_by_play_feeds SET reconciliation_status = 'fine'",
            "ck_stats_play_by_play_feeds_",
        ),
        (
            "UPDATE stats.play_by_play_feeds SET contradictions = 'starters'",
            "ck_stats_play_by_play_feeds_contradictions",
        ),
        (
            "UPDATE stats.play_by_play_feeds SET plus_minus_exact = 99",
            "ck_stats_play_by_play_feeds_counts",
        ),
        (
            "UPDATE stats.play_by_play_events SET points = 220 WHERE sequence = 2",
            "ck_stats_play_by_play_events_points",
        ),
        (
            "UPDATE stats.play_by_play_events SET side = 'away' WHERE sequence = 2",
            "ck_stats_play_by_play_events_side",
        ),
        (
            "UPDATE stats.play_by_play_events SET source_sequence = 1 WHERE sequence = 2",
            "uq_stats_play_by_play_events_source_sequence",
        ),
        (
            "UPDATE stats.play_by_play_participants SET player_id = -1",
            "fk_stats_play_by_play_participants_player_id",
        ),
        (
            "UPDATE core.players SET basketball_reference_player_id = NULL",
            "basketball_reference_player_id",
        ),
    ],
)
def test_the_database_enforces_the_feed_contract(
    postgres_connection: Connection, archive: Archive, sql: str, constraint: str
) -> None:
    _load(postgres_connection)

    with pytest.raises(IntegrityError, match=constraint), postgres_connection.begin_nested():
        postgres_connection.execute(text(sql))


def test_deleting_a_feed_deletes_its_rows(
    postgres_connection: Connection, archive: Archive
) -> None:
    _load(postgres_connection)

    postgres_connection.execute(text("DELETE FROM stats.play_by_play_feeds"))

    assert _state(postgres_connection) == (0, 0, 0, 0)


def _season(report: dict[str, Any]) -> dict[str, Any]:
    (row,) = (row for row in report["seasons"] if row["season"] == YEAR)
    return row


def test_the_audit_counts_rows_itself_and_reports_the_gate(
    postgres_connection: Connection, archive: Archive
) -> None:
    _load(postgres_connection)

    row = _season(audit_play_by_play(postgres_connection))
    assert (row["final_games"], row["feeds"], row["games_without_feed"]) == (1, 1, 0)
    assert (row["events"], row["starter_groups"], row["expected_starter_groups"]) == (6, 2, 2)
    assert (row["participants"], row["unresolved_participants"]) == (8, 1)
    assert (row["published_lines"], row["compared_lines"], row["exact_lines"]) == (11, 11, 11)
    assert (row["incomplete_scoring"], row["failing_share"]) == (0, 0.0)

    postgres_connection.execute(text("DELETE FROM stats.play_by_play_events WHERE sequence = 6"))
    report = audit_play_by_play(postgres_connection)
    assert not report["passed"]
    assert f"{YEAR}: 1 wrong_event_rows" in report["problems"]
    assert f"{YEAR}: 1 wrong_event_points" in report["problems"]


def test_audit_rejects_a_missing_five_and_an_incomplete_comparison(
    postgres_connection: Connection, archive: Archive
) -> None:
    _load(postgres_connection)
    assert audit_play_by_play(postgres_connection)["impact_gate"]["passed"]
    postgres_connection.execute(
        text("DELETE FROM stats.play_by_play_period_lineups WHERE player_id IN "
             "(SELECT id FROM core.players WHERE basketball_reference_player_id LIKE 'p1%')")
    )
    report = audit_play_by_play(postgres_connection)
    assert f"{YEAR}: 1 missing_starter_groups" in report["problems"]
    assert not report["impact_gate"]["passed"]

    postgres_connection.execute(
        text("UPDATE stats.play_by_play_feeds SET plus_minus_compared=10, plus_minus_exact=10")
    )
    report = audit_play_by_play(postgres_connection)
    assert f"{YEAR}: 1 wrong_comparison_counts" in report["problems"]
    assert report["impact_gate"]["not_compared_lines"] == 1
    assert not report["impact_gate"]["passed"]


def test_the_audit_never_passes_an_empty_store(
    postgres_connection: Connection, archive: Archive
) -> None:
    report = audit_play_by_play(postgres_connection)

    assert not report["passed"]
    assert len(report["problems"]) == YEAR - loader.FIRST_SEASON_END_YEAR
    assert report["impact_gate"]["failing_share"] is None
    assert report["impact_gate"]["passed"] is False
    # The season in progress only reports its gap.
    assert _season(report)["games_without_feed"] == 1
