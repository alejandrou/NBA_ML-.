"""Load game event feeds from a locally restored ESPN archive, one season per transaction.

The archive is read through `docker exec` and never written. Games match `core.games` by
date, teams, and both final scores; athletes match `core.players` by shared box lines. A
feed whose content and adapter are already current is left alone, so a rerun writes
nothing. Changed content adds a feed and keeps the old one.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping, Sequence
from datetime import date
from itertools import combinations
from typing import Any

from sqlalchemy import Connection, text

from nba_data.domain.source_tolerance import scores_agree
from nba_data.scraping.cache import HtmlCache
from nba_data.scraping.espn_events import (
    Reconciliation,
    chronological,
    event_points,
    event_type,
    period_players,
    reconcile,
    roles,
)
from nba_data.scraping.game_pilot_manifest import box_score_url
from nba_data.scraping.game_season_planning import select_season_games
from nba_data.scraping.snapshot_cache import CURRENT_SEASON_END_YEAR

PROVIDER = "espn_archive"
# Raise this whenever `espn_events` or the actor rules change what a feed would store:
# it is part of a feed's identity, so a rerun then replaces feeds instead of skipping them.
ADAPTER = "espn-archive-v5"
FIRST_SEASON_END_YEAR = 2015

# Source errors refused before small differences were accepted (GAME_DATASET_ACQUISITION.md).
# Each is excused only while it is not stored; a later game backfill may add it.
QUARANTINED = frozenset(
    {
        "201703250LAC",
        "201711110UTA",
        "201711240DEN",
        "201712040NOP",
        "202212250DEN",
        "202303020GSW",
        "202311210PHI",
    }
)
ALIASES = {
    "GS": "GSW",
    "NY": "NYK",
    "SA": "SAS",
    "PHX": "PHO",
    "UTAH": "UTA",
    "BKN": "BRK",
    "WSH": "WAS",
    "NO": "NOP",
    "CHA": "CHO",
}
DATE_EXCEPTIONS = {
    401161490: "202002230POR",
    401161528: "202002280LAC",
    401161530: "202002290ATL",
    401161536: "202002290PHO",
}
SOURCE_COUNTERS = [
    "points",
    "fgm",
    "fga",
    "fg3m",
    "fg3a",
    "ftm",
    "fta",
    "oreb",
    "dreb",
    "reb",
    "ast",
    "stl",
    "blk",
    "tov",
    "pf",
]
TARGET_COUNTERS = [
    "pts",
    "fg",
    "fga",
    "fg3",
    "fg3a",
    "ft",
    "fta",
    "orb",
    "drb",
    "trb",
    "ast",
    "stl",
    "blk",
    "tov",
    "pf",
]
GAME_SQL = """
SELECT g.id, g.basketball_reference_game_id AS bref, g.game_date, h.team_abbreviation AS home,
 a.team_abbreviation AS away, h.id AS home_tid, a.id AS away_tid, x.pts AS hp, y.pts AS ap
