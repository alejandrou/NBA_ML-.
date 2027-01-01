# NBA game predictor — research and technical plan

**Status: proposal, pending owner validation.** This is the plan agreed in
research on 2026-09-12, brought into the repository by planning (see `F8-001`,
`F8-002`). Nothing in it is implemented. Where it states a fact about the
database, the fact is dated; code and tests win over this document.

## 1. Conclusion and current state of the database

**The current database is a good player history, but it is not yet ready to
train a reliable game predictor.** It is extended without changing its
structure: games, schedule, and per-game statistics first; players and
play-by-play after.

The product is a regular-season matchup query between current teams: pick a
game — OKC against Chicago, say — and get both teams' win probabilities,
accounting for home court, rest, and whatever information is available at query
time. The interface does not need a full calendar, but the schedule is stored to
compute that context.

### What the database holds

Read-only inspection of the local `nba_postgres` container, database `nba`, on
2026-09-12:

| Item | Result |
|---|---:|
| Applied migration | `0008_drop_raw_schema` (then the head in `alembic/versions/`) |
| Seasons | 26: 1999–2000 to 2024–25 |
| Players | 2,551 |
| Team identities by code/era | 37 |
| Team-seasons | 775 |
| Player-seasons | 12,676 |
| Player-team-season links | 14,344 |
| Regular-season player totals rows | 12,667 |
| Individual games, schedules, game events | no tables exist |

The 37 teams include historical codes; they are not 37 current teams. The nine
player-seasons without regular-season totals match the documented
postseason-only cases. The `*_pbp` tables hold **season summaries** (fouls,
turnovers, plus-minus), not the sequence of plays in each game.

These counts describe the inspected local target on that date. They do not
certify every stored statistic, and the F4E-031 rebuild (applied 2026-09-05) is
already reflected in them. Since 2026-10-24 `nba` also holds season 2025-26
(F8-003): 27 seasons, 2,654 players, 805 team-seasons, 13,258 player-seasons,
15,005 player-team-season links, and 13,249 regular-season player totals rows.
The same day the owner applied `0009_games_and_box_scores`, the head: `nba`
now has the empty `core.games`, `stats.team_game_totals`, and
`stats.player_game_totals` tables.

### What ML is missing

A training row is one game and answers two questions: what did we know
**before** it was played, and who won **after**. End-of-season averages cannot
reconstruct the first question; using them to predict games of that same season
leaks future information.

The history also ends in 2024–25. Before predicting for current teams, recent
games and rosters must be loaded, and a season roster alone does not say who
belonged to a team on a given date.

## 2. Approach

### Team probabilities first, players later

Compare a sequence of models on exactly the same games:

| Model | Information | Role |
|---|---|---|
| Elementary baseline | Historical home win rate | Prove we add anything |
| Elo | Prior results, home court, strength over time | Cheap, competitive reference |
| Regularized logistic regression | Elo, recent form, efficiency, rest | First main candidate |
| Gradient boosting | Same variables and their interactions | Test whether complexity pays |
| Player extension | Expected rotation and individual performance | Adapt to roster changes |
| Play-by-play extension | Adjusted impact, lineups, possessions | Measure further gains |

The first comparison uses scikit-learn, including
`HistGradientBoostingClassifier`, on local CPU. No neural networks or
possession-level simulation at first. This does not presume logistic regression
wins: it fixes a reproducible, cheap comparison before adding complexity. **The
decision is experimental:** keep the model with the best probabilities on later
seasons at the lowest justifiable maintenance cost.

References, not targets: ESPN BPI (team strength plus home, rest, travel);
FiveThirtyEight's forecast archive; NBA Forecast Lab (Elo vs logistic vs XGBoost
with temporal splits, a self-reported ~68.9% in 2025–26, not reproduced here);
Migliorati 2021 and Rios et al. 2025, whose differing data and evaluation do not
yield an algorithm ranking.

- https://www.espn.com/nba/story/_/id/13984129/what-espn-nba-basketball-power-index
- https://github.com/fivethirtyeight/data/blob/master/nba-forecasts/README.md
- https://github.com/seungminnam/nba-forecast-lab
- https://arxiv.org/html/2111.09695v1 · https://arxiv.org/pdf/2512.08591

