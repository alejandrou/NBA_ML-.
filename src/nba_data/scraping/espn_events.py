"""Normalize exported ESPN events and check inferred lineups against published box scores.

Pure code: no database, no network. Every correction here is derived from fields the
source row carries; the row's own values are stored beside the normalized ones.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from lxml import etree

STATUS_RECONCILED = "reconciled"
STATUS_MISMATCH = "plus_minus_mismatch"
STATUS_CONTRADICTED = "contradicted"
STATUS_UNVERIFIED = "unverified"

_PERIOD_TABLE = re.compile(
    r'<table\b[^>]*\bid="box-([A-Z]{3})-(q|ot)(\d+)-basic"[^>]*>.*?</table>', re.S
)
_NO_ENTERING_NAME = re.compile(r"\s*enters the game for\b", re.I)
_NBA_STATS_SUBSTITUTION = re.compile(r"\s*SUB:", re.I)
_TEXT_KINDS = (
    ("rebound", "rebound"),
    ("turnover", "turnover"),
    ("traveling", "turnover"),
    ("timeout", "timeout"),
    ("foul", "foul"),
)
_LABEL_KINDS = (
    "substitution",
    "rebound",
    "turnover",
    "foul",
    "violation",
    "timeout",
    "jump ball",
    "steal",
    "block",
)


def period_players(html: str) -> dict[tuple[int, str], set[str]]:
    """Read the Basketball Reference period boxes, including tables inside HTML comments."""
    result = {}
    for match in _PERIOD_TABLE.finditer(html):
        team, kind, number = match.groups()
        period = int(number) + (4 if kind == "ot" else 0)
        table = etree.HTML(match.group())
        players = set()
        for row in table.xpath("//tbody/tr"):
            ids = row.xpath("./th/@data-append-csv")
            minutes = row.xpath("./td[@data-stat='mp']/text()")
            if (
                ids
                and minutes
                and re.fullmatch(r"\d+:[0-5]\d", minutes[0])
                and minutes[0] != "0:00"
            ):
                players.add(ids[0])
        result[period, team] = players
    return result


def opening_clock(period: int) -> float:
    """Seconds on the clock when a period starts."""
    return 720.0 if period <= 4 else 300.0


def _label(play: Mapping[str, Any]) -> str:
    return (play["type_text"] or "").lower()


def _text(play: Mapping[str, Any]) -> str:
    return (play["text"] or "").lower()


def _is_shot_text(text: str) -> bool:
    return "makes" in text or "miss" in text or "blocks" in text


def event_type(play: Mapping[str, Any]) -> str:
    label, text = _label(play), _text(play)
    if play["scoring_play"] and "makes" in text and "free throw" not in label:
        # Some 2015 and 2016 tip-ins carry their rebound's label.
        return "free_throw" if "free throw" in text else "made_field_goal"
    if "free throw" in label:
        return "free_throw"
    if play["shooting_play"]:
        if not play["scoring_play"] and not _is_shot_text(text):
            # The other half of that swap: a shot label on a rebound or a turnover.
            for token, kind in _TEXT_KINDS:
                if token in text:
                    return kind
        return "made_field_goal" if play["scoring_play"] else "missed_field_goal"
    for token in _LABEL_KINDS:
        if token in label:
            return token.replace(" ", "_")
    if "traveling" in label:
        return "turnover"
    if "period" in label or "quarter" in label or "game" in label:
        if "start" in label:
            return "period_start"
        if "end" in label:
            return "period_end"
    return "other"


def event_points(play: Mapping[str, Any]) -> int:
    """Return the points an event scored, zero for one that did not score.

    `score_value` alone is not the answer: ESPN encodes many made free throws as a
    scoring play worth zero, and the NBA Stats fill writes the signed score margin there.
    """
    kind = event_type(play)
    if not play["scoring_play"] or kind not in ("free_throw", "made_field_goal"):
        return 0
    if kind == "free_throw":
        return 1
    for value in (play["points_attempted"], play["score_value"]):
        if value in (2, 3):
            return int(value)
    return 3 if re.search(r"three[- ]point|3pt", _text(play)) else 2


def substitution_roles(play: Mapping[str, Any]) -> tuple[str, str]:
    """Return the roles of the first and second athlete of a substitution row."""
    text = play["text"] or ""
    if _NO_ENTERING_NAME.match(text) or _NBA_STATS_SUBSTITUTION.match(text):
        # One half of a split row ("enters the game for X"), and every NBA Stats row
        # ("SUB: A FOR X"), name only the leaving player's id.
        return ("leaving", "other")
    return ("entering", "leaving")


def roles(play: Mapping[str, Any], kind: str) -> tuple[str, ...]:
    text = _text(play)
    if kind == "substitution":
        return substitution_roles(play)
    if kind in {"made_field_goal", "missed_field_goal", "free_throw"}:
        if re.search(r"\bassists?\b|\d+ ast\b", text):
            return ("shooter", "assister")
        return ("shooter", "blocker" if "blocks" in text else "other")
    return {
        "rebound": ("rebounder",),
        "foul": ("fouler",),
        "turnover": ("turnover", "stealer") if "steals" in text else ("turnover",),
        "steal": ("stealer",),
        "block": ("blocker",),
    }.get(kind, ())


def chronological(plays: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Order a feed by period and clock, keeping source order inside one clock reading.

    A row without a clock takes the previous row's place, so it stays where the source put it.
    """
    clock: dict[int, float] = {}
    keyed = []
    for play in sorted(plays, key=lambda p: p["sequence"]):
        period = play["period"]
        if play["clock_seconds"] is not None:
            clock[period] = float(play["clock_seconds"])
        keyed.append(((period, -clock.get(period, opening_clock(period)), play["sequence"]), play))
    return [play for _, play in sorted(keyed, key=lambda pair: pair[0])]