FROM core.games g JOIN core.seasons s ON s.id=g.season_id
JOIN core.team_seasons h ON h.id=g.home_team_season_id
JOIN core.team_seasons a ON a.id=g.away_team_season_id
LEFT JOIN stats.team_game_totals x ON x.game_id=g.id AND x.is_home
LEFT JOIN stats.team_game_totals y ON y.game_id=g.id AND NOT y.is_home
WHERE s.season_year=:year AND s.league='NBA' AND g.status='final'
AND g.game_type IN ('regular_season','cup_final')
"""
ROSTER_SQL = """
SELECT t.*, p.full_name, p.basketball_reference_player_id AS bref, ts.team_abbreviation AS team
FROM stats.player_game_totals t JOIN core.games g ON g.id=t.game_id
JOIN core.seasons s ON s.id=g.season_id JOIN core.players p ON p.id=t.player_id
JOIN core.team_seasons ts ON ts.id=t.team_season_id WHERE s.season_year=:year
"""


def source_rows(container: str, query: str) -> Iterator[Any]:
    command = [
        "docker",
        "exec",
        "-e",
        "PGOPTIONS=-cdefault_transaction_read_only=on",
        container,
        "psql",
        "-X",
        "-w",
        "-qAt",
        "-v",
        "ON_ERROR_STOP=1",
        "-U",
        "postgres",
        "-d",
        "espn_archive",
        "-c",
        query,
    ]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as process:
        assert process.stdout is not None
        try:
            for line in process.stdout:
                yield json.loads(line)
        finally:
            process.stdout.close()
        if process.wait():
            raise RuntimeError("Reading the local archive failed")


_SUFFIXES = frozenset({"jr", "sr", "ii", "iii", "iv", "v"})


def _name_tokens(name: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", name).casefold()
    words = [re.sub("[^a-z0-9]", "", word) for word in plain.split()]
    words = [word for word in words if word]
    return words[:-1] if len(words) > 2 and words[-1] in _SUFFIXES else words


def same_name(first: str, second: str) -> bool:
    """Equal names, ignoring accents, punctuation, and a generational suffix."""
    return "".join(_name_tokens(first)) == "".join(_name_tokens(second)) != ""


def compatible_name(first: str, second: str) -> bool:
    """Same surname and first initial, as in Vince and Vincent Edwards."""
    a, b = _name_tokens(first), _name_tokens(second)
    return len(a) > 1 and len(b) > 1 and a[-1] == b[-1] and a[0][0] == b[0][0]


def match_games(
    bind: Connection, container: str, year: int, cache: HtmlCache
) -> tuple[dict[int, tuple[Any, Any]], list[str], list[str]]:
    """Match one season's completed source games to core games.

    Returns the matches by source game id, the core finals the source lacks, and the
    season's documented quarantines. A finished season must match completely.
    """
    expected = bind.execute(text(GAME_SQL), {"year": year}).mappings().all()
    lookup = {(g["game_date"].isoformat(), g["home"], g["away"]): g for g in expected}
    by_id = {g["bref"]: g for g in expected}
    if not expected:
        raise ValueError(f"{year}: core.games holds no final game to attach events to")
    if len(lookup) != len(expected):
        raise ValueError(f"{year}: two core games share a date, home team, and visitor")
    documented: list[str] = []
    if year != CURRENT_SEASON_END_YEAR:
        selected = {g.game_id for g in select_season_games(year, cache=cache).games if g.game_id}
        documented = sorted((selected - by_id.keys()) & QUARANTINED)
        if selected - set(documented) != by_id.keys():
            raise ValueError(f"{year}: stored games differ from the reviewed schedule selection")
    matched: dict[int, tuple[Any, Any]] = {}
    seen: set[int] = set()
    for source in source_rows(
        container,
        f"""SELECT row_to_json(r) FROM (SELECT game_id, periods,
        (game_date AT TIME ZONE 'America/New_York')::date AS game_day, home_team_id,away_team_id,
        home_team_abbr,away_team_abbr,home_score,away_score,pbp_source,nba_stats_fill,play_count
        FROM public.games WHERE season={int(year)} AND completed) r""",
    ):
        home, away = (
            ALIASES.get(source[k], source[k]) for k in ("home_team_abbr", "away_team_abbr")
        )
        gid = source["game_id"]
        game = lookup.get((source["game_day"], home, away))
        if gid in DATE_EXCEPTIONS:
            candidate = by_id.get(DATE_EXCEPTIONS[gid])
            if candidate and (candidate["home"], candidate["away"]) == (home, away):
                days = (date.fromisoformat(source["game_day"]) - candidate["game_date"]).days
                if days in (0, 1):
                    game = candidate
        if game is None:
            continue
        if game["id"] in seen:
            raise ValueError(f"{game['bref']}: two source games match")
        if not scores_agree(
            [(source["home_score"], source["away_score"]), (game["hp"], game["ap"])]
        ):
            raise ValueError(f"{game['bref']}: the source final score differs")
        seen.add(game["id"])
        matched[gid] = (game, source)
    missing = sorted(g["bref"] for g in expected if g["id"] not in seen)
    if missing and year != CURRENT_SEASON_END_YEAR:
        raise ValueError(f"{year}: the source lacks {len(missing)} core games: {missing[:20]}")
    return matched, missing, documented


class ActorVotes:
    """Evidence that an ESPN athlete is a core player, collected one shared box line at a time.

    A name alone never identifies anyone. A vote needs the same game, the same team, and an
    identical non-empty box line; the name then decides between equal lines. A line whose
    name disagrees counts only as weak evidence, so it takes two and no contrary vote.
    """

    def __init__(self) -> None:
        self.named: dict[int, Counter[int]] = defaultdict(Counter)
        self.unnamed: dict[int, Counter[int]] = defaultdict(Counter)
        self.lines: dict[int, dict[int, tuple[Any, ...]]] = defaultdict(dict)

    def add(self, game: int, line: Mapping[str, Any], team_roster: Sequence[Any]) -> None:
        athlete = line["athlete_id"]
        signature = tuple(line[c] for c in SOURCE_COUNTERS)
        self.lines[athlete][game] = signature
        if not any(signature):
            return
        equal = [r for r in team_roster if tuple(r[c] for c in TARGET_COUNTERS) == signature]
        name = line["name"] or ""
        for agrees in (same_name, compatible_name):
            named = [r for r in equal if agrees(r["full_name"], name)]
            if len(named) == 1:
                self.named[athlete][named[0]["player_id"]] += 1
                return
            if named:
                return
        if len(equal) == 1 and (line["fga"] or 0) >= 3:
            self.unnamed[athlete][equal[0]["player_id"]] += 1

    def resolve(self) -> dict[int, int]:
        resolved: dict[int, int] = {}
        for athlete in self.lines:
            named, unnamed = self.named[athlete], self.unnamed[athlete]
            players = named.keys() | unnamed.keys()
            if len(players) != 1:
                continue
            (player,) = players
            if named[player] >= 1 or unnamed[player] >= 2:
                resolved[athlete] = player
        by_player: dict[int, list[int]] = defaultdict(list)
        for athlete, player in resolved.items():
            by_player[player].append(athlete)
        for athletes in by_player.values():
            if any(self._are_two_people(a, b) for a, b in combinations(athletes, 2)):
                for athlete in athletes:
                    del resolved[athlete]
        return resolved

    def _are_two_people(self, first: int, second: int) -> bool:
        """ESPN reissues a player's id, and may list both ids in one game.

        The duplicate row then repeats the line or is empty. Two different lines in the
        same game are two people.
        """
        return any(
            any(line) and any(self.lines[second][game]) and line != self.lines[second][game]
            for game, line in self.lines[first].items()
            if game in self.lines[second]
        )


def player_maps(
    bind: Connection, container: str, year: int, games: Mapping[int, tuple[Any, Any]]
) -> tuple[dict[int, list[Any]], dict[int, dict[int, int]]]:
    """Return each core game's roster and each source game's athlete-to-player mapping."""
    rosters: dict[int, list[Any]] = defaultdict(list)
    for row in bind.execute(text(ROSTER_SQL), {"year": year}).mappings():
        rosters[row["game_id"]].append(row)
    votes = ActorVotes()
    for gid, lines in source_rows(
        container,
        f"""SELECT json_build_array(g.game_id,json_agg(
        to_jsonb(p) || jsonb_build_object('name',a.display_name))) FROM public.games g
        JOIN public.player_game_stats p USING(game_id) JOIN public.athletes a USING(athlete_id)
        WHERE g.season={int(year)} GROUP BY g.game_id""",
    ):
        if gid not in games:
            continue
        game, source = games[gid]
        codes = {source["home_team_id"]: game["home"], source["away_team_id"]: game["away"]}
        for line in lines:
            if line["team_id"] not in codes:
                continue
            team = codes[line["team_id"]]
            votes.add(gid, line, [r for r in rosters[game["id"]] if r["team"] == team])
    resolved = votes.resolve()
    maps = {}
    for gid, (game, _) in games.items():
        on_roster = {r["player_id"] for r in rosters[game["id"]]}
        maps[gid] = {athlete: player for athlete, player in resolved.items() if player in on_roster}
    return rosters, maps


EVENT_COLUMNS = (
    "feed_id,sequence,period,clock,seconds_remaining,side,event_type,points,home_score,"
    "visitor_score,description,source_sequence,source_play_id,source_type_id,source_type,"
    "source_scoring_play,source_score_value,source_shooting_play,source_points_attempted,"
    "source_x,source_y,source_wallclock"
)


def _copy(cursor: Any, table: str, columns: str, rows: Sequence[tuple[Any, ...]]) -> None:
    if rows:
        with cursor.copy(f"COPY stats.play_by_play_{table} ({columns}) FROM STDIN") as copy:
            for row in rows:
                copy.write_row(row)


def _content_hash(*parts: Any) -> str:
    """Hash everything a feed is built from: source rows, mapping, and published evidence."""
    return hashlib.sha256(
        json.dumps(parts, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _event_rows(
    feed: int,
    plays: Sequence[dict[str, Any]],
    sides: Mapping[int, str],
    mapping: Mapping[int, int],
) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    events: list[tuple[Any, ...]] = []
    people: list[tuple[Any, ...]] = []
    for sequence, play in enumerate(plays, 1):
        kind = event_type(play)
        events.append(
            (
                feed,
                sequence,
                play["period"],
                play["clock"],
                play["clock_seconds"],
                sides.get(play["team_id"], "game"),
                kind,
                event_points(play),
                play["home_score"],
                play["away_score"],
                play["text"],
                play["sequence"],
                play["play_id"],
                play["type_id"],
                play["type_text"],
                play["scoring_play"],
                play["score_value"],
                play["shooting_play"],
                play["points_attempted"],
                play["coord_x"],
                play["coord_y"],
                play["wallclock"],
            )
        )
        assigned = roles(play, kind)
        for slot in (1, 2, 3):
            actor = play[f"athlete_{slot}_id"]
            if actor is not None:
                role = assigned[slot - 1] if slot <= len(assigned) else "other"
                people.append((feed, sequence, slot, role, str(actor), mapping.get(actor)))
    return events, people


def load_season(
    bind: Connection, container: str, year: int, archive: str, cache: HtmlCache
) -> dict[str, Any]:
    """Load one season inside the caller's transaction and report what it did."""
    games, missing, documented = match_games(bind, container, year, cache)
    rosters, maps = player_maps(bind, container, year, games)
    existing = {
        (row.game_id, row.content_hash): (row.id, row.is_current)
        for row in bind.execute(
            text("""
        SELECT f.game_id,f.content_hash,f.id,f.is_current FROM stats.play_by_play_feeds f
        JOIN core.games g ON g.id=f.game_id JOIN core.seasons s ON s.id=g.season_id
        WHERE f.provider=:provider AND f.adapter_version=:version AND s.season_year=:year"""),
            {"provider": PROVIDER, "version": ADAPTER, "year": year},
        )
    }
    driver = bind.connection.driver_connection
    if driver is None:
        raise RuntimeError("The load connection is closed")
    counts: Counter[str] = Counter({"added": 0, "unchanged": 0, "reactivated": 0})
    statuses: Counter[str] = Counter()
    seen: set[int] = set()
    # One source game at a time, so memory holds one game's rows and not the season's.
    query = f"""SELECT json_build_array(g.game_id, json_agg(row_to_json(p) ORDER BY p.sequence))
              FROM public.games g JOIN public.plays p USING(game_id)
              WHERE g.season={int(year)} GROUP BY g.game_id ORDER BY g.game_id"""
    with driver.cursor() as cursor:
        for gid, plays in source_rows(container, query):
            if gid not in games:
                continue
            game, source = games[gid]
            if gid in seen or len(plays) != source["play_count"]:
                raise ValueError(f"{game['bref']}: the source play count is inconsistent")
            seen.add(gid)
            outcome, check = _load_game(
                bind,
                cursor,
                game,
                source,
                plays,
                rosters[game["id"]],
                maps[gid],
                existing,
                archive,
                cache,
            )
            counts[outcome] += 1
            if check is not None:
                counts["events"] += len(plays)
                statuses[check.status] += 1
    if seen != games.keys():
        absent = sorted(games[gid][0]["bref"] for gid in games.keys() - seen)
        raise ValueError(f"{year}: the source has no plays for {absent}")
    return {
        **counts,
        "added_by_status": dict(statuses),
        "missing_source_games": missing,
        "documented_exceptions": documented,
    }


