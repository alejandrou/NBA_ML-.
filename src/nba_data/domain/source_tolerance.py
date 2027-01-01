"""How far a finished game's published numbers may disagree and still be loaded.

Basketball Reference makes small mistakes, and a slip of a second or a rebound does not
make a finished game unusable (owner decision, 2027-01-01). Within these limits the game
loads as published and the difference is reported as a warning. Beyond them it is still
refused, because a large gap is how a page with a missing player looks.
"""

from __future__ import annotations

from collections.abc import Sequence

# Team total against the sum of its players, for each counting stat.
MAX_STAT_DIFFERENCE = 2
# The same for minutes: two minutes of the 240 a team plays.
MAX_TEAM_SECONDS_DIFFERENCE = 120
# One team's final score, between two places that publish it.
MAX_SCORE_DIFFERENCE = 2

Score = tuple[int | None, int | None]


def scores_agree(scores: Sequence[Score]) -> bool:
    """Whether published finals are the same result: one winner, and close on both sides."""
    sides: tuple[list[int], list[int]] = ([], [])
    for first, second in scores:
        if first is None or second is None or first == second:
            return False
        sides[0].append(first)
        sides[1].append(second)
    return len({a > b for a, b in zip(*sides, strict=True)}) == 1 and all(
        max(side) - min(side) <= MAX_SCORE_DIFFERENCE for side in sides
    )
