# Cross-track handoffs

Changes that cross from one track to the other. The `data` track owns scraping,
schema, migrations, features, and ML; the `app` track owns the API and the web
frontend and only reads the database. `scripts/validate_tasks.py` checks this
file.

A card declares what it changes for the other track in its `# Cross-track impact`
section before it moves to `tasks/review/`. When that section is not `- None.`:

- **additive** — the other track can adopt the change when it chooses: a new
  column, table, or endpoint. The producing card creates a handoff card in the
  consumer track's `tasks/planning/` and records an entry under Open pointing at
  it. When `git-control` closes the handoff card, its entry moves to Log.
- **breaking** — the other track stops working until it adapts. That is `shared`
  work: the change ships in a `shared` card, which blocks both tracks, and its
  entry goes straight to Log, with target `none` or the card that adapts.

One entry per line, nothing else under the two sections:

```text
- YYYY-MM-DD | <SOURCE-ID> (<track>) -> <TARGET-ID> (<track>) | additive | <summary>
- YYYY-MM-DD | <SOURCE-ID> (shared) -> none | breaking | <summary>
```

Open holds only additive entries whose target card is not in `tasks/done/`.
Breaking entries appear only in Log. Every id must be a real card, written with
that card's own track.

## Open

- 2026-10-23 | F8-002 (data) -> F6-020 (app) | additive | New core.games, stats.team_game_totals, stats.player_game_totals (revision 0009) for the games and box-score routes
- 2026-11-08 | F8-014 (data) -> F6-020 (app) | additive | core.games gains scheduled and postponed rows for 2027, and core.seasons gains 2027 with 30 team-seasons and no player-seasons
- 2026-11-08 | F8-010 (data) -> F6-021 (app) | additive | New ml.model_versions and ml.predictions (revision 0012) for the game prediction route

## Log

- 2027-01-01 | F8-046 (shared) -> none | breaking | core.players.basketball_reference_player_id is NOT NULL (revision 0014), so player queries no longer filter it and fixtures must set it; the API answers 503 until nba is upgraded; new stats.play_by_play_* tables, which no route reads
- 2026-11-14 | F8-023 (shared) -> none | breaking | /players and /teams order names by ICU root collation (und-x-icu) instead of glibc en_US; page contents change, fields and routes do not; /health/ready answers 503 "Database schema not ready" when that collation is absent
