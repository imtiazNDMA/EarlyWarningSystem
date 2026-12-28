# CLAUDE.md

Guidance for working in this repository.

## System Layout

The application has one active stack:

- `backend/`: Python 3.12 FastAPI API, SQLAlchemy models, Alembic migrations and tests.
- `frontend/`: React 19, TypeScript, Vite, TanStack Query and MapLibre.
- `docker-compose.yml`: PostgreSQL, API and nginx-served frontend.
- `ai.md`: long-term product and architecture plan.

There is no root Python application. Run Python tooling from `backend/` and Node
tooling from `frontend/`.

## Commands

Full stack from the repository root:

```bash
docker compose up --build
docker compose down
docker compose exec api python -m ews.cycles.service
docker compose logs -f worker
```

Windows helpers provide the same flows: `start.bat`, `stop.bat`, `run-cycle.bat`.

Backend:

```bash
cd backend
uv sync
uv run pytest
uv run pytest tests/test_alerts_api.py::TestListAlerts::test_lists_newest_first
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run alembic upgrade head
uv run python -m ews.api.openapi
```

Frontend:

```bash
cd frontend
npm ci
npm test
npm run lint
npm run typecheck
npm run build
npm run generate:api
```

## Backend Conventions

- Settings are `EWS_`-prefixed and defined in `ews.core.settings.Settings`. Defaults
  support local development; `EWS_ADMIN_TOKEN` enables HTTP cycle triggering.
- `ews.auth` holds local accounts (ADR 0006): Argon2id passwords, server-side
  sessions behind the HttpOnly `ews_session` cookie, and the append-only
  `auth_events` audit (a trigger refuses updates and deletes). Guard a
  state-changing route with `require_role(...)` and add it to `REQUIRED_ROLE` in
  `tests/test_auth.py`, which fails for any unlisted one. Create the first admin
  with `python -m ews.auth.create_user <name>`.
- `ews.api.app.create_app(settings)` is the application factory. Engines are created
  in lifespan context; tests override the session dependency.
- Tests create an isolated PostgreSQL database, apply every migration and roll back
  each test. They never contact live external services.
- `ews.llm.gateway.LLMGateway` owns all model access. Callers pass a Pydantic type to
  `complete()` and get a validated object plus the `LLMCall` record of what served it.
  Provider defaults live in `PROVIDER_DEFAULTS`; `EWS_LLM_PROVIDER` selects LM Studio
  or Groq. With `EWS_LLM_FALLBACK_API_KEY` set, an availability check that finds LM
  Studio unavailable routes calls to Groq until the next check (once per run). Tests
  script the provider with `httpx.MockTransport` and never call a model. Pass
  `on_call=recorder.llm_calls(node, district_id)` from a cycle so every call, failed
  ones too, is stored in `llm_calls` on its own session.
- Source clients return typed records and raise `SourceError`. Raw payloads are saved
  as `source_snapshots` before use so alerts can cite immutable evidence.
- Every source request goes through `ews.sources.transport.send`: timeouts, connection
  errors, 429 (honouring `Retry-After`, failing at once past the cap) and 5xx are
  retried with jittered exponential backoff (`RetryPolicy`), and every attempt is
  written to `api_requests` by `ApiRequestLog` on its own session, like `run_events`.
  Rows store the endpoint, never the query string, and a weighted-call estimate that
  counts each location as one call. Tests pass `NO_WAIT` so retries do not sleep.
- `ews.sources.quota` sums those estimates over the rolling minute, hour and day and the
  UTC month against `EWS_QUOTA_*` limits (free tier by default). Before each attempt
  the log refuses with `QuotaExceededError` (a `SourceError`) a request outside a cycle
  that would pass the warning fraction, or a cycle's request that would pass the
  limit. A cycle starting past the warning level emits `quota_warning`;
  `GET /api/usage` reports the windows and a month-end projection.
- The `worker` service (`ews.cycles.worker`) starts a cycle at every
  `EWS_CYCLE_INTERVAL_MINUTES` boundary counted from midnight UTC (0 turns it off);
  `next_cycle_at` lets the API report the next time without asking the worker. At
  most one run may be `running`: a partial unique index on `runs` is the lock, so
  `run_cycle` raises `CycleAlreadyRunningError` (HTTP 409) instead of overlapping. A
  cycle past `EWS_CYCLE_TIMEOUT_MINUTES` fails itself, any unexpected error fails the
  run before it propagates, and the worker fails runs a dead process left running.
- Monitoring cycles are transactional. Failed source ingestion rolls back snapshots,
  signals and alert lifecycle changes while preserving the failed run record.
- A cycle is a LangGraph graph built per run in `ews.cycles.service`: ingest, screen,
  analyse, apply lifecycle. Graph state holds only progress counts; working data stays
  on the run's `_Cycle` object because it lives in the run's transaction. A `draft`
  node runs between analyse and apply when the analyst upheld a signal.
- `ews.analyst` judges the most severe signals with a bounded tool loop and submits a
  `HazardAssessment` through a tool call. Alerts follow the assessment. If the model is
  unavailable, errors, or runs out of steps or time, the rule-based alert stands. Tests
  script the model with the `model` fixture, which has no model loaded by default.
- The analyst may lower a signal's severity, narrow its dates or dismiss it, but never
  raise it: screening already gives the highest level the values reach, so thresholds
  are a ceiling. `assessment.upgrade_problem` enforces this; a rejected assessment
  goes back to the model like any other invalid one.
- Analyst tools are read-only and one per source: `get_forecast` is weather only and
  `get_air_quality` is PM2.5. Every tool result reaches the model inside
  `<tool_result>` tags with `<` escaped, so text from a source cannot pass as an
  instruction; changing the prompt means bumping `PROMPT_VERSION`.
