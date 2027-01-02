# Player Metrics

Generated player-season metrics, roles, and category scores: what each one is, who
is ranked, and what the numbers do not say. The code is `src/nba_data/features/`;
this document is the definition in words.

**Status.** `player-season-metrics-v1` and `player-roles-v1` are computed and
reported offline. Nothing is stored or served yet (`F8-030`, `F8-031`, `F6-023`).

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
direction, the input columns, and the category weight of each.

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
- **Shrinkage** pulls a small sample toward the league rate: K is 300 attempts
  for threes, 50 for free throws, 100 at the rim. "How the shrinkage constants
  were chosen", below, has the evidence.
- **Rim attempts are estimates**, from a share published to three places. They
  are not whole numbers and are not rounded to any.

## How the shrinkage constants were chosen

K is the number of league-average attempts added to a player's own. The first
values came from Spreadsheet Sports (100, 50, 50), which gives no reason for them.
On 2027-01-01 they were measured against 27 loaded regular seasons, under a rule
fixed before any result was seen:

- **Question:** which K, applied to a player's season, best predicts his raw rate
  the next season? Candidates: 0, 10, 25, 50, 75, 100, 150, 200, 300, 400, 600.
- **Pairs:** every player with attempts in both seasons. The league rate is the
  first season's. The loss is the squared error weighted by the second season's
  attempts.
- **Choice:** the lowest loss on pairs starting in 2000 to 2022, the smaller K on a
  tie. It replaces the site's constant only if its loss on the held-out pairs,
  starting in 2023 to 2025, is below 99 % of the site constant's.

| Rate | Pairs, fit / held-out | Site K | Best K in the fit | Held-out loss, site → best | Ratio | K used |
|---|---|---|---|---|---|---|
| `fg3` | 7481 / 1281 | 100 | 300 | 0.001820 → 0.001719 | 94.4 % | **300** |
| `ft` | 8547 / 1299 | 50 | 25 | 0.003299 → 0.003284 | 99.6 % | **50** |
| `rim_fg` | 8661 / 1321 | 50 | 100 | 0.003448 → 0.003339 | 96.9 % | **100** |

- No shrinkage at all is far worse than the K used: it raises the held-out loss
  by 106 % for threes, 71 % for free throws, and 86 % at the rim.
- **The pull is strong for everyone, not only for small samples.** For the median
  qualified player of 2025-26, his own shots carry about 41 % of `fg3`, 69 % of
  `ft`, and 50 % of `rim_fg`; the league rate carries the rest. In the postseason
  they carry about 11 %, 31 %, and 15 %, so an adjusted postseason rate is mostly
  the league's. It estimates his level, not what he shot: that is `pg_fg3` and
  `pg_ft`.
- **By decade** of the first season (2000s, 2010s, 2020s), the lowest loss is at
  300, 300, 400 for threes; 25, 25, 50 for free throws; 100 in all three at the
  rim. The 2020s include the held-out pairs. One constant per rate is kept for
  every era and position.
- Only players who returned for a next season are measured, and only regular
  seasons. The postseason uses the same constants.
- The league's drift from one season to the next is not corrected.

```bash
uv run nba-data features evaluate-shrinkage --output <dir>
```

It reads in a read-only transaction and writes `shrinkage-evaluation.json`, with
the loss of every candidate. It stops if any season from 2000 to 2026 has no rows,
or gives no pairs for a rate. Its output does not depend on the constants in use.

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

## Category scores

A score is the weighted mean of a player's percentiles over the metrics of one
category. It has two decimals and is computed for the league cohort and for his
group's.

| Category | Weights |
|---|---|
| scoring | `pts75` 2, `rts` 2, `rim_fg` 0.75, `ftr` 0.75 |
| shooting | `fg3` 2, `fg3a75` 1.5, `ft` 1 |
| creation | `sce75` 2, `ast` 1.5, `load` 1, `unast` 0.5, `tov` 0.5 |
| defense | `stl` 1.5, `dbpm` 1.5, `dws48` 1, `drtg` 0.5 |
| interior | `drb` 1.5, `blk` 1, `orb` 1 |
| impact | `bpm` 2, `ws48` 1.5, `onoff` 1 |

- The style metrics, `ts`, `vorp`, and the whole `box` category weigh nothing.
- A metric without a percentile is left out, and its weight with it. When the
  metrics present hold less than half of the category's weight, the score is null.