@dataclass
class Reconciliation:
    """What a feed proves about one game, checked against its published box score."""

    starters: dict[tuple[int, str], set[int]] = field(default_factory=dict)
    status: str = STATUS_UNVERIFIED
    compared: int = 0
    exact: int = 0
    final_score_seen: bool = False
    periods_valid: bool = False
    points: tuple[int, int] = (0, 0)
    contradictions: Counter[str] = field(default_factory=Counter)


def _period_starters(
    plays: Sequence[dict[str, Any]],
    period: int,
    teams: Mapping[int, str],
    actors: Mapping[int, int],
    minutes: Mapping[tuple[int, str], set[int]],
) -> dict[int, set[int]]:
    """A player with minutes in a period started it unless a substitution first brings them in.

    From 2017-18 the source logs the changes made between periods as substitutions at the
    opening clock. Those describe how the previous period's last five became this period's
    first five, so they are not entries into a game in progress.
    """
    first: dict[tuple[int, int], str] = {}
    for play in plays:
        if event_type(play) != "substitution" or _between_periods(play, period):
            continue
        for slot, role in enumerate(substitution_roles(play), 1):
            actor = actors.get(play[f"athlete_{slot}_id"])
            if actor is not None:
                first.setdefault((play["team_id"], actor), role)
    return {
        team: {
            player
            for player in minutes.get((period, code), set())
            if first.get((team, player)) != "entering"
        }
        for team, code in teams.items()
    }


def _carry_over(
    closing: Mapping[int, set[int]],
    floor: dict[int, set[int]],
    plays: Sequence[dict[str, Any]],
    period: int,
    actors: Mapping[int, int],
) -> dict[int, set[int]]:
    """Settle a period with more than five candidates from the one before it.

    When the source logs who left but not who came on, the newcomer looks like a starter.
    The previous period's last five, after the changes logged between periods, name the real
    ones, provided all five are candidates here. Returns the others: each came on unlogged.
    """
    waiting: dict[int, set[int]] = {}
    for team, candidates in floor.items():
        if len(candidates) <= 5 or team not in closing:
            continue
        carried = set(closing[team])
        for play in plays:
            if (
                play["team_id"] != team
                or event_type(play) != "substitution"
                or not _between_periods(play, period)
            ):
                continue
            for slot, role in enumerate(substitution_roles(play), 1):
                actor = actors.get(play[f"athlete_{slot}_id"])
                if actor is not None:
                    (carried.add if role == "entering" else carried.discard)(actor)
        if len(carried) == 5 and carried < candidates:
            waiting[team] = candidates - carried
            floor[team] = carried
    return waiting


def _between_periods(play: Mapping[str, Any], period: int) -> bool:
    clock = play["clock_seconds"]
    return clock is not None and float(clock) >= opening_clock(period)


