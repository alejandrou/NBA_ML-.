# Player Metrics

Generated player-season metrics: what each one is, who is ranked, and what the
numbers do not say. The code is `src/nba_data/features/`; this document is the
definition in words.

**Status.** `player-season-metrics-v1` is computed and reported offline. Nothing
is stored or served yet (`F8-030`, `F8-031`, `F6-023`).

```bash
uv run nba-data features report-player-metrics --season 2026 \
  [--season-type regular|postseason] --output <dir>
```

The command opens a read-only transaction and writes
`player-metrics-<season>-<type>.json`. The same rows always give the same bytes.
It accepts an identical existing report, refuses to replace a different one, and
exits non-zero when the season has no rows.

## Source and arithmetic

- Each metric reads the official **aggregate** row of its family
  (`stats.player_season_*`, `stats.player_postseason_*`). For a traded player
  that is the published multi-team row; team stints are never summed.
- Regular season and postseason are computed apart.
- `Decimal` throughout. Values have four decimals, rounded half to even.
- **Units are the source's.** Shooting percentages and shot shares are fractions
  (`0.615`). The `advanced` rate columns (`usg_pct`, `ast_pct`, `tov_pct`,
  `stl_pct`, `blk_pct`, `orb_pct`, `drb_pct`) and the court shares (`pct_pg` to
  `pct_c`) are 0-100 (`28.0`).

## The 37 metrics

`dictionary.py` holds the label, the one-sentence description, the unit, the
direction, and the input columns of each.

| Category | Metrics |
|---|---|
| scoring | `pts75`, `ts`, `rts`, `rim_fg`, `rim_rate` (style), `ftr` |
| shooting | `fg3`, `fg3a75`, `fg3r` (style), `corner3` (style), `ft` |
| creation | `sce75`, `load`, `ast`, `unast`, `tov` (lower is better) |
| defense | `stl`, `dbpm`, `dws48`, `drtg` (lower is better) |
| interior | `blk`, `drb`, `orb` |
| impact | `bpm`, `ws48`, `vorp`, `onoff` |
| box | `pg_pts`, `pg_trb`, `pg_ast`, `pg_stl`, `pg_blk`, `pg_tov` (lower is better), `pg_mpg`, `pg_fg`, `pg_fg3`, `pg_ft` |

`pg_fg`, `pg_fg3`, and `pg_ft` are the raw percentages (FG%, 3P%, FT%), not makes
per game. Most metrics are a published column as it is. The computed ones:

| Metric | Formula |
|---|---|
| `pts75`, `fg3a75` | 0.75 × the published per-100-possessions value |
| `rts` | TS% − league TS%, league TS% = Σpts / (2 × (Σfga + 0.44 × Σfta)) |
| `fg3`, `ft` | (makes + K × league rate) / (attempts + K) |
| `rim_fg` | the same, with rim attempts = `fga × pct_fga_0_3` and rim makes = rim attempts × `fg_pct_0_3` |
| `sce75` | 0.75 × (2P × (1 − assisted share) + 3P × (1 − assisted share) + AST), per 100 possessions |
| `load` | (USG% + AST%) / 2 |
| `unast` | 1 − assisted makes / makes |
| `dws48` | defensive win shares × 48 / minutes |

- **League rates** sum every aggregate row of that season and season type,
  qualified or not. A row with a blank column a rate needs is left out of both
  sides, and the report counts it. None is, in any loaded season.
- **Shrinkage** pulls a small sample toward the league rate: K is 100 attempts
  for threes, 50 for free throws, 50 at the rim. These values are provisional;
  `F8-027` confirms or replaces them before anything is stored.
- **Rim attempts are estimates**, from a share published to three places. They
  are not whole numbers and are not rounded to any.

## Null is never zero

A value that cannot be computed is null, with one reason:

| Reason | When |
|---|---|
| `missing_input` | a column the formula needs is blank, or its family has no row |
| `zero_denominator` | the formula would divide by zero |
| `no_attempts` | a shrunk rate (`fg3`, `ft`, `rim_fg`) with no attempts; the league rate is not shown as if it were his |

**A blank that is not missing.** Basketball Reference leaves the assisted share
of zero makes blank. In all 27 seasons and both season types the blanks fall
exactly where the makes are zero. Zero makes are a published zero, so none was
assisted, and `sce75` and `unast` are computed without the share. Treating the
blank as missing would have removed 72 of the 312 qualified players of 1999-2000,
59 of them bigs, from both metrics.

**A published percentage of no attempts** (`pg_fg3`, `pg_ft`, `corner3`) is blank
at the source and reads `missing_input`, because those metrics copy the column.

## Who is ranked

- **Regular season:** minutes ≥ `round(500 × G / 82)`. `G` is the most games in
  any row that season, **at most 82**: 500 minutes in a full season, 402 in
  2011-12, and fewer while a season is in progress. The cap exists because a
  traded player can appear in up to 85 games, which would otherwise raise the bar
  for everyone in 11 of the 27 seasons.
- **Postseason:** minutes ≥ 100.
- Unqualified players have values and no ranks.

**Position estimate**, 1 (point guard) to 5 (center): the average position
weighted by the share of minutes at each (`court_share`). When any share is blank
or they sum to zero, the average of the listed positions (`listed_position`; `SG-PG`
is 1.5). Otherwise null, and the player is ranked in the league cohort only.

| Group | Estimate |
|---|---|
| `guard` | below 2.4 |
| `wing` | 2.4 to below 3.6 |
| `big` | 3.6 and above |

The estimate has four decimals, and the group is decided on that figure. Two
decimals are not enough to store it: 2.3960 is a guard, and would read 2.40.

**Cohorts:** `league` (every qualified player), `guards`, `wings`, `bigs`.

## Percentile and rank

- Percentile = `100 × (worse + 0.5 × tied) / n`, where `tied` counts the player.
  Two decimals.
- Rank = 1 + the number strictly better. Ties share a rank.
- `n` is the cohort's qualified players **who have a value** for that metric. It
  travels with every rank as `cohort_n`. Under 20, the metric gets no ranks there.
- For a lower-is-better metric, a low value gets a high percentile.
- A style metric (`rim_rate`, `fg3r`, `corner3`) is ranked by its value. A high
  percentile means "does this a lot", not "is good".

## What these metrics do not measure

- **No overall score.** One number would be a ranking nobody has validated.
- **Defense is thin.** `dbpm`, `dws48`, and `drtg` are box-score estimates, and
  `drtg` and `dws48` mostly reflect the team. Rim protection needs lineups
  (`F8-040`).
- **`onoff` is raw**: not adjusted for teammates, opponents, or sample size.
- **Percentiles compare within one season.** They do not compare eras.
- **Groups come from thresholds we chose**, not from a published standard.
- The metrics describe a finished or current season. They are not pre-game
  features and must not be fed to the predictor: a season row includes the games
  being predicted.

## Changing a definition

Any change to a formula, constant, cohort, qualification, or percentile rule
mints a new `PLAYER_METRICS_DEFINITION_VERSION`. Until `F8-031` stores the first
row, `v1` may still be edited.