def _load_game(
    bind: Connection,
    cursor: Any,
    game: Any,
    source: Any,
    plays: list[dict[str, Any]],
    roster: Sequence[Any],
    mapping: Mapping[int, int],
    existing: Mapping[tuple[int, str], tuple[int, bool]],
    archive: str,
    cache: HtmlCache,
) -> tuple[str, Reconciliation | None]:
    published = {
        r["player_id"]: r["plus_minus"]
        for r in roster
        if r["participation"] == "played" and r["plus_minus"] is not None
    }
    identities = {r["bref"]: r["player_id"] for r in roster}
    box = cache.get(box_score_url(game["bref"]))
    if box is None:
        raise ValueError(f"{game['bref']}: its published box score is not cached")
    used = {play[f"athlete_{slot}_id"] for play in plays for slot in (1, 2, 3)}
    digest = _content_hash(
        (game["home_tid"], game["away_tid"]),
        source,
        plays,
        sorted((athlete, player) for athlete, player in mapping.items() if athlete in used),
        sorted(published.items()),
        sorted(identities.items()),
        hashlib.sha256(box.encode()).hexdigest(),
    )
    previous = existing.get((game["id"], digest))
    if previous and previous[1]:
        return "unchanged", None
    bind.execute(
        text(
            "UPDATE stats.play_by_play_feeds SET is_current=false "
            "WHERE game_id=:game AND is_current"
        ),
        {"game": game["id"]},
    )
    if previous:
        bind.execute(
            text("UPDATE stats.play_by_play_feeds SET is_current=true WHERE id=:id"),
            {"id": previous[0]},
        )
        return "reactivated", None

    teams = {source["home_team_id"]: game["home"], source["away_team_id"]: game["away"]}
    sides = {source["home_team_id"]: "home", source["away_team_id"]: "visitor"}
    ordered = chronological(plays)
    check = reconcile(
        ordered,
        periods=source["periods"],
        teams=teams,
        home_team=source["home_team_id"],
        scores=(game["hp"], game["ap"]),
        actors=mapping,
        minutes={
            key: {identities[player] for player in players if player in identities}
            for key, players in period_players(box).items()
        },
        published=published,
    )
    cursor.execute(
        """INSERT INTO stats.play_by_play_feeds
        (game_id,provider,external_game_id,content_hash,adapter_version,source_archive,
         source_feed_label,source_fill,event_count,period_count,home_event_points,
         visitor_event_points,final_score_seen,periods_valid,reconciliation_status,
         contradictions,plus_minus_compared,plus_minus_exact,is_current)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,true) RETURNING id""",
        (
            game["id"],
            PROVIDER,
            str(source["game_id"]),
            digest,
            ADAPTER,
            archive,
            source["pbp_source"],
            source["nba_stats_fill"],
            len(plays),
            source["periods"],
            *check.points,
            check.final_score_seen,
            check.periods_valid,
            check.status,
            ",".join(sorted(check.contradictions)) or None,
            check.compared,
            check.exact,
        ),
    )
    feed = cursor.fetchone()[0]
    events, people = _event_rows(feed, ordered, sides, mapping)
    _copy(cursor, "events", EVENT_COLUMNS, events)
    _copy(
        cursor,
        "participants",
        "feed_id,sequence,ordinal,role,external_actor_id,player_id",
        people,
    )
    _copy(
        cursor,
        "period_lineups",
        "feed_id,period,team_season_id,player_id",
        [
            (feed, period, game["home_tid"] if team == game["home"] else game["away_tid"], player)
            for (period, team), players in sorted(check.starters.items())
            for player in sorted(players)
        ],
    )
    return "added", check