def reconcile(
    plays: Sequence[dict[str, Any]],
    *,
    periods: int,
    teams: dict[int, str],
    home_team: int,
    scores: tuple[int, int],
    actors: Mapping[int, int],
    minutes: Mapping[tuple[int, str], set[int]],
    published: Mapping[int, int],
) -> Reconciliation:
    """Walk a chronological feed, inferring lineups and each player's plus-minus.

    Every published line of a game with real plus-minus is compared, whatever the status,
    so a contradicted game counts against the reproduction rate instead of leaving it.
    """
    result = Reconciliation()
    problems = result.contradictions
    away_team = next(team for team in teams if team != home_team)
    by_period: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for play in plays:
        by_period[play["period"]].append(play)
    result.periods_valid = set(by_period) == set(range(1, periods + 1))
    if not result.periods_valid:
        problems["period_set"] += 1
    result.final_score_seen = any(
        (p["home_score"], p["away_score"]) == scores for p in by_period[periods]
    )
    if not result.final_score_seen:
        problems["final_score_missing"] += 1

    readings = _moments(plays, periods)
    sides = (home_team, away_team)
    logged = [tuple(_points_by(rows, team) for team in sides) for _, rows in readings]
    unlogged = _unlogged_points(readings, logged, scores)
    if any(event_points(play) and play["team_id"] not in teams for play in plays):
        problems["scoring_team"] += 1
    # What the stored events add up to, including one filed under a period that never was.
    result.points = (_points_by(plays, home_team), _points_by(plays, away_team))
    walked = tuple(sum(points[side] for points in (*logged, *unlogged)) for side in (0, 1))
    if walked != scores:
        problems["score_total"] += 1

    plus_minus: Counter[int] = Counter()
    floor: dict[int, set[int]] = {}
    waiting: dict[int, set[int]] = {}
    current = 0
    for (period, rows), points, missing in zip(readings, logged, unlogged, strict=True):
        if period != current:
            current = period
            closing = floor
            floor = _period_starters(by_period[period], period, teams, actors, minutes)
            waiting = _carry_over(closing, floor, by_period[period], period, actors)
            for team, side in floor.items():
                if len(side) == 5:
                    result.starters[period, teams[team]] = side.copy()
                else:
                    problems["starters"] += 1
        # Inside one moment, points belong to the players on the floor before the change.
        margin = points[0] + missing[0] - points[1] - missing[1]
        for player in floor[home_team]:
            plus_minus[player] += margin
        for player in floor[away_team]:
            plus_minus[player] -= margin
        _substitute(rows, period, floor, actors, problems, waiting)

    if any(published.values()):
        result.compared = len(published)
        result.exact = sum(plus_minus[player] == value for player, value in published.items())
        if problems:
            result.status = STATUS_CONTRADICTED
        elif result.exact == result.compared:
            result.status = STATUS_RECONCILED
        else:
            result.status = STATUS_MISMATCH
    return result


def _clock_readings(
    plays: Sequence[dict[str, Any]], periods: int
) -> list[tuple[int, list[dict[str, Any]]]]:
    """Group a chronological feed's rows by period and clock. A row without one joins the last."""
    readings: list[tuple[int, list[dict[str, Any]]]] = []
    clock = None
    for play in plays:
        period, seconds = play["period"], play["clock_seconds"]
        if not 1 <= period <= periods:
            continue
        same = readings and readings[-1][0] == period and seconds in (None, clock)
        if not same:
            readings.append((period, []))
            clock = seconds
        readings[-1][1].append(play)
    return readings


def _moments(
    plays: Sequence[dict[str, Any]], periods: int
) -> list[tuple[int, list[dict[str, Any]]]]:
    """Split a clock reading where a basket or a foul follows a finished substitution.

    Points belong to the five on the floor at the play that earned them: the shot, or the
    foul behind the free throws. Several plays share a stopped clock, so a change counts as
    earlier only when the feed's order and its wall clock both say so. Otherwise the
    reading stays whole and its points go to the players before the change.
    """
    moments: list[tuple[int, list[dict[str, Any]]]] = []
    for period, rows in _clock_readings(plays, periods):
        start = 0
        changed: list[dict[str, Any]] = []
        for index, play in enumerate(rows):
            kind = event_type(play)
            if kind == "substitution" and not _between_periods(play, period):
                changed.append(play)
            elif (
                changed
                and kind in ("foul", "made_field_goal")
                and all(_is_earlier(change, play) for change in changed)
                and _is_finished(rows[start:index], period)
            ):
                moments.append((period, rows[start:index]))
                start = index
                changed = []
        moments.append((period, rows[start:]))
    return moments


def _is_earlier(first: Mapping[str, Any], second: Mapping[str, Any]) -> bool:
    if first["wallclock"] is None or second["wallclock"] is None:
        return False
    return datetime.fromisoformat(first["wallclock"]) < datetime.fromisoformat(second["wallclock"])


