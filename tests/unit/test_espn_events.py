"""The ESPN event adapter: what a source row means, and what a feed proves about lineups."""

from __future__ import annotations

from typing import Any

import pytest

from nba_data.scraping.espn_events import (
    STATUS_CONTRADICTED,
    STATUS_MISMATCH,
    STATUS_RECONCILED,
    STATUS_UNVERIFIED,
    Reconciliation,
    chronological,
    event_points,
    event_type,
    period_players,
    reconcile,
    roles,
)

HOME, AWAY = 1, 2
TEAMS = {HOME: "HOM", AWAY: "AWY"}
# Athlete n is core player n. 1-8 play for the home team, 11-18 for the visitor.
ACTORS = {n: n for n in (*range(1, 9), *range(11, 19))}
HOME_FIVE, AWAY_FIVE = {1, 2, 3, 4, 5}, {11, 12, 13, 14, 15}


class Feed:
    """Builds source rows in order, keeping the running score the source prints."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []
        self.score = [0, 0]

    def add(
        self,
        clock: float | None,
        type_text: str,
        text: str = "",
        team: int | None = None,
        *athletes: int | None,
        period: int = 1,
        **fields: Any,
    ) -> Feed:
        people = [*athletes, None, None, None]
        row = {
            "sequence": len(self.rows) + 1,
            "period": period,
            "clock": None if clock is None else str(clock),
            "clock_seconds": clock,
            "type_text": type_text,
            "text": text,
            "team_id": team,
            "athlete_1_id": people[0],
            "athlete_2_id": people[1],
            "athlete_3_id": people[2],
            "scoring_play": False,
            "score_value": 0,
            "shooting_play": False,
            "points_attempted": 0,
            "home_score": self.score[0],
            "away_score": self.score[1],
            "wallclock": None,
        }
        self.rows.append({**row, **fields})
        return self

    def shot(self, clock: float, team: int, who: int, points: int = 2, **fields: Any) -> Feed:
        self.score[0 if team == HOME else 1] += points
        kind = "Free Throw - 1 of 1" if points == 1 else "Jump Shot"
        return self.add(
            clock,
            kind,
            f"{who} makes shot",
            team,
            who,
            scoring_play=True,
            score_value=points,
            shooting_play=True,
            points_attempted=points,
            **fields,
        )

    def unlogged(self, team: int, points: int) -> Feed:
        """The running score moves and no row says why."""
        self.score[0 if team == HOME else 1] += points
        return self

    def sub(self, clock: float, team: int, entering: int, leaving: int, **fields: Any) -> Feed:
        text = f"{entering} enters the game for {leaving}"
        return self.add(clock, "Substitution", text, team, entering, leaving, **fields)


def _play(**fields: Any) -> dict[str, Any]:
    return (
        Feed()
        .add(600, fields.pop("type_text", ""), fields.pop("text", ""), HOME, 1, **fields)
        .rows[0]
    )


def _check(
    feed: Feed,
    published: dict[int, int],
    *,
    minutes: dict[tuple[int, str], set[int]] | None = None,
    scores: tuple[int, int] | None = None,
    periods: int = 1,
    actors: dict[int, int] = ACTORS,
) -> Reconciliation:
    feed.add(0, "End Period", "End of period", period=periods)
    return reconcile(
        chronological(feed.rows),
        periods=periods,
        teams=TEAMS,
        home_team=HOME,
        scores=scores or (feed.score[0], feed.score[1]),
        actors=actors,
        minutes=minutes or {(1, "HOM"): HOME_FIVE, (1, "AWY"): AWAY_FIVE},
        published=published,
    )


@pytest.mark.unit
def test_period_boxes_are_read_from_comments_and_skip_players_without_time() -> None:
    def table(period: str) -> str:
        return (
            f'<table id="box-BOS-{period}-basic"><tbody>'
            '<tr><th data-append-csv="a01"></th><td data-stat="mp">12:00</td></tr>'
            '<tr><th data-append-csv="b01"></th><td data-stat="mp">0:00</td></tr>'
            '<tr><th data-append-csv="c01"></th><td data-stat="reason">Did Not Play</td></tr>'
            "</tbody></table>"
        )

    html = f"<html><body>{table('q4')}<!-- {table('ot1')} --></body></html>"

    assert period_players(html) == {(4, "BOS"): {"a01"}, (5, "BOS"): {"a01"}}


@pytest.mark.unit
@pytest.mark.parametrize(
    ("fields", "kind", "points"),
    [
        # ESPN's made free throw worth zero, as in 2015 to 2025.
        (
            dict(
                type_text="Free Throw - 1 of 2",
                text="A makes free throw 1 of 2",
                scoring_play=True,
                shooting_play=True,
                points_attempted=1,
            ),
            "free_throw",
            1,
        ),
        (
            dict(
                type_text="Free Throw - 1 of 2",
                text="A misses free throw 1 of 2",
                shooting_play=True,
                points_attempted=1,
            ),
            "free_throw",
            0,
        ),
        (
            dict(
                type_text="Jump Shot",
                text="A makes 24-foot three point jumper",
                scoring_play=True,
                shooting_play=True,
                score_value=3,
                points_attempted=3,
            ),
            "made_field_goal",
            3,
        ),
        # The NBA Stats fill writes the signed margin where ESPN writes the shot's value.
        (
            dict(
                type_text="Driving Layup Shot",
                text="Beal 1' Driving Layup (11 PTS)",
                scoring_play=True,
                shooting_play=True,
                score_value=121,
                points_attempted=2,
            ),
            "made_field_goal",
            2,
        ),
        (
            dict(
                type_text="Jump Shot",
                text="MISS Rose 3' Jump Shot",
                shooting_play=True,
                score_value=-196,
                points_attempted=2,
            ),
            "missed_field_goal",
            0,
        ),
        (
            dict(type_text="Lost Ball Turnover", text="Parker Lost Ball", score_value=-115),
            "turnover",
            0,
        ),
        # A period marker is never a basket, whatever its scoring flag says.
        (
            dict(
                type_text="End Period", text="End of 2nd Period", scoring_play=True, score_value=115
            ),
            "period_end",
            0,
        ),
        # 2015 and 2016 tip-ins swapped labels with their rebounds.
        (
            dict(
                type_text="Offensive Rebound",
                text="Aaron Gordon makes two point shot",
                scoring_play=True,
            ),
            "made_field_goal",
            2,
        ),
        (
            dict(
                type_text="Dunk Putback Slam",
                text="Aaron Gordon offensive rebound",
                shooting_play=True,
                score_value=2,
                points_attempted=2,
            ),
            "rebound",
            0,
        ),
        (
            dict(
                type_text="No Shot (Default Shot)",
                text="Aron Baynes makes 3-foot",
                scoring_play=True,
                shooting_play=True,
                points_attempted=2,
            ),
            "made_field_goal",
            2,
        ),
        (dict(type_text="Traveling", text="A traveling"), "turnover", 0),
        (dict(type_text="Something New", text="?"), "other", 0),
        (dict(type_text=None, text=None), "other", 0),
    ],
)
def test_type_and_points_come_from_what_the_row_says(
    fields: dict[str, Any], kind: str, points: int
) -> None:
    play = _play(**fields)

    assert (event_type(play), event_points(play)) == (kind, points)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("A enters the game for B", ("entering", "leaving")),
        ("A enters the game for ", ("entering", "leaving")),
        # Both of these name only the player who left.
        ("enters the game for B", ("leaving", "other")),
        ("SUB: A FOR B", ("leaving", "other")),
    ],
)
def test_substitution_roles_follow_the_row_text(text: str, expected: tuple[str, str]) -> None:
    assert roles(_play(type_text="Substitution", text=text), "substitution") == expected


@pytest.mark.unit
def test_shot_roles_name_the_assist_in_both_source_formats() -> None:
    for text in ("A makes layup (B assists)", "A Layup (4 PTS) (B 2 AST)"):
        assert roles(_play(text=text), "made_field_goal") == ("shooter", "assister")
    assert roles(_play(text="B blocks A 's layup"), "missed_field_goal") == ("shooter", "blocker")


@pytest.mark.unit
def test_rows_follow_the_clock_and_keep_source_order_at_one_reading() -> None:
    feed = Feed().add(600, "Foul", "first").add(500, "Foul", "late entry follows")
    feed.add(None, "Timeout", "no clock").add(550, "Foul", "entered late").add(500, "Foul", "last")

    assert [play["text"] for play in chronological(feed.rows)] == [
        "first",
        "entered late",
        "late entry follows",
        "no clock",
        "last",
    ]


@pytest.mark.unit
def test_points_at_a_clock_reading_belong_to_the_players_before_the_change() -> None:
    feed = Feed().sub(300, HOME, 6, 5).shot(300, HOME, 1).shot(100, HOME, 6)
    minutes = {(1, "HOM"): {1, 2, 3, 4, 5, 6}, (1, "AWY"): AWAY_FIVE}

    check = _check(feed, {1: 4, 5: 2, 6: 2, 11: -4}, minutes=minutes)

    assert (check.status, check.compared, check.exact) == (STATUS_RECONCILED, 4, 4)
    assert check.starters[1, "HOM"] == HOME_FIVE


def _at(second: int) -> dict[str, str]:
    return {"wallclock": f"2015-03-29T00:28:{second:02d}+00:00"}


SIX_HOME = {(1, "HOM"): {1, 2, 3, 4, 5, 6}, (1, "AWY"): AWAY_FIVE}


@pytest.mark.unit
@pytest.mark.parametrize("foul", ["Personal Foul", "Technical Foul"])
def test_free_throws_belong_to_the_players_on_the_floor_at_their_foul(foul: str) -> None:
    """201503280CHI, first quarter, 2:00: a change, then a foul, then the free throw."""
    feed = Feed().sub(120, HOME, 6, 5, **_at(3)).add(120, foul, "foul", AWAY, 11, **_at(24))
    feed.shot(120, HOME, 1, 1, **_at(31))

    check = _check(feed, {1: 1, 5: 0, 6: 1, 11: -1}, minutes=SIX_HOME)

    assert (check.status, check.exact) == (STATUS_RECONCILED, 4)


@pytest.mark.unit
def test_a_basket_after_a_finished_change_belongs_to_the_new_players() -> None:
    feed = Feed().sub(120, HOME, 6, 5, **_at(3)).shot(120, HOME, 6, **_at(9))

    assert _check(feed, {1: 2, 5: 0, 6: 2}, minutes=SIX_HOME).status == STATUS_RECONCILED


@pytest.mark.unit
def test_a_change_during_the_free_throws_does_not_move_them() -> None:
    feed = Feed().add(120, "Shooting Foul", "foul", AWAY, 11, **_at(1))
    feed.shot(120, HOME, 1, 1, **_at(10)).sub(120, HOME, 6, 5, **_at(15))
    feed.shot(120, HOME, 1, 1, **_at(20))

    assert _check(feed, {1: 2, 5: 2, 6: 0}, minutes=SIX_HOME).status == STATUS_RECONCILED


@pytest.mark.unit
@pytest.mark.parametrize(
    ("change", "foul"),
    [(_at(24), _at(3)), (_at(3), _at(3)), ({}, _at(24)), (_at(3), {})],
    ids=["clock says later", "same second", "change undated", "foul undated"],
)
def test_a_change_the_wall_clock_does_not_confirm_keeps_the_reading_whole(
    change: dict[str, str], foul: dict[str, str]
) -> None:
    feed = Feed().sub(120, HOME, 6, 5, **change)
    feed.add(120, "Personal Foul", "foul", AWAY, 11, **foul).shot(120, HOME, 1, 1, **_at(31))

    assert _check(feed, {1: 1, 5: 1, 6: 0}, minutes=SIX_HOME).status == STATUS_RECONCILED


@pytest.mark.unit
def test_a_half_logged_change_is_not_finished_before_the_foul() -> None:
    feed = Feed().add(120, "Substitution", "6 enters the game for ", HOME, 6, **_at(3))
    feed.add(120, "Personal Foul", "foul", AWAY, 11, **_at(10)).shot(120, HOME, 1, 1, **_at(20))
    feed.add(120, "Substitution", "enters the game for 5", HOME, 5, **_at(25))

    check = _check(feed, {1: 1, 5: 1, 6: 0}, minutes=SIX_HOME)

    assert (check.status, check.contradictions) == (STATUS_RECONCILED, {})


@pytest.mark.unit
def test_opening_clock_substitutions_describe_the_change_between_periods() -> None:
    """202510210OKC: period two opens with four changes at 12:00, and those players start it."""

    feed = Feed().shot(600, HOME, 5)
    feed.sub(720, HOME, 6, 5, period=2).shot(400, HOME, 6, 3, period=2)
    feed.sub(200, HOME, 5, 6, period=2).shot(100, HOME, 5, period=2)
    minutes = {
        (1, "HOM"): HOME_FIVE,
        (1, "AWY"): AWAY_FIVE,
        (2, "HOM"): {1, 2, 3, 4, 5, 6},
        (2, "AWY"): AWAY_FIVE,
    }

    check = _check(feed, {1: 7, 5: 4, 6: 3, 11: -7}, minutes=minutes, periods=2)

    assert check.starters[2, "HOM"] == {1, 2, 3, 4, 6}
    assert check.status == STATUS_RECONCILED


@pytest.mark.unit
def test_an_overtime_opens_at_five_minutes() -> None:
    feed = Feed()
    for period in range(1, 5):
        feed.shot(600, HOME, 1, period=period)
    feed.sub(300, HOME, 6, 5, period=5).shot(200, HOME, 6, period=5)
    minutes = {(p, c): s for p in range(1, 6) for c, s in (("HOM", HOME_FIVE), ("AWY", AWAY_FIVE))}
    minutes[5, "HOM"] = {1, 2, 3, 4, 6}

    check = _check(feed, {1: 10, 5: 8, 6: 2, 11: -10}, minutes=minutes, periods=5)

    assert check.starters[5, "HOM"] == {1, 2, 3, 4, 6}
    assert check.status == STATUS_RECONCILED


@pytest.mark.unit
def test_a_change_split_over_two_rows_is_one_change() -> None:
    feed = Feed().shot(600, HOME, 1)
    feed.add(300, "Substitution", "6 enters the game for ", HOME, 6)
    feed.add(300, "Substitution", "enters the game for 5", HOME, 5)
    feed.shot(100, HOME, 6)
    minutes = {(1, "HOM"): {1, 2, 3, 4, 5, 6}, (1, "AWY"): AWAY_FIVE}

    assert _check(feed, {5: 2, 6: 2, 1: 4}, minutes=minutes).status == STATUS_RECONCILED


@pytest.mark.unit
def test_an_unfinished_row_completed_at_the_same_clock_is_not_a_second_entry() -> None:
    feed = Feed().add(300, "Substitution", "6 enters the game for ", HOME, 6)
    feed.sub(300, HOME, 6, 5).shot(100, HOME, 6)
    minutes = {(1, "HOM"): {1, 2, 3, 4, 5, 6}, (1, "AWY"): AWAY_FIVE}

    assert _check(feed, {5: 0, 6: 2, 1: 2}, minutes=minutes).status == STATUS_RECONCILED


@pytest.mark.unit
def test_an_entry_the_source_never_logged_is_settled_by_the_previous_period() -> None:
    feed = Feed().shot(600, HOME, 1)
    feed.add(300, "Substitution", "enters the game for 5", HOME, 5, period=2)
    feed.shot(100, HOME, 6, period=2)
    minutes = {
        (1, "HOM"): HOME_FIVE,
        (1, "AWY"): AWAY_FIVE,
        (2, "HOM"): {1, 2, 3, 4, 5, 6},
        (2, "AWY"): AWAY_FIVE,
    }

    check = _check(feed, {1: 4, 5: 2, 6: 2}, minutes=minutes, periods=2)

    assert check.starters[2, "HOM"] == HOME_FIVE
    assert check.status == STATUS_RECONCILED


@pytest.mark.unit
@pytest.mark.parametrize("home", [{1, 2, 3, 4}, {1, 2, 3, 4, 5, 6}])
def test_four_or_six_candidates_leave_the_period_unresolved(home: set[int]) -> None:
    feed = Feed().shot(600, HOME, 1)

    check = _check(feed, {1: 2, 11: -2}, minutes={(1, "HOM"): home, (1, "AWY"): AWAY_FIVE})

    assert check.status == STATUS_CONTRADICTED
    assert set(check.contradictions) == {"starters"}
    assert (1, "HOM") not in check.starters
    # Its lines are still compared, so it cannot leave the reproduction rate.
    assert check.compared == 2


@pytest.mark.unit
def test_illegal_and_unresolved_substitutions_stay_visible() -> None:
    minutes = {(1, "HOM"): HOME_FIVE, (1, "AWY"): AWAY_FIVE}
    illegal = _check(Feed().sub(300, HOME, 7, 8).shot(100, HOME, 1), {1: 2}, minutes=minutes)
    unknown = _check(Feed().sub(300, HOME, 99, 5).shot(100, HOME, 1), {1: 2}, minutes=minutes)

    assert illegal.status == unknown.status == STATUS_CONTRADICTED
    assert "substitution_illegal" in illegal.contradictions
    assert set(unknown.contradictions) == {"substitution_unresolved"}


@pytest.mark.unit
def test_points_missing_from_the_feed_are_recovered_from_its_running_score() -> None:
    """201510270ATL: the score moves from 2 to 4 with no row for the basket."""

    feed = Feed().shot(600, HOME, 1).unlogged(HOME, 2).add(500, "Foul", "A foul", AWAY, 11)
    feed.sub(400, HOME, 6, 5).shot(300, AWAY, 11)
    minutes = {(1, "HOM"): {1, 2, 3, 4, 5, 6}, (1, "AWY"): AWAY_FIVE}

    check = _check(feed, {1: 2, 5: 4, 6: -2, 11: -2}, minutes=minutes)

    assert check.status == STATUS_RECONCILED
    # The events alone still say what the source logged: the gap stays measurable.
    assert check.points == (2, 2)


@pytest.mark.unit
def test_an_official_total_alone_cannot_date_missing_points_to_the_last_lineup() -> None:
    feed = Feed().shot(600, HOME, 1).sub(400, HOME, 6, 5)
    minutes = {(1, "HOM"): {1, 2, 3, 4, 5, 6}, (1, "AWY"): AWAY_FIVE}

    check = _check(feed, {1: 4, 5: 2, 6: 2}, minutes=minutes, scores=(4, 0))

    assert check.status == STATUS_CONTRADICTED
    assert set(check.contradictions) == {"final_score_missing", "score_total"}
    assert check.exact == 1


@pytest.mark.unit
def test_a_score_printed_late_inside_a_complete_feed_adds_nothing() -> None:
    feed = Feed().shot(600, HOME, 1).add(590, "Foul", "", HOME, 1, home_score=5)
    feed.add(580, "Foul", "", HOME, 1, home_score=0).sub(500, HOME, 6, 5).shot(400, HOME, 1)
    minutes = {(1, "HOM"): {1, 2, 3, 4, 5, 6}, (1, "AWY"): AWAY_FIVE}

    check = _check(feed, {1: 4, 5: 2, 6: 2}, minutes=minutes)

    assert (check.status, check.points) == (STATUS_RECONCILED, (4, 0))


@pytest.mark.unit
def test_events_worth_more_than_the_final_contradict_it() -> None:
    check = _check(Feed().shot(600, HOME, 1, 3), {1: 3}, scores=(2, 0))

    assert check.status == STATUS_CONTRADICTED
    assert set(check.contradictions) == {"final_score_missing", "score_total"}


@pytest.mark.unit
def test_a_period_outside_the_game_contradicts_it_without_moving_the_walk() -> None:
    feed = Feed().shot(600, HOME, 1).add(100, "Foul", "", HOME, 1, period=29)

    check = _check(feed, {1: 2})

    assert not check.periods_valid
    assert set(check.contradictions) == {"period_set"}
    assert (check.compared, check.exact) == (1, 1)


@pytest.mark.unit
def test_a_basket_under_a_wrong_period_counts_as_stored_but_not_in_the_walk() -> None:
    """`201502100PHO` has one; the declared total must equal the sum of the stored events."""
    feed = Feed().shot(600, HOME, 1)
    feed.add(558, "Layup", "makes layup", HOME, 2, period=29, scoring_play=True, score_value=2)

    check = _check(feed, {1: 2})

    assert check.points == (4, 0)
    assert set(check.contradictions) == {"period_set"}
    assert check.exact == 1


@pytest.mark.unit
def test_a_different_published_line_is_a_mismatch_and_is_counted() -> None:
    check = _check(Feed().shot(600, HOME, 1), {1: 2, 2: 3, 11: -2})

    assert (check.status, check.compared, check.exact) == (STATUS_MISMATCH, 3, 2)


@pytest.mark.unit
@pytest.mark.parametrize("published", [{}, {1: 0, 11: 0}])
def test_blank_or_all_zero_plus_minus_verifies_nothing(published: dict[int, int]) -> None:
    check = _check(Feed().shot(600, HOME, 1), published)

    assert (check.status, check.compared, check.exact) == (STATUS_UNVERIFIED, 0, 0)