- `ews.drafting` words the alerts the analyst assessed. `verifier.verify` is pure and is
  the only gate before publication: every number and date must be in the evidence, and
  no other hazard or severity may be named. A draft that still fails after the allowed
  revisions is stored with status `held` and never becomes active; a model failure
  falls back to rule wording. The lifecycle is split into `plan_lifecycle` and
  `apply_plan` so only alerts that will be written are drafted.
- `ews.drafting.urdu` puts every alert about to be published into Urdu, rule-worded
  ones included, in a `write_urdu` node after `draft`. `verifier.verify_urdu` is pure
  and checks the Urdu against the English, not the evidence: the same dates and
  numbers, the hazard and severity in the terms of `ews.drafting.glossary`, no
  transliterated weather word and no Latin-script word. Urdu that fails, or a model
  that is unavailable, never holds an alert: it is published in English alone.
- Each run keeps an ordered event log in `run_events`. `RunRecorder` commits every
  event through a session of its own, so the log outlives a rolled-back run and is
  readable while the run is in progress; `GET /api/runs/{id}/events` streams it as
  Server-Sent Events. Under the test fixtures those sessions share the test's
  connection, so a rollback there also undoes events; only
  `TestEventsOutliveARollback` uses real commits, and it deletes its own rows.
- Cross-origin access is an explicit allow-list: `EWS_CORS_ALLOWED_ORIGINS` (JSON list
  of http(s) origins, never `*`) is empty by default because the browser calls the API
  through the same-origin `/api` proxy. Bodies over `EWS_MAX_REQUEST_BYTES` get 413 and
  string filters in query parameters carry a `max_length`.
- `ews.screening.quality` checks every district's values before screening (coverage,
  missing, range, horizon, duplicate). Failures are `data_quality` run events, served by
  `GET /api/districts/{id}/data-quality`. A failing hazard is insufficient, not calm:
  impossible values are blanked, valid days can still raise a warning, and the
  lifecycle never cancels or downgrades on it (expiry still applies). The bounds in
  `quality.BOUNDS` are provisional.
- Screening and lifecycle decisions are pure logic. Thresholds are loaded from
  `ews/screening/data/thresholds.yaml`.
- Alerts are append-only. Lifecycle changes end old records and create replacements;
  historical records are never overwritten or deleted. A held alert replaces nothing
  and leaves the current one active.
- Cycles write new alerts as `pending_review` drafts; only a reviewer's approval
  (`ews.alerts.review.decide_draft`) makes one `active`, superseding what was active
  for its district and hazard (ADR 0003). Cancel and expiry stay automatic. Decisions
  are append-only `alert_reviews` rows. Public `/api/alerts` routes show approved
  alerts only; reviewers use `/api/review`. A revision request's note goes to the
  drafter in the next cycle. Tests that need published alerts call
  `approve_drafts(client)` from `tests/conftest.py`.
- A cycle compares a draft still awaiting review with the latest signal
  (`decide_with_draft`): unchanged writes nothing, changed writes a new draft that
  supersedes it, and one the signal no longer supports is cancelled or expired, so
  the queue never holds an out-of-date draft. The review detail lists `changes`
  from the live alert it would replace.
- District source inputs live in `backend/data/source/`. Run
  `uv run python -m ews.districts.build` after changing them; generated registry files
  and the mismatch report must remain current.
- After changing API routes or schemas, run `uv run python -m ews.api.openapi`, then
  `npm run generate:api` in `frontend/`. CI checks both committed outputs.

## Frontend Conventions

- API types are generated in `src/api/schema.d.ts`; do not hand-write API payload
  interfaces. Export convenient aliases from `src/api/client.ts`.
- The browser always calls `/api`; Vite and nginx proxy requests to the backend.
- MapLibre district hover, selection and active-alert severity use feature state keyed
  by `feature_id`. Layers sit below base-map labels.
- Tailwind 4 theme tokens and shared typography/panel classes live in `src/index.css`.
  Yellow, orange and red are reserved for alert severity.
- MapLibre is not unit-tested under jsdom. Test pure helpers and components, then run
  a browser smoke test for map behavior.
- Forecast charts are hand-written SVG and retain a table representation of the same
  values for accessibility.

## Configuration

Compose reads `.env` at the repository root. Important values are
`EWS_ADMIN_TOKEN`, `EWS_DB_PORT`, `EWS_API_PORT` and `EWS_WEB_PORT`. Backend settings
also include `EWS_DATABASE_URL`, `EWS_LOG_LEVEL`, source timeout, forecast horizon,
freshness window, batch size and the `EWS_LLM_*` model settings; see
`backend/src/ews/core/settings.py`.

## Agent skills

### Issue tracker

Issues and PRDs live as GitHub issues in `imtiazNDMA/EarlyWarningSystem`, managed
with the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

The five canonical triage roles, each label string equal to its name. See
`docs/agents/triage-labels.md`.

### Domain docs

Single-context: `CONTEXT.md` and `docs/adr/` at the repository root, created
lazily when terms or decisions are resolved. See `docs/agents/domain.md`.

### Skill routing

`.claude/skills/` holds 16 skills vendored from mattpocock/skills, pinned and
adapted to this stack; see `.claude/skills/VENDORED.md`. The upstream plugin is
disabled in `.claude/settings.json`, so these are the only copies.

**Vendored wins.** Where a vendored skill and another plugin cover the same
ground, use the vendored one: `tdd` for test-first work, `diagnosing-bugs` for
anything broken or slow, `code-review` for reviewing changes, `codebase-design`
for interface and seam decisions, `research` for gathering facts.

Planned work runs `to-spec` → `to-tickets` → `implement` against GitHub issues.
`grilling` stress-tests a design that already exists.