def _is_finished(rows: Sequence[Mapping[str, Any]], period: int) -> bool:
    """Whether every team changed as many players in as out."""
    balance: Counter[int | None] = Counter()
    for team, named in _changes(rows, period):
        balance[team] += ("entering" in named) - ("leaving" in named)
    return not any(balance.values())


def _points_by(rows: Sequence[Mapping[str, Any]], team: int) -> int:
    return sum(event_points(play) for play in rows if play["team_id"] == team)


def _unlogged_points(
    readings: Sequence[tuple[int, Sequence[Mapping[str, Any]]]],
    logged: Sequence[tuple[int, ...]],
    scores: tuple[int, int],
) -> list[tuple[int, int]]:
    """Return the points each clock reading reveals that no event in the feed carries.

    About half of the 2015-16 feeds omit some scoring rows while their running score still
    includes them. Only the scores printed on scoring rows confirm a gap, and every later
    one must agree, as must the official final: a score printed early, late, or stale inside
    a complete feed adds nothing. The first reading to show a confirmed gap dates it.
    """
    result = [[0, 0] for _ in readings]
    for side, name in enumerate(("home_score", "away_score")):
        events = 0
        shown: list[int | None] = []
        proven: list[int | None] = []
        for (_, rows), points in zip(readings, logged, strict=True):
            events += points[side]
            printed = [play[name] for play in rows if play[name] is not None]
            scoring = [play[name] for play in rows if play[name] is not None and event_points(play)]
            shown.append(max(printed) - events if printed else None)
            proven.append(max(scoring) - events if scoring else None)
        limit = scores[side] - events
        limits = []
        for gap in reversed(proven):
            limit = limit if gap is None else min(limit, gap)
            limits.append(limit)
        limits.reverse()
        known = 0
        for index, gap in enumerate(shown):
            total = max(known, min(limits[index], limits[index] if gap is None else gap))
            if gap is not None:
                result[index][side] = total - known
                known = total
        # A final total alone cannot date a basket. Leave any remaining gap for
        # the score_total check instead of crediting the last five on the floor.
    return [(home, away) for home, away in result]


def _changes(
    group: Sequence[Mapping[str, Any]], period: int
) -> list[tuple[int | None, dict[str, int]]]:
    """Return one reading's substitutions as (team, {role: athlete}), without drafts.

    The source may log an entry before it knows who leaves, then log the whole change at
    the same clock. The unfinished row repeats a player the finished one already names.
    """
    rows = [
        (
            play["team_id"],
            {
                role: play[f"athlete_{slot}_id"]
                for slot, role in enumerate(substitution_roles(play), 1)
                if play[f"athlete_{slot}_id"] is not None
            },
        )
        for play in group
        if event_type(play) == "substitution" and not _between_periods(play, period)
    ]
    finished = {
        (team, role, who) for team, named in rows if len(named) > 1 for role, who in named.items()
    }
    changes = []
    for team, named in rows:
        if len(named) == 1:
            ((role, who),) = named.items()
            if (team, role, who) in finished:
                continue
            finished.add((team, role, who))
        changes.append((team, named))
    return changes


def _substitute(
    group: Sequence[dict[str, Any]],
    period: int,
    floor: dict[int, set[int]],
    actors: Mapping[int, int],
    problems: Counter[str],
    waiting: dict[int, set[int]],
) -> None:
    """Apply one clock reading's substitutions together, then check the floor.

    A change split over two rows, or chained through a third player, is only complete at
    the end of the reading.
    """
    changed = set()
    for team, athletes in _changes(group, period):
        named = {role: actors.get(who) for role, who in athletes.items()}
        if team not in floor or not named or None in named.values():
            problems["substitution_unresolved"] += 1
            continue
        changed.add(team)
        entering, leaving = named.get("entering"), named.get("leaving")
        if leaving is not None:
            if leaving not in floor[team]:
                problems["substitution_illegal"] += 1
            floor[team].discard(leaving)
        if entering is not None:
            if entering in floor[team]:
                problems["substitution_illegal"] += 1
            floor[team].add(entering)
    for team in changed:
        unlogged = waiting.get(team, set()) - floor[team]
        if unlogged and len(floor[team]) + len(unlogged) == 5:
            floor[team] |= unlogged
            del waiting[team]
        if len(floor[team]) != 5:
            problems["floor_size"] += 1