- The number of metrics used travels with the score. If only 19 guards have an
  on-off value, even those 19 get no on-off percentile in the guards cohort.
  Their league scores can still use it.

The JSON report counts scored and null results separately for each cohort.
It sorts the available scores and reports the minimum, maximum, and nearest-rank
quartiles. With 20 scores, `p50` is the tenth lowest. All five values are null
when nobody has a score.

**How to read a score:**

- **It is not a percentile.** It averages percentiles, so 80 does not mean "better
  than 80 %". Few players are near the top in every metric, so scores bunch toward
  the middle.
- **The weights are a judgement.** They were not fitted to any outcome.
- **A missing metric does not count against the player.** One who never attempted a
  three has no `fg3`; his shooting score rests on `fg3a75` and `ft`. The number of
  metrics used shows it: 2 instead of 3.
- A score inherits the limits of its metrics, below. Defense above all.

## Roles

Each qualified player can receive one offensive and one defensive role. The rules are
fixed thresholds, tried in order; the first that holds decides. Percentages are in
the source's units. "Position" is the estimate above, 3PAr is `fg3r`, and the rim
rate is `rim_rate`.

| # | Offensive role | Rule |
|---|---|---|
| 1 | `primary_creator` | AST% ≥ 28 and USG% ≥ 20 |
| 2 | `go_to_scorer` | USG% ≥ 28 |
| 3 | `secondary_handler` | AST% ≥ 18 and USG% ≥ 18 |
| 4 | `connector` | AST% ≥ 20 and USG% < 18 |
| 5 | `interior_scorer` | position ≥ 3.6, USG% ≥ 21, and 3PAr < .25 |
| 6 | `rim_runner` | rim rate ≥ .45 and 3PAr < .15 |
| 7 | `stretch_big` | position ≥ 4.0 and 3PAr ≥ .30 |
| 8 | `spot_up_shooter` | 3PAr ≥ .45 and at least 80 % of made threes assisted |
| 9 | `slasher` | position < 3.6, rim rate ≥ .30, and USG% ≥ 18 |
| 10 | `play_finisher` | everyone else |

| # | Defensive role | Rule |
|---|---|---|
| 1 | `rim_protector` | BLK% ≥ 4.5 |
| 2 | `rebounder` | position ≥ 3.6 and DRB% ≥ 24 |
| 3 | `versatile_defender` | STL% ≥ 1.5, BLK% ≥ 1.8, and DBPM ≥ 0.5 |
| 4 | `ball_hawk` | STL% ≥ 2.3 |
| 5 | `rebounder` | position ≥ 2.4 and DRB% ≥ 22 |
| 6 | `big_helper` | position ≥ 3.6 |
| 7 | `perimeter_helper` | everyone else |

- `rebounder` appears twice on purpose: the second rule admits wings.
- **Blanks.** A rule with a blank input does not hold. Without USG% or AST% there is
  no offensive role; without STL%, BLK%, or DRB%, no defensive one. Any other
  blank only skips the rules that need it, so a player with no position estimate can
  end up in "everyone else".
- **In the 27 loaded seasons** every qualified player has both roles. The only blank
  is the assisted share of players who made no three.
- Unqualified players have no role.

**How to read a role:**

- **It describes a statistical profile, not a coach's assignment.** Nobody observed
  who he guarded or which plays were drawn for him.
- **A threshold is a hard edge.** USG% 27.9 and 28.0 can be two roles. Of the
  players qualified in two seasons in a row, 59 % to 71 % keep their offensive role
  and 68 % to 79 % their defensive one, depending on the year.
- **The thresholds do not move with the era.** `spot_up_shooter` has 48 of 350
  players in 2015-16 and 104 of 379 in 2025-26; `interior_scorer` goes from 27 to 6.
  The league changed, not the rule.
- **`play_finisher` is what is left over,** not a skill. It includes scorers with a
  USG% of 20 to 27 who take neither many threes nor many shots at the rim.
- **`rim_protector` sees blocks only.** The lineup-based criterion waits for `F8-040`.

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

Any change to a formula, constant, cohort, qualification, percentile rule, or
category weight mints a new `PLAYER_METRICS_DEFINITION_VERSION`. A change to a role
rule mints a new `PLAYER_ROLES_DEFINITION_VERSION`. Until `F8-031` stores the first
row, both `v1` may still be edited.
