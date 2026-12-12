# DonkE Backend

DonkE runs practice games, online tables, seasonal story duels, and coaching for Kazhutha. The Rust engine decides legal moves and resolves each trick. FastAPI exposes the results to the [mobile web client](https://github.com/kishore-bot/DonkE-Frontend/blob/ui-dev/README.md). Start with practice to try the rules locally, or launch the online stack for multiplayer, accounts, and progression.

## Start a practice game

Install uv, Rust, and CPython 3.15. Python 3.14 is also supported.

```sh
uv sync --locked
uv run granian --interface asgi --host 127.0.0.1 --port 8000 app.main:app
```

In another terminal:

```sh
curl --fail-with-body http://127.0.0.1:8000/api/v1/practice \
  -H 'Content-Type: application/json' -d '{"seats":4}'
```

Use the returned `access_token` as a Bearer token for that practice session. Choose a card from `view.legal_moves` and submit it with `expected_version=view.version` and a new UUID in `request_id`. Reuse the same ID and payload after a lost response. Practice sessions live in one server process, expire after an hour by default, and reset on restart. A client resumes a session with `GET /api/v1/practice/{game_id}` and ends it with `DELETE` on the same path. Each client address may hold `DONKE_PRACTICE_SESSIONS_PER_CLIENT` unfinished matches. A match idle for `DONKE_PRACTICE_IDLE_RECLAIM_SECONDS` (120 by default) gives its slot to a new one, so players behind one carrier address are not locked out.

## Start the online stack

From the repository root, copy [.env.example](.env.example) to `.env.dev`. Set a URL-safe PostgreSQL password, a separate authentication secret of at least 32 bytes, and access and secret keys for local object storage. Run with Podman and a Compose provider, using WSL on Windows.

```sh
bash scripts/podman-dev.sh config
bash scripts/podman-dev.sh up
curl --fail http://127.0.0.1:8000/ready
curl --fail http://127.0.0.1:8000/api/v1/online/health
```

The launcher migrates PostgreSQL, prepares object storage, seeds a local season when the schedule permits, and starts the API and workers. The local media endpoint is on port 9000. Use `bash scripts/podman-dev.sh down` to stop services and retain volumes. For a seeded end-to-end demonstration, enable `DONKE_DEMO_MODE=true` on a dedicated demo database and run `bash scripts/podman-dev.sh smoke`. The smoke flow plays a WebSocket match, retries a move, reconnects, and checks the persisted replay.

| Configuration | Use |
| --- | --- |
| `DONKE_POSTGRES_DSN`, `DONKE_REDIS_DSN`, `DONKE_AUTH_SECRET` | Set all three for direct online execution. Leave all three unset for practice-only mode. Direct Python startup reads process variables and `.env`. |
| `DONKE_GOOGLE_CLIENT_ID` | Google sign-in. Use the same web client ID on the frontend. |
| `DONKE_STORAGE_PROVIDER`, `DONKE_SEASON_MEDIA_*`, `DONKE_GCP_PROJECT_ID` | Select `s3` (S3-compatible; Compose uses local RustFS), `gcs` (Google Cloud Storage via Application Default Credentials; the VM service account needs Storage Object Admin on the bucket and Service Account Token Creator on itself to sign URLs) or `none`, and configure browser-reachable signed media URLs. New backends implement `ObjectStore` in `app/core/storage.py`. |
| `DONKE_CORS_ALLOWED_ORIGINS` | Comma-separated web origins (such as `http://localhost:3000`) allowed to call the API and open match sockets from another site. Cookies are never shared cross-origin; players use bearer tokens. |
| `DONKE_AI_PROVIDER`, `DONKE_GEMINI_API_KEY` | Select Gemini or `none`. Engine scoring and curated fallbacks work without a provider key. |
| `DONKE_GEMINI_THINKING_LEVEL`, `DONKE_LOG_LEVEL` | How much Gemini reasons before text answers (`minimal`, `low`, `medium`, `high`; empty keeps the model default; voice and embeddings are unaffected), and the log level for the API and workers. |
| `DONKE_AI_TEXT_DAILY_TOKENS` | Optional estimated UTC-day generation budget. The gateway reserves before calling the provider, reconciles reported usage, and keeps reservations when usage is unknown. Voice and embedding usage have separate counters. |
| `DONKE_VOICE_CHAT_TURN_URLS`, `DONKE_VOICE_CHAT_TURN_SECRET` | Configure the WebRTC relay for players on different networks. The shared secret signs expiring player credentials. |

[Runtime settings](app/core/config.py) · [Service definitions](compose.yml) · [Relay configuration](compose.relay.yml)

## Architecture and source map

| Component | Responsibility |
| --- | --- |
| [Rust engine](engine/core/src/game.rs) and [Python bindings](engine/py) | Deal two to five seats, enforce the ace-of-spades opening and follow-suit rule, resolve Strikes and escapes, replay decisions, and score bot moves. |
| [FastAPI application](app/main.py) | Wire practice, identity, lobby, matches, progression, social, story, AI, and admin routes. Expose liveness at `/healthz` and storage readiness at `/ready`. |
| [Live match repository](app/modules/matches/repositories/game.lua) | Atomically validate ownership and version, append events, acknowledge commands, and schedule the next deadline in Redis. |
| [Game worker](app/workers/matchmaking.py) | Poll matchmaking, room starts, turn deadlines, and settlement independently. Online health reports heartbeat age and overdue turn lag. |
| [Settlement](app/modules/matches/services/settlement.py) | Store the replay, participant receipts, ratings, and rewards in one PostgreSQL transaction. A retry can repair the post-commit analysis handoff. |
| [Background jobs](app/workers/jobs.py) | Dispatch ranked analysis, expire sessions, exchange medals, and sweep orphaned media. Media cleanup compares one storage page at a time. |
| [AI gateway](app/modules/ai/services/gateway.py) | Apply call limits, token reservations, timeouts, and fallbacks. Rust supplies coaching evidence. Gemini can select or reword an answer and synthesize recorded commentary. |
| [Story](app/modules/story) and [progression](app/modules/progression) | Pin season and character choices at admission. An eligible first clear credits rewards once. Store equipment, season tiers, medals, and awakening progress. |

### Season finals

The `black-clover-s1` pack runs 28 days: 26 story chapters in three weekly acts, then a finals in the last five days. [The finals rules](app/modules/progression/helpers/finals.py) hold the numbers, and [the finals service](app/modules/progression/services/finals.py) applies them.

- **Qualify.** Clear every chapter and earn 150 online points at any time in the season. Only matches with at least two people add online points: 5 for playing, 3 for escaping, and 2 per Strike.
- **Play.** `POST /api/v1/rooms` with `"finals": true` opens a table for 2 to 4 qualified players with no bots. Each player is checked on create, on join, and again when the match starts. A table that fails the start check is closed.
- **Score.** A finals match scores `(players - place) / (players - 1)`. The Donkey, a seat a bot took over, and anyone still holding cards at the time limit score 0.
- **Title.** Closing the season awards it. A sole qualifier takes it unopposed. Otherwise it goes to the best average among those with at least five finals matches, then most first places, matches, and online points. Players level on all of these share it. If nobody has five matches, nobody gets it.

`GET /api/v1/seasons/{season_id}/finals` reports a player's progress and the standings. `GET /api/v1/seasons/champions` lists title holders.

[The seed check](scripts/check_story_seeds.py) estimates how often each chapter's deal can be won: `uv run python -m scripts.check_story_seeds black-clover-s1`.

### API and reconnect behavior

Browse [Swagger UI](http://127.0.0.1:8000/docs) locally. The versioned [OpenAPI contract](docs/api/openapi.json) describes HTTP operations and schemas. The [AsyncAPI contract](docs/api/asyncapi.json) describes socket commands, acknowledgments, snapshots, and events.

Connect to `/api/v1/games/{game_id}/ws` with a single-use browser ticket or a player Bearer header in a native client. On reconnect, send `after_sequence` with the last applied sequence to recover missed events and the seat's private snapshot. Player voice uses WebRTC. The API handles membership and signaling.

The socket waits on the match's event stream with a blocking read, so moves reach other players as soon as they are written. When a player's connection drops, their timed-out turns are still played for them, but for `DONKE_MATCH_AWAY_GRACE_SECONDS` (180 by default) they do not count toward a bot taking the seat. A locked phone can reconnect and keep its seat. The `turn_timed_out` event carries `away: true` for these turns.

### Operator workflows

- **Database migrations.** For an empty PostgreSQL database with pgvector available, run `uv run --locked alembic upgrade head`. Check drift with `uv run --locked alembic check`. Verify the schema and revision history before baselining an existing database.
- **Administration.** Create the first operator using `bash scripts/podman-dev.sh exec app python -m app.cli create-admin --username your-name --role admin`. Open `/admin/` to manage accounts, flags, season schedules, grants, and fair-play cases. A moderator reviews engine signals before taking action.
- **Season releases.** Prepare the pack and chapter objectives, review both caption locales, then upload and preview the rig and voice recordings. A published rig needs the named Idle, Strike, Victory, and Transform clips. Publish approved caption pairs before recordings. Verify signed playback, locale fallback, and a chapter clear from the player client.
- **Fair-play recovery.** Terminal failures are recorded by match UUID in `<redis_prefix>:ai:analysis:pending:failed`. Permanent replay errors go there immediately. Execution failures or expired claims stop after four attempts. Resolve the recorded cause, then run `python -m app.cli replay-analysis <match-uuid>` with the worker's settings.
- **Tool integration.** The [MCP server](app/modules/ai/mcp_server.py) exposes public rules and season tools. Private stdio replay reads require a player token and check ownership per request. The optional [A2A reviewer](app/services/localization_review.py) checks bilingual editorial drafts. Install with `uv sync --locked --extra a2a` and use the [editor CLI](scripts/review_cues.py) to submit batches or retrieve task results.
- **Announcer voice lines.** Table call-outs ship as files so they play instantly and cost nothing per match. Run `uv run python -m scripts.generate_announcer --out ../DonkE-Frontend/public/audio/announcer` with `DONKE_GEMINI_API_KEY` set to render the original lines in [the script](scripts/generate_announcer.py). Then convert them to Opus with ffmpeg, as the frontend README describes.

## Verification

```sh
uv sync --locked --extra a2a
uv run --locked --extra a2a pytest -q
uv run ruff check .
uv run --extra a2a pyright
cargo test --locked --manifest-path engine/Cargo.toml
uv run python -m scripts.export_openapi --check
uv run python -m scripts.export_asyncapi --check
uv run python -m scripts.evaluate --check
```

For integration tests, migrate a disposable PostgreSQL database and set `TEST_POSTGRES_DSN` and `TEST_REDIS_DSN` to isolated test stores. The [CI workflow](.github/workflows/ci.yml) verifies both Python versions, the native engine, contract drift, migrations, and the Podman smoke flow. Use Python 3.15 to regenerate the canonical HTTP contract.

<details>
<summary>Offline evaluation fixtures and results</summary>

<!-- scorecard:start -->
# Offline evaluation scorecard

Run `uv run python -m scripts.evaluate --check` to reproduce this report. The fixtures cover curated rules, deterministic native deals, commentary facts and seasonal progression. Run `uv run python -m scripts.evaluate --trace` for the public data from a seeded story duel.

| Evaluation | Passed | Total |
| --- | ---: | ---: |
| Coach source selection and abstention | 12 | 12 |
| Strike commentary facts | 1 | 1 |
| Native game completion and card conservation | 16 | 16 |
| Awakening and grace period | 6 | 6 |
| English and Japanese scene fallbacks | 6 | 6 |
| Seeded story trace | 3 | 3 |

## Coach source selection and abstention

| Fixture | Expected | Actual |
| --- | --- | --- |
| Which card opens the first trick? | opening | opening |
| Do we deal the whole deck? | opening | opening |
| Ace aano thudakkam? | opening | opening |
| Must I follow the led suit? | follow_suit | follow_suit |
| What is Vettu? | vettu | vettu |
| Vettiyal entha? | vettu | vettu |
| What happens to a clean trick? | clean | clean |
| How do I escape with an empty hand? | escape | escape |
| Avasanam aaranu kazhutha? | escape | escape |
| How many seconds does a turn take? | timeout | timeout |
| What is the capital of Norway? | no match | no match |
| Recommend an avocado recipe | no match | no match |

## Strike commentary facts

| Fixture | Expected | Actual |
| --- | --- | --- |
| en | vettu · 2, 4, 5 | vettu · 2, 4, 5 |

## Native game completion and card conservation

| Fixture | Expected | Actual |
| --- | --- | --- |
| 2 seats, seed 119 | finished | finished |
| 2 seats, seed 2026 | finished | finished |
| 2 seats, seed 8128 | finished | finished |
| 2 seats, seed 65537 | finished | finished |
| 3 seats, seed 119 | finished | finished |
| 3 seats, seed 2026 | finished | finished |
| 3 seats, seed 8128 | finished | finished |
| 3 seats, seed 65537 | finished | finished |
| 4 seats, seed 119 | finished | finished |
| 4 seats, seed 2026 | finished | finished |
| 4 seats, seed 8128 | finished | finished |
| 4 seats, seed 65537 | finished | finished |
| 5 seats, seed 119 | finished | finished |
| 5 seats, seed 2026 | finished | finished |
| 5 seats, seed 8128 | finished | finished |
| 5 seats, seed 65537 | finished | finished |

## Awakening and grace period

| Fixture | Expected | Actual |
| --- | --- | --- |
| No choice during season | ready | ready |
| Needs points during season | ready | ready |
| Needs points at close | blocked | blocked |
| Claim at close | ready | ready |
| Claim on last grace day | ready | ready |
| Claim at grace deadline | blocked | blocked |

## English and Japanese scene fallbacks

| Fixture | Expected | Actual |
| --- | --- | --- |
| strike · en | valid | valid |
| strike · ja | valid | valid |
| victory · en | valid | valid |
| victory · ja | valid | valid |
| transform · en | valid | valid |
| transform · ja | valid | valid |

## Seeded story trace

| Fixture | Expected | Actual |
| --- | --- | --- |
| First clear | escaped | escaped |
| Public Strike call | landed | landed |
| Recorded rival evidence | rival-first-choice | rival-first-choice |
<!-- scorecard:end -->

</details>