### Initial variables

Home-minus-away differences in:

- pre-game Elo;
- offensive, defensive, and net efficiency;
- pace and point margin;
- shooting efficiency, turnovers, offensive rebounding, free-throw rate;
- last 5, 10, and 20 games plus the season-to-date aggregate;
- rest days, back-to-backs, games in the last seven days;
- amount of history available, so two games are distinguishable from forty.

Rates are computed from accumulated numerators and denominators, never by
averaging per-game percentages. Opponent-strength adjustment is an extension;
travel distance, time zones, and coaching continuity come after the basics are
proven.

### Feature definition `team-pregame-v1`

Implemented in `src/nba_data/ml/` (`F8-011`): `team_games.py` reads the games in
one `SELECT`, `elo.py` and `team_features.py` are pure Python with no numpy,
pandas, or scikit-learn. Any change to a formula, window, or constant below
bumps `FEATURE_DEFINITION_VERSION`.

- **History** is every `final` game of type `regular_season` or `cup_final`;
  **targets** are `regular_season` games only, never postponed ones. A
  scheduled game is stored with no competition type, and `F8-010` classifies it
  as regular season when it publishes a forecast. A team is its
  `core.teams.basketball_reference_team_id`, stable from 2014–15.
- **Cutoff.** Results-based features (Elo and every window) use only history
  dated on or before `target date − 2 days`, or an earlier explicit cutoff.
  Schedule features read every non-postponed game up to the day before the
  target, never results.
- **Elo** (FiveThirtyEight form): start 1500; K = 20; home advantage 100,
  zeroed only when `neutral_site` is true (`NULL` counts as home, and the build
  reports how many games it treated that way); margin multiplier
  `(|margin| + 3)^0.8 / (7.5 + 0.006 · elo_diff_winner)`, home advantage
  included in `elo_diff_winner`; between seasons a rating keeps 75 % and
  regresses 25 % to 1505, once. A code with no earlier game starts at 1500.
  Games update in `(game_date, game_id)` order; a game missing either score is
  skipped and counted.
- **Windows** of 5, 10, 20 games and season-to-date, reset each season. A short
  window uses the games it has; an empty one, or a zero denominator, gives
  `None`, never `0`. A game missing a counter a feature needs is skipped by that
  feature and counted in `skipped_games`. These counts cover all history
  passed to the build, not one target's games before its cutoff.
- **Formulas.** Possessions `fga + 0.44·fta − orb + tov`, averaged over both
  teams. Offensive, defensive, and net rating per 100 possessions; pace is
  possessions per 48 minutes, a game lasting `seconds_played / 5 / 60` minutes;
  margin is points minus opponent points per game. Four factors: eFG%
  `(fg + 0.5·fg3) / fga`, TOV% `tov / (fga + 0.44·fta + tov)`, ORB%
  `orb / (orb + opp drb)`, FT rate `ft / fga`.
- **Schedule.** Rest days `(target − previous game) − 1`, capped at 7, `None`
  for a team's first game of the season; back-to-back when the previous game
  was the day before; games in the seven days before the target.
- **Row.** Per target game: `elo_home`, `elo_away`, `elo_diff`, `is_neutral`,
  `games_in_season_before_home/_away`, and `home − away` differences of rest,
  back-to-back, seven-day count, and each of the nine results features over
  each window (45 values). A difference with either side `None` is `None`. The
  row carries no result of the target game.
- **Known limitation.** The 7 source-error games F8-006 quarantined are absent
  from `core.games` (the loader has accepted them since 2027-01-01, but they are not loaded). For both teams of each one, rest before the next game can
  be overestimated (up to the cap) and a back-to-back hidden, seven-day counts
  understated while it is in the window, and Elo skips it, which shifts later
  ratings.

### Individual statistics

Do not invent another PER — the database already stores it and other advanced
metrics. Evaluate offensive and defensive performance separately, expected
minutes and rotation continuity, shooting volume and efficiency, creation,
turnovers, rebounding, and the age and sample size of the information. Team
aggregation is weighted by **expected minutes**, not a flat mean over the
roster. A versioned 0–100 rating may be added for presentation; **it is not a
win probability.** NBA 2K ratings are inspiration for multi-attribute player
profiles only, not model input.

### The notebook `internet_proyect_tocheck.ipynb`

Reusable ideas: pre-game Elo, ten-game rolling means, team vs individual model
comparison. Not transferable as is: it depends on Synergy Sports and an old
Colab environment, splits train/test randomly, reuses the test set to choose
between alternatives, favors binary accuracy over probability quality, and its
individual model aggregates players already known to have appeared in the game.
Its stored ~67% results are not reproduced and do not support its claim of a
universal 70% ceiling.

### Play-by-play: yes, for a specific purpose

Included, but **the first predictor does not wait for its full acquisition.**
Its value is lineup and stint performance, teammate- and opponent-adjusted
offensive and defensive impact (Fearnhead and Taylor, 2010,
https://arxiv.org/abs/1008.0705), possession and shot profiles, and rotation
differences. Sharing the floor does not prove one player guarded another;
matchup questions may need tracking data. Pair and lineup effects have small
samples and need regularization.

### Candidate sources

| Source | Proposed use | Limitation |
|---|---|---|
| NBA.com (stats / CDN endpoints, optionally via `nba_api`) | Schedule, results, box scores, events | Validate access and coverage; endpoints change; terms of use to confirm |
| `pbpstats` | Offline possession and lineup interpretation | Check compatibility with the acquired format |
| Basketball Reference | Continuity with the existing history; cross-check | Existing six-second floor; automated access is not implied by a public page |
| Third-party public archives | Could reduce historical acquisition | Require provenance, coverage, and clear terms |

`nba_api` documents `PlayByPlayV2` as deprecated in favor of `PlayByPlayV3`,
plus an adapter for the NBA CDN play-by-play JSON. Stathead and Basketball
Reference play-by-play are distinct products and access paths.

**Chosen on 2026-09-23 (ADR 0020, F8-001): Basketball Reference** — league
schedule (`/leagues/NBA_<year>_games[-<month>].html`), box score
(`/boxscores/<game_id>.html`), and play-by-play (`/boxscores/pbp/<game_id>.html`)
pages, through the existing client, cache, limits, and approval gate. Its player
and team ids are the ones `core` is keyed on, so no cross-provider mapping is
needed. NBA.com stayed a candidate for Stage 4 play-by-play, where `pbpstats`
compatibility matters, until Stage 4 chose its own reconstruction on 2026-10-18.

## 3. Proposed database extension

The layers stay: identities in `core`, sporting observations in `stats`, own
computations in `features`, models in `ml`. Original documents stay in the file
cache; the `raw` schema dropped by migration 0008 is not reintroduced.

### Games, schedule, and players

| Proposed table | Grain and content |
|---|---|
| `core.games` | One game: stable public id, season, competition type, home and away team-seasons, scheduled date, neutral site, status |
| `core.game_schedule_versions` | One schedule observation: game, scheduled date, status, source, observed-at |
| `core.game_source_ids` | Internal game ↔ provider id |
| `core.player_source_ids` | Internal player ↔ external ids |
| `core.team_season_source_ids` | Team mapping per provider and season, respecting existing historical codes |
| `core.roster_observations` | Observed player–team membership, observation date, validity when published |
| `stats.team_game_totals` | One row per game and team: points, minutes, basic box-score counters |
| `stats.player_game_totals` | One row per game and player: team, participation, starter, minutes, basic counters |

Rules:

- Home and away differ and both belong to the game's season.
- A valid final game has two team rows and a consistent result.
- A player who did not play is never confused with one who played and recorded
  zeros.
- Source ids are stored as text, keeping leading zeros.
- Ambiguous mappings are set aside for review, never resolved by name alone.
- Postponements change the current schedule version and keep earlier
  observations.
- NBA/Basketball Reference integration never redefines existing public
  identities and never infers `franchise_id`.

**Decided for the first revision (2026-10-18, `F8-002`):**

- Only `core.games`, `stats.team_game_totals`, and `stats.player_game_totals`
  are built. The `*_source_ids` tables wait for a second provider, because
  Basketball Reference ids are `core`'s own (ADR 0020).
  `core.game_schedule_versions` is not built: the in-progress season's
  schedule history is kept as versioned page snapshots (`F8-012`, ADR 0022),
  and `core.games` holds the current observation, with `postponed` as a third
  status (`F8-014`). `core.roster_observations` waits for Stage 4.
- The stable public game id is the Basketball Reference id
  (`<yyyymmdd>0<home code>`), stored as text.
- The final score is stored once, as `stats.team_game_totals.pts`. `core.games`
  holds identity, schedule, venue, attendance, and status.
- Player lines reference `core.players` and `core.team_seasons` directly.
  Inactive players get a line with no statistics.
- 2025–26 enters `core` through the existing team-season pages (`F8-003`), not
  from box scores. The season in progress is refreshed by hand, on the owner's
  instruction per run, through a gated, bounded command (`F8-013`); its team
  pages give identity only, without rosters or season statistics (`F8-014`).

### Play-by-play events

| Proposed table | Grain and content |
|---|---|
| `stats.play_by_play_feeds` | One version of a game feed: provider, external id, source archive, content hash, adapter version, reconciliation |
| `stats.play_by_play_events` | One event in that feed: original id and order, period, clock, type/subtype, team, score, description |
| `stats.play_by_play_participants` | Event participants and observed role: shooter, assister, rebounder, substitution |

The event key includes the feed version; **the clock is never a unique key.**
Original event codes are kept beside their normalized class, unknown events stay
recoverable, and unresolved actors keep their external id and are flagged. Each
source correction becomes a content-identified version; providers are never
mixed in one reconstruction.

**Decided 2026-11-06:** these tables, and `features.possessions`,
`features.lineup_stints`, and `features.lineup_stint_players` below, are built
only if the evaluation keeps play-by-play features (`F8-015`). The measurement
runs from the cached pages, so no migration comes before the result.

**Revised 2026-11-16 (owner):** play-by-play is a data product. The three
`stats.play_by_play_*` tables are built and loaded into `nba` for 2014–15 to
2025–26 whatever the evaluation finds, with period-start lineups and a
reconciliation status per game (`F8-046`, revision `0014`); only the
`features.*` tables stay conditional on it (`F8-015`).

### Derived data and models

| Proposed table | Content |
|---|---|
| `features.possessions` | Reconstructed possessions, offense, bounds, points, algorithm version |
| `features.lineup_stints` | Stable-lineup stretches, duration, score, reconstruction quality |
| `features.lineup_stint_players` | Players of each team in each stint |
| `features.team_game_snapshots` | Pre-game variables, cutoff instant, definition version |
| `features.player_impact_snapshots` | Estimated player impact, sample used, cutoff date |
| `ml.model_versions` | Local artifact, configuration, variables, training window, metrics |
| `ml.predictions` | Forecasts logged by local processes, with model, cutoff, and inputs |

An incomplete reconstruction is never filled with invented players; it is
excluded from metrics that need ten identified participants. Indexes cover
team+date, player+date, game+sequence, and game+cutoff; unique keys make every
load idempotent.

### Injuries: designed, deferred

No permanent `injured` boolean on `core.players`. A future availability
observation table links player and, when known, game: status, reason, source,
published/observed time. A missing player's effect is computed by redistributing
minutes, not by subtracting a fixed amount. Until then predictions are labeled
as not adjusted for confirmed absences.

## 4. Stages

### Stage 1 — prove acquisition is feasible (`F8-001`)

A pilot of 30 games spread across seasons and edge cases: overtime, simultaneous
substitutions, score reviews, incomplete data. The provider is Basketball
Reference (ADR 0020; the plan first proposed NBA.com). If the pilot does not
satisfy the requirements, large-scale acquisition stops and the failure is
documented. The procedure and results live in
`docs/validation/PER_GAME_ACQUISITION_PILOT.md`.

Measure identity coverage and resolution; final score vs box score vs events
reconciliation; requests, bytes, and wall time per game; offline compatibility
with `pbpstats`. Acquisition keeps the cache, provenance, per-provider limits,
and the existing explicit approval. Parsers and tests stay offline. Basketball
Reference keeps its six-second floor and stop-on-429.

**Result (2026-09-23): go for schedules, results, and box scores; play-by-play
stored and reconciled, but not yet usable for lineups.** 84 requests, no
failure and no 429, 6.1–6.3 s per page; 29 of 30 games reconcile across
schedule, box score, and play-by-play, and the 30th exposes a source error
(a line score with two quarters swapped). A game costs two requests (~12.6 s)
and ~107 KiB of cache. Box score headings, not schedule pages, tell regular
season from play-in, playoffs, and the NBA Cup final. Lineup changes between
periods are not logged, and `pbpstats` does not read these pages. Findings and
the Stage 2 cost (~14,440 box scores, ~25 h) are in the pilot record.

### Stage 2 — game dataset and first predictor (`F8-002` to `F8-006`, `F8-011`, `F8-016` to `F8-018`)

Acquire schedule, results, and box scores from 2014–15 to the last complete
season, plus the current season when relevant. Team model first; per-game
player statistics load in this stage to prepare the next. The training unit is
one game; the target is home win including overtime. Preseason, All-Star,
play-in, and playoffs are excluded; in-season tournament games that count as
regular season are included once. Evaluation reconstructs a forecast **24 hours
before tip-off**; interactive queries use the real query time and show their
lead time. Horizons are never mixed when reporting.

**Dataset result (F8-006, 2026-10-28).** All 14,442 selected games of 2014–15 to
2025–26 are cached: 14,422 fetched in 25.2 h with no 429. On a disposable copy of
`nba`, 14,435 load (28,870 team rows, 474,309 player rows, 39 players created)
and a rerun is fully unchanged. Seven games stay quarantined: their pages' player
minutes or turnovers do not sum to the team totals. F8-016 decides
`neutral_site` in the four seasons with a quarantine (17 neutral games).
**Loaded into `nba` (F8-018, 2026-10-31):** the same 14,435 games, 28,870 team
rows, 474,309 player rows, and 39 players created; 131 neutral games and no NULL
`neutral_site`; a rerun is fully unchanged and `validate offline-database`
passes. Since 2027-01-01 (F8-046) `nba` also holds the seven quarantined games and
497 games of 2026–27: 14,939 final games.
Record: `docs/validation/GAME_DATASET_ACQUISITION.md`.

### Stage 3 — temporal evaluation and selection (`WF-009`, `F8-007`)

- Last complete season: final test.
- Second-to-last: calibration and final selection.
- Earlier seasons: training and rolling temporal validation.

Compare three-season, five-season, and full-period training windows. Scaling,
imputation, and variable selection are fitted inside each training split. Every
variable uses only games finished before the cutoff. Retrospectively downloaded
history distinguishes reconstruction from final results vs strict replay of what
was published then; `fetched_at` is never presented as historical availability.

| Measure | Question |
|---|---|
| Log loss (primary) | Are the probabilities useful, penalizing confident errors? |
| Brier score | Overall probabilistic error |
| Calibration curve with sample sizes | Do ~70% games win ~70% of the time? |
| Accuracy | How many winners do we pick? |
| ROC-AUC | Do we order favorites sensibly? |

Calibration is fitted on data separate from training and kept only if it
improves later validation
(https://scikit-learn.org/stable/modules/calibration.html). Changes are compared
by metric differences with temporal-block intervals; indistinguishable results
keep the simpler model. The final test season is never used for selection.

**Protocol fixed before any result (2026-10-18, `F8-007`):** test = 2025–26,
calibration and selection = 2024–25, rolling validation folds 2019–20 to
2023–24; fixed hyperparameter grids and seed; a more complex model replaces a
simpler one only when the 95 % weekly block-bootstrap interval of its log-loss
difference lies below zero; Stage 5 goes ahead only if the selected model beats
the home-rate baseline on the test season. The features are `team-pregame-v1`
(`F8-011`): Elo, efficiencies, pace, margin, and four factors over 5, 10, 20
games and season-to-date, plus rest and schedule density.

**Result (2026-11-04, `F8-007`):** calibrated logistic regression, C = 0.01, last
five seasons, selected over Elo and boosting by that rule. Test log loss 0.6012
against the home-rate baseline's 0.6874, so Stage 5 goes ahead. Details in
`docs/ml/TEAM_PREDICTOR_EVALUATION.md`.

### Stage 4 — players and play-by-play (`F8-009`, `F8-041`, `F8-046`, `F8-015`)

Add pre-game rotation and individual variables first, then play-by-play:
possessions, team profiles, regularized impact. Compare team → team + players →
team + players + possessions on the same games; if play-by-play coverage shrinks
the sample, also report the basic model on that sample. Millions of events do
not change that the target has one result per game; possessions are never
counted as independent wins.

**Fixed 2026-10-18, revised 2026-11-06 before any Stage 4 result:** players
first (`F8-009`, no new acquisition). Play-by-play (`F8-015`) is acquired if the
player features win by the Stage 3 rule. If they do not, `F8-019` takes a second
look, because `F8-009` measures box-score variables, not what play-by-play adds:
`team-quarter-pregame-v1` adds a blowout-free rating and a quarter-level
regularized impact built from the quarter boxes already cached, with no request
and no schema, and faces the same rule. Two no-gos close Stage 4. Two looks at
2025 raise the chance of a false go from about 2.5 % to about 5 %; that costs an
acquisition, not a wrong model, because `F8-015`'s own evaluation still decides
what stays.

Lineups come from our own period-start inference, with no NBA.com pilot in
Stage 4. A probe on 2026-11-06 recovered them offline: on the 20 pilot games in
scope, 178 of 178 period starts resolve to five players, and walking the game
reproduces 392 of 394 published plus-minus lines. The gate is therefore
reconciliation with published plus-minus, not resolving five names. Record:
`docs/validation/PER_GAME_ACQUISITION_PILOT.md`.

Order inside `F8-015`: reconstruction on the pilot → acquisition by season,
newest first, of only the seasons the selected window needs (with `last_5`,
2019–20 to 2025–26: about 8,300 pages and 14.5 hours; 2014–15 produces no
training row and is never acquired) → reconciliation of every acquired game →
lineup-free features, evaluated → regularized impact, evaluated → schema and
loader, only if features are kept. Each step faces the incumbent by the Stage 3
rule, with the incumbent's family, window, and regularization unchanged.

**Revised 2026-11-16 (owner):** acquisition and loading no longer wait on a go.
All seasons from 2014–15 to 2025–26 are acquired (about 14,440 pages, 25 hours),
newest first; reconstruction and reconciliation run on every game, and the
events go into `stats` with each game's reconciliation status.

**Revised 2026-11-29 (owner):** `F8-015` is split. The data part is `F8-041`
(acquisition gate) → `F8-042` (acquisition, one season per batch) → `F8-043`
(period-start lineups, event classes, reconciliation) → `F8-044` (revision
`0014`: `stats.play_by_play_feeds`, `_events`, `_participants`,
`_period_lineups`, with each game's reconciliation status) → `F8-045` (load into
`nba`, gate measured on every game). `F8-019` is deleted unrun: with
play-by-play loaded, `F8-015`'s evaluation covers it. `F8-015` keeps only the
model part, after `F8-009` fixes its incumbent (`team-player-pregame-v1` if
selected, otherwise `team-pregame-v1`).

**Revised 2027-01-01 (`F8-046`):** the data part is one card, and its events come
from a local ESPN archive instead of 14,400 requests (ADR 0020, second
amendment). The v5 rehearsal loaded 14,435 games and reconciled 12,907.
Across all published plus-minus lines, 5,423 of 306,773 failed (1.768 %), so
**the lineup gate passes** and impact features can proceed after the lineup-free
ones. From 2019–20 on, the span the `last_5` window needs, 0.98 % fail. The five
seasons before fail 2.83 % on their own. Results and conditions:
`docs/validation/PLAY_BY_PLAY_ARCHIVE.md`.

### Stage 5 — local query (`F6-020`, `F8-010`, `F6-021`, `F7-005`; current-season data in `F8-012` to `F8-014` and `F8-046`)

`GET /api/v1/games` (filter by date and teams) and
`GET /api/v1/games/{game_id}/prediction`: teams, scheduled start, complementary
probabilities, favorite, data date, model version, and whether player
availability is included. The API reads prepared data; it never scrapes,
trains, writes, or runs a model. Forecasts are computed by the `data` track
and stored in `ml.predictions` (decided 2026-10-18, `F8-010`): the served
forecast is exactly the logged one, its cutoff is fixed when written, and the
API needs no ML dependency. Missing required data yields an explicit
"forecast unavailable" with a reason — never a 50–50 stand-in. Data and model
reach the `app` track as handoffs (`F8-002` → `F6-020`, `F8-010` → `F6-021`)
recorded in `tasks/CROSS_TRACK.md`; `F7-005` puts both in the browser.

**Data path (`F8-010`).** `nba-data ml register-model <artifact dir> [--activate]`
records a verified artifact; `nba-data ml predict --from D --to D [--model NAME]`
writes one row per game in the window for the active or the named model. The
cutoff is `min(game_date − 2 days, latest complete date)`, and a date is complete
when no game on or before it is still `scheduled`.

- A game no longer `scheduled` gets `game_not_scheduled` only if the model has no
  row for it, so an issued forecast is never buried. A postponed game can still
  hold an `available` row, so the API checks `core.games.status` before serving.
- Either team lacking 5 prior games, or a blank statistic in its last five, gets
  `insufficient_history`; `inputs` records the complete count per team.
- `neutral_site` stays NULL in a season in progress, so publication compares each
  game's arena with the one most of the home team's games list, for targets and
  for Elo history alike, without writing to `core`.
- Schedule pages do not mark a coming playoff, play-in, or Cup final game. An
  unclassified game is forecast only on its home team's floor and within each
  team's 82 games. Anything else, or an unknown venue, gets no row and is named
  under `withheld` in the report. Neutral-floor regular-season games are withheld
  with them until something can tell them from the Cup final.
- A replacement model is prepared with `--model`, then switched with
  `nba-data ml activate NAME`, which refuses while it lacks an `available` forecast
  for a scheduled game the current model covers.

### Acceptance tests across stages

- Duplicates, postponements, and corrections never produce repeated games.
- Sums and scores reconcile, separating team statistics that belong to no
  player.
- Overtime, substitutions, and same-clock events are processed correctly.
- Changing any data after the cutoff never changes an earlier forecast.
- No minutes, participants, or results of the target game are pre-game inputs.
- Probabilities lie in `[0, 1]` and sum to one.
- The same model and data version reproduce the forecast.
- Models are compared on the same dates, games, and horizon.
- Migrations are tested only on disposable PostgreSQL; parsers and API are
  validated with offline fixtures.

## 5. Fixed decisions and limits

- **Goal:** win probabilities, not profit against betting odds.
- **First competition:** NBA regular season.
- **Use:** current teams and upcoming games picked by the user.
- **Execution:** local, favoring free sources.
- **First model:** Elo vs logistic regression vs gradient boosting.
- **Play-by-play:** included, after a pilot, with its predictive value measured.
- **Injuries:** designed, not yet implemented.
- **2K:** inspiration for profiles; its ratings are not model input.
- **Success:** better probabilities than the baselines under temporal
  evaluation, not a promised percentage.
- **Investment order:** recent per-game data → reliable evaluation → players →
  play-by-play → availability and refinements.

## 6. Workflow constraints (added in planning)

- Everything up to Stage 4 is `data` track work (ADR 0018); Stage 5 is `app`,
  except storing the forecasts (`F8-010`).
- A new runtime dependency (`nba_api`, `pbpstats`, `scikit-learn`) changes
  `pyproject.toml`/`uv.lock` and is therefore a `shared` card, which blocks both
  tracks. `httpx` is already a dependency, so a pilot can fetch without one.
  `scikit-learn>=1.5` was added by `WF-009` as a runtime dependency (not an
  extra) for `nba_data.ml` only; it brings `numpy`, `scipy`, `joblib`,
  `threadpoolctl`, `narwhals`, and `cloudpickle`, with no pandas, XGBoost,
  LightGBM, or matplotlib. `tests/unit/test_ml_dependency_boundary.py` keeps
  `nba_data.api` and the query repositories free of any ML import.
- The live-scraping approval gate (`--owner-approved`, approved manifests,
  acquisition guards) is a safety interlock. A second provider extends it; it
  never weakens or bypasses it. Every live run needs the owner's direct
  instruction.
- New migrations are applied to the persistent `nba` database only from merged
  `origin/main`, with the owner's approval.
