# GitHub backlog

Derived from [`ARCHITECTURE_BRIEF.md`](ARCHITECTURE_BRIEF.md) (adopted 2026-12-03) and a
review of `main` at `211e56e` and the open issues. Filed on 2026-12-03 as #61–#101;
existing issues were updated as the last table describes.

**Conventions**

- Effort assumes one engineer who knows the codebase: **S** ≤ 2 days, **M** 3–5 days,
  **L** 1–2 weeks. These are ranges, not commitments.
- Priority: **P0** blocks safe operational use, **P1** needed before the shadow-mode
  trial, **P2** needed before production, **P3** worthwhile later.
- Triage label: `ready-for-agent` unless marked `ready-for-human` (needs a person's
  decision, expertise or hardware).
- **Definition of done for every issue:** acceptance criteria met; `uv run pytest`,
  `ruff`, `mypy`, `npm test`, `lint`, `typecheck` pass; OpenAPI and generated types
  regenerated if routes changed; CLAUDE.md updated if a convention changed; no
  dissemination code (SMS, email, WhatsApp, push, outbound webhooks).

## Findings that drive the ordering

| # | Finding | Evidence |
|---|---------|----------|
| F1 | Alerts become `active` with no human approval; the verifier is the only gate | `backend/src/ews/alerts/service.py:212`, `ai.md` §6.4 |
| F2 | Authorisation is one shared admin token; a reviewer cannot be identified | `backend/src/ews/api/dependencies.py:58-67`, `core/settings.py:27` |
| F3 | Nothing runs unattended; cycles are triggered by hand | issue #31 open; `run-cycle.bat` |
| F4 | Open-Meteo client has no retries, no backoff, no usage record | `backend/src/ews/sources/open_meteo.py:119-155` |
| F5 | Browsing a district forecast can call Open-Meteo directly | `backend/src/ews/api/routers/forecasts.py:43`, `forecasts/service.py:90` |
| F6 | The Open-Meteo free tier is non-commercial; operational NDMA use may not qualify | `docs/sources.md:20`, limits at `docs/sources.md:102-104` |
| F7 | Thresholds are provisional, unversioned and uncited | `backend/src/ews/screening/data/thresholds.yaml` header, issue #20 |
| F8 | Logs are plain text; no metrics; LLM call records are not queryable across runs | `backend/src/ews/core/logging.py:35`; `LLMCall` at `llm/gateway.py:77` has no table (migrations 0001–0008) |
| F9 | Alert times are dates; no forecast issue time, effective time or version | `backend/src/ews/alerts/models.py:44-45` |
| F10 | Signals are per district; there is no hazard event spanning districts | `cycles/models.py` `HazardSignal`; `alerts/models.py` |
| F11 | A database backup was committed and pushed to the public repo; `backups/` is not ignored | commit `1fb13bf` on `feature/agentic-platform-foundation`; `.gitignore` |

## Agent roster recommendation (input to #72)

The brief lists ten candidate agents. On the evidence of the current code, four model
roles cover the need; the rest are deterministic code or premature.

| Brief agent | Recommendation | Reason |
|---|---|---|
| 1 Supervisor | **Not an LLM.** The LangGraph graph in `ews.cycles.service` is the orchestrator | Routing is fixed and must not be able to skip validation or review |
| 2 Meteorological, 3 Hazard assessment, 6 Cascading | **Merge into the existing analyst** (`ews.analyst`) | Same inputs, same tools, one assessment; compound rules come from deterministic code (#59) |
| 4 Geospatial | **Deterministic tools**, not an agent | Spatial relationships must not be computed by a model |
| 5 Exposure | **Deferred** until exposure data exists (#85) | No population or infrastructure dataset in the repo; the brief forbids fabricated counts |
| 7 Alert generation | **Existing drafter** (`ews.drafting`) | Already built and verified |
| 8 Urdu localisation | **Existing Urdu writer** (`ews.drafting.urdu`) | Already built and verified |
| 9 Verification | **Deterministic verifier stays the gate**; optional model check as an advisory flag (#90) | Brief: model verification supplements, never replaces |
| 10 Operational intelligence | **Deferred** | Dashboards first; revisit if operators ask for summaries |

---

## Epics

### #61 Epic: Architecture baseline and decisions
**Phase:** 0 · **Priority:** P0 · **Labels:** epic, architecture, documentation
Record what exists, decide what changes, and settle the decisions every other epic
depends on. Children: #71, #72, #73.

### #62 Epic: Human review and alert lifecycle
**Phase:** 7 (moved first by F1) · **Priority:** P0 · **Labels:** epic, backend, frontend, database
No alert becomes active without an authorised reviewer's approval, and approval sends
nothing anywhere. Children: #60, #75, #76, #77, #74, #42, #29.

### #63 Epic: Ingestion reliability and Open-Meteo monitoring
**Phase:** 2 · **Priority:** P0 · **Labels:** epic, data-engineering, observability
Every external request goes through one instrumented client, runs on a schedule, stays
inside the quota and is checked for quality. Children: #31, #78, #79, #80, #81, #82.

### #64 Epic: Scientific and hazard engine
**Phase:** 3 · **Priority:** P0 · **Labels:** epic, meteorology
Thresholds are calibrated, versioned and cited, and the system never claims a hazard it
cannot assess. Children: #20, #83, #84, #59, #58, #85.

### #65 Epic: Local LLM operations
**Phase:** 4 · **Priority:** P1 · **Labels:** epic, llmops
The gateway knows what each local model can do, records every call, and never overloads
the GPU. Children: #86, #87, #88, #30, #32.

### #66 Epic: Agent workflow
**Phase:** 5–6 · **Priority:** P2 · **Labels:** epic, agentic-ai
Runs can be inspected and replayed safely, and the analyst sees every source. Children:
#89, #90, #26.

### #67 Epic: Evaluation
**Phase:** 8, starting now · **Priority:** P1 · **Labels:** epic, evaluation
Quality is measured against labelled Pakistani events and gated in CI. Children: #91,
#92, #93, #36.

### #68 Epic: Observability
**Phase:** 8 · **Priority:** P1 · **Labels:** epic, observability
Structured logs, metrics and dashboards for system, API, LLM and alert quality.
Children: #94, #95.

### #69 Epic: Security and access control
**Phase:** 9, auth moved first by F2 · **Priority:** P0 · **Labels:** epic, security
Named users with roles, no secrets in the repo, and hardened endpoints. Children: #96,
#97, #37.

### #70 Epic: Production hardening and operational validation
**Phase:** 9–10 · **Priority:** P2 · **Labels:** epic, production-readiness
Backups, recovery, SLOs, a staging environment and a shadow-mode trial before any
operational use. Children: #98, #99, #100, #101, #33.

---

## New issues

### #71 Current architecture, audit and registers
**Epic:** #61 · **Phase:** 0 · **Priority:** P1 · **Effort:** M · **Labels:** documentation, architecture · **Triage:** ready-for-agent

**Problem.** The brief requires a documented baseline (Stages 1–2). `ai.md` describes the
plan, not the system as built, and has no maturity assessment or risk register.

**Proposal.** Write, from the code at the time of writing:
- `docs/architecture/CURRENT_ARCHITECTURE.md`: inventory, stack, Mermaid architecture,
  component dependency and alert-generation sequence diagrams, with the data flow
  from `ews.sources` through `ews.cycles.service` to `ews.alerts`.
- `docs/architecture/ARCHITECTURE_AUDIT.md`: the 16 dimensions scored 0–5, each score
  with file references; weaknesses classified P0–P3.
- `docs/planning/TECHNICAL_DEBT.md` and `docs/planning/RISK_REGISTER.md`.

**Acceptance criteria**
- [ ] Every diagram matches the code (module names and graph nodes verified)
- [ ] Every maturity score cites evidence; findings separate verified, partial, missing and inferred
- [ ] Findings F1–F11 above appear with their evidence

### #72 Architecture decision records
**Epic:** #61 · **Phase:** 0 · **Priority:** P0 · **Effort:** S · **Labels:** architecture, documentation · **Triage:** ready-for-human

**Problem.** Several decisions in the brief reverse `ai.md` or choose between options, and
later issues depend on them.

**Proposal.** Draft ADRs in `docs/adr/` for approval:
1. Modular monolith (API, worker, Postgres) — no microservices at this stage.
2. LangGraph stays the orchestrator; the graph is the supervisor (see the roster table).
3. Agent roster: analyst, drafter, Urdu writer, deterministic verifier (table above).
4. Human approval gates activation; the verifier gates drafts.
5. No dissemination; a future module would read approved alerts through a documented
   interface and is not built now.
6. Observability: JSON logs + Prometheus + Grafana; `run_events` and `llm_calls` are the
   agent trace. Langfuse or Phoenix only if trace inspection proves insufficient.
7. Authentication mechanism for #96 (local accounts or an organisational identity provider).

**Acceptance criteria**
- [ ] Each ADR states context, decision, alternatives and consequences
- [ ] Each is marked accepted or rejected by the project owner
- [ ] `CONTEXT.md` gains the terms the ADRs introduce (hazard event, draft, review)

### #73 Decide the Open-Meteo plan for operational use
**Epic:** #61 · **Phase:** 0 · **Priority:** P0 · **Effort:** S · **Labels:** data-engineering · **Triage:** ready-for-human

**Problem.** The system uses the free endpoint with no key. Open-Meteo's free tier is for
non-commercial use (`docs/sources.md:20`), and an operational government deployment may
need a subscription. Quota numbers in #79 depend on the answer.

**Proposal.** Confirm with Open-Meteo whether NDMA's use qualifies. If not, budget a plan
and add `EWS_OPEN_METEO_API_KEY` (as `SecretStr`) and a customer endpoint setting.

**Acceptance criteria**
- [ ] The decision and its source are recorded in `docs/sources.md`
- [ ] If paid: key setting added, never logged, and the client routes to the customer endpoint

### #74 Hazard events that span districts
**Epic:** #62 · **Phase:** 3 · **Priority:** P1 · **Effort:** L · **Labels:** backend, database, meteorology, geospatial · **Blocked by:** #72, #60

**Problem.** Signals and alerts are per district (F10). The brief separates a hazard
event's lifecycle from its alert drafts, and a heatwave across 30 districts should be one
event that reviewers see as one thing.

**Proposal.** A `hazard_events` table: hazard, onset–end window, member districts, peak
severity, status (detected → analysed → closed). A deterministic grouping step after
screening joins same-hazard signals with overlapping windows in adjacent districts
(the adjacency `GetNeighbouringSignals` already uses). Alerts reference their event.

**Acceptance criteria**
- [ ] Grouping is pure and tested on contiguous, non-contiguous and overlapping cases
- [ ] An event persists across cycles while its signals continue, and closes when they stop
- [ ] The review queue can group drafts by event

### #75 Review queue UI
**Epic:** #62 · **Phase:** 7 · **Priority:** P0 · **Effort:** M · **Labels:** frontend · **Blocked by:** #60, #96

**Problem.** Reviewers need somewhere to approve, reject or return drafts.

**Proposal.** A reviewer-only page listing drafts awaiting review, oldest first. Each
shows the English and Urdu text side by side (Urdu right-to-left), the evidence and
signal values, verifier results, and the currently active alert it would replace.
Actions: approve, reject with reason, request revision with reason.

**Acceptance criteria**
- [ ] Only users with the reviewer role see the page and its actions
- [ ] Urdu renders right-to-left with a font that covers Urdu
- [ ] The public map shows approved alerts only
- [ ] Component tests cover each action and the empty and error states

### #76 Updates while a draft awaits review
**Epic:** #62 · **Phase:** 7 · **Priority:** P1 · **Effort:** M · **Labels:** backend · **Blocked by:** #60

**Problem.** A cycle can run while a draft is waiting. Without rules the queue fills with
near-duplicates, or a reviewer approves something already out of date.

**Proposal.** In `plan_lifecycle`: a new draft for the same district and hazard supersedes
a pending one; an unchanged situation creates no new draft (duplicate detection on
hazard, severity and window); the reviewer sees what changed since the active alert.
An approved alert whose conditions end expires automatically. Expiry is not
dissemination.

**Acceptance criteria**
- [ ] Pure lifecycle tests for supersede-pending, no-change, escalation and expiry
- [ ] A superseded pending draft can no longer be approved (409)

### #77 Alert times, versions and CAP-aligned fields
**Epic:** #62 · **Phase:** 7 · **Priority:** P1 · **Effort:** M · **Labels:** backend, database · **Blocked by:** #60

**Problem.** `onset` and `expires` are dates (F9). There is no forecast issue time (the
model run), no effective time and no version number, which CAP and reviewers need.

**Proposal.** Migration adding `forecast_issued_at`, `effective_at`, `onset_at`,
`expires_at` (timestamptz, stored UTC, shown in PKT) and `version` per district and
hazard chain. Keep the date columns until the frontend moves over.

**Acceptance criteria**
- [ ] Forecast issue time comes from the source snapshot, not the run time
- [ ] UI shows times in Pakistan Standard Time with the zone stated
- [ ] Verifier and Urdu checks treat the new times as evidence

### #78 Instrumented Open-Meteo client with retries
**Epic:** #63 · **Phase:** 2 · **Priority:** P0 · **Effort:** M · **Labels:** data-engineering, observability, backend

**Problem.** One failed request fails the whole source with no retry (F4), and nothing
records how many calls are made, so quota use is invisible.

**Proposal.** A shared request path for `open_meteo.py` and `open_meteo_air_quality.py`:
- Retry timeouts, 429 and 5xx with exponential backoff and jitter, bounded by a per-run
  retry budget; stop calling a source for the rest of the run after N consecutive failures.
- Record every request in an `api_requests` table: source, endpoint, caller (cycle,
  API, eval), location count, variable count, **weighted call estimate** per Open-Meteo's
  rules (`docs/sources.md:104`), status, latency, bytes, attempt number. Never the query
  string if it ever holds a key.

**Acceptance criteria**
- [ ] `httpx.MockTransport` tests for retry-then-succeed, retry exhaustion, 429 handling and the breaker
- [ ] Every request in a test cycle produces one `api_requests` row per attempt
- [ ] Weighted-call estimates are labelled as estimates

### #79 Quota tracking and budget guard
**Epic:** #63 · **Phase:** 2 · **Priority:** P1 · **Effort:** S · **Labels:** data-engineering · **Blocked by:** #78, #73

**Problem.** Free-tier limits are 600 per minute, 5,000 per hour, 10,000 per day and
300,000 per month in weighted calls (`docs/sources.md:102-104`), and nothing tracks them.

**Proposal.** Rolling counts from `api_requests` for each window against configured
limits. Above a warning level, the run is logged and flagged; above the hard level,
non-cycle callers (forecast refresh, evals) are refused before the cycle is.

**Acceptance criteria**
- [ ] Limits are settings, defaulting to the free tier
- [ ] Projection of month-end use from the trailing 7 days
- [ ] Tests at each threshold

### #80 Serve stored forecasts only from browsing endpoints
**Epic:** #63 · **Phase:** 2 · **Priority:** P1 · **Effort:** S · **Labels:** backend, data-engineering · **Blocked by:** #31

**Problem.** `GET /api/districts/{id}/forecast` refreshes from Open-Meteo when the stored
snapshot is stale (F5), so page views spend quota and can fail on an upstream outage.

**Proposal.** Once scheduled cycles keep forecasts fresh, the route serves the latest
stored snapshot and states its age; it never calls out.

**Acceptance criteria**
- [ ] A test asserts the route makes no outbound request
- [ ] The response and UI show the snapshot's fetch time

### #81 Data-quality checks on ingestion
**Epic:** #63 · **Phase:** 2 · **Priority:** P1 · **Effort:** M · **Labels:** data-engineering, meteorology

**Problem.** A payload that parses is accepted. Missing districts, missing variables and
physically impossible values are not detected.

**Proposal.** Pure checks per run: districts covered against the registry, required
variables present, range checks per variable (e.g. precipitation ≥ 0, plausible
temperature and wind bounds), forecast horizon coverage, and duplicate snapshots.
Results are recorded on the run; signals from failing data are marked insufficient
data, never treated as calm.

**Acceptance criteria**
- [ ] Each check has a unit test with a failing payload
- [ ] A district with bad data shows "insufficient data" in the UI, not "no hazard"

### #82 API and ingestion dashboard
**Epic:** #63 · **Phase:** 2 · **Priority:** P2 · **Effort:** M · **Labels:** observability · **Blocked by:** #78, #79, #81, #72

**Problem.** The brief (Stage 7) asks for a dashboard of usage, quota, latency, errors,
freshness and ingestion history.

**Proposal.** A provisioned Grafana dashboard (per ADR 0005) reading `api_requests`, runs
and data-quality results: requests over time, weighted calls against quota, latency
p50/p95, error and retry rates, cache reuse, freshness per source, recent failures.

**Acceptance criteria**
- [ ] Dashboard JSON committed and provisioned by Compose
- [ ] Quota panels are labelled estimates
- [ ] No panel shows request parameters that could hold a key

### #83 Versioned, cited thresholds
**Epic:** #64 · **Phase:** 3 · **Priority:** P1 · **Effort:** S · **Labels:** meteorology, backend

**Problem.** `thresholds.yaml` has no version or sources (F7), so an alert cannot say which
rule set judged it.

**Proposal.** Add a file `version` and a `source` per hazard level; validate on load; store
the version on each signal and alert. A test fails when the file changes without a version
bump (hash recorded beside the version).

**Acceptance criteria**
- [ ] Missing source or version fails `load_rules`
- [ ] Alert detail shows the threshold version

### #84 Hazard capability matrix
**Epic:** #64 · **Phase:** 3 · **Priority:** P1 · **Effort:** S · **Labels:** meteorology, documentation

**Problem.** The brief lists twelve hazards and forbids claiming capabilities the data
cannot support. Nothing records which the system can actually assess.

**Proposal.** `docs/architecture/HAZARD_CAPABILITIES.md` classifying each hazard in brief
§6C as direct forecast variable, derived indicator, susceptibility, or unsupported, with
the data each would need. Drafter glossary and prompts must not name an unsupported
hazard; add a verifier test.

**Acceptance criteria**
- [ ] Every hazard in brief §6C is classified with its data source or gap
- [ ] Flood inundation, landslide and population impact are listed as unsupported until data exists

### #85 Choose exposure datasets
**Epic:** #64 · **Phase:** 6 · **Priority:** P3 · **Effort:** S · **Labels:** geospatial · **Triage:** ready-for-human

**Problem.** An exposure assessment (brief agent 5) needs population and infrastructure
data with known licence and resolution. None is in the repository.

**Proposal.** Compare candidate datasets (licence, resolution, update cadence) and choose
one. No exposure logic is built until this is decided.

**Acceptance criteria**
- [ ] Decision recorded as an ADR with licence terms

### #86 Store LLM call records
**Epic:** #65 · **Phase:** 4 · **Priority:** P1 · **Effort:** S · **Labels:** llmops, database

**Problem.** `LLMCall` (`llm/gateway.py:77`) captures provider, model, prompt version,
tokens, latency and requests, but it has no table (F8), so cross-run statistics are impossible.

**Proposal.** An `llm_calls` table written by the gateway's callers: run, graph node,
district, provider, model, prompt version, tokens, latency, requests, outcome (ok,
invalid output, timeout, unavailable).

**Acceptance criteria**
- [ ] Every model call in a test cycle writes one row, including failures
- [ ] Rows survive a rolled-back run, like `run_events`

### #87 Model capability probe and per-task routing
**Epic:** #65 · **Phase:** 4 · **Priority:** P1 · **Effort:** M · **Labels:** llmops, backend

**Problem.** The gateway assumes the configured model supports tool calling and
structured output. The brief requires not assuming this, and per-task routing.

**Proposal.** Settings for the model per task (analyst, drafter, Urdu) defaulting to
`EWS_LLM_MODEL`. At startup and in `check_llm`, list `/v1/models`, confirm each
configured model is available, and probe tool calling and JSON schema output. A node
whose model lacks a capability is skipped to the rule-based path and the reason recorded.

**Acceptance criteria**
- [ ] Health endpoint reports each task's model and its probed capabilities
- [ ] MockTransport tests for missing model and failed probe

### #88 Gateway concurrency limit
**Epic:** #65 · **Phase:** 4 · **Priority:** P2 · **Effort:** S · **Labels:** llmops

**Problem.** One local GPU serves every node. Parallel calls can exhaust VRAM or time out.

**Proposal.** A gateway-wide semaphore (`EWS_LLM_MAX_CONCURRENCY`, default 1); queue wait
time recorded in `llm_calls`.

**Acceptance criteria**
- [ ] Test shows the limit holds under concurrent callers

### #89 Dry-run replay of a stored run
**Epic:** #66 · **Phase:** 5 · **Priority:** P2 · **Effort:** M · **Labels:** agentic-ai, evaluation

**Problem.** The brief requires failed workflows to be inspectable and safely replayable.
A run's snapshots are stored, but it cannot be re-executed.

**Proposal.** `python -m ews.cycles.replay <run_id>` re-runs screening, analysis and
drafting against the run's own snapshots, writing nothing to alerts, and prints a diff
against what the run produced. Usable with the current model or a scripted one.

**Acceptance criteria**
- [ ] Replay never writes alerts or snapshots (test asserts row counts)
- [ ] Deterministic stages reproduce the original output exactly

### #90 Advisory model check of English–Urdu equivalence
**Epic:** #66 · **Phase:** 7 · **Priority:** P3 · **Effort:** M · **Labels:** agentic-ai, evaluation · **Blocked by:** #60, #86, #93

**Problem.** `verify_urdu` checks numbers, dates and glossary terms, not meaning.

**Proposal.** A model judges semantic equivalence and its finding is shown to the reviewer
as a flag. It never holds or approves anything. Keep it only if it agrees with reviewer
corrections (#93) well enough to be useful.

**Acceptance criteria**
- [ ] Shown as advisory in the review UI
- [ ] Agreement with reviewer corrections measured before enabling by default

### #91 Labelled historical event set
**Epic:** #67 · **Phase:** 0, then ongoing · **Priority:** P1 · **Effort:** L · **Labels:** evaluation, meteorology · **Triage:** ready-for-human

**Problem.** Hazard precision and recall, probability of detection, false alarm ratio and
lead time need real Pakistani events labelled by a meteorologist.

**Proposal.** A versioned set of past events (hazard, districts, dates, severity, source),
with the forecasts available at the time from Open-Meteo's historical forecast API saved
as fixtures. Split into development and held-out sets; prompts are never tuned on the
held-out set.

**Acceptance criteria**
- [ ] Each label cites its source (PMD bulletin, NDMA sitrep or similar)
- [ ] Includes calm periods and boundary cases, not only disasters

### #92 Evaluation gate in CI
**Epic:** #67 · **Phase:** 8 · **Priority:** P1 · **Effort:** M · **Labels:** evaluation, testing

**Problem.** `ews.evals` runs by hand. A threshold or prompt change can lower quality
without failing CI.

**Proposal.** A CI job runs the eval set with recorded model responses and fails if a
metric drops beyond a committed tolerance. Results are uploaded as an artifact.

**Acceptance criteria**
- [ ] A deliberate threshold regression fails the job in a test branch
- [ ] Baselines live in the repo and change only in reviewed commits

### #93 Review outcomes as quality signal
**Epic:** #67 · **Phase:** 8 · **Priority:** P2 · **Effort:** S · **Labels:** evaluation · **Blocked by:** #60

**Problem.** Reviewer decisions are the best available judgement of alert quality.

**Proposal.** Reject and revision reasons use a fixed category list (wrong severity, wrong
area, wrong numbers, Urdu quality, unclear, other). Report approval rate, correction rate
by category, and review time per period.

**Acceptance criteria**
- [ ] Categories enforced by the review API
- [ ] Metrics available to the dashboards in #95

### #94 Structured logs and metrics endpoint
**Epic:** #68 · **Phase:** 1 · **Priority:** P1 · **Effort:** M · **Labels:** observability, backend · **Blocked by:** #72

**Problem.** Logs are plain text (F8) and there are no metrics.

**Proposal.** JSON log lines carrying `run_id`; a `/metrics` endpoint (adds
`prometheus-client`, justified by ADR 0005) with cycle duration and outcome, node outcomes,
source requests and errors, LLM latency and tokens, and alerts by status. Prometheus added
to Compose.

**Acceptance criteria**
- [ ] Every log line parses as JSON
- [ ] `/metrics` is not publicly exposed by nginx

### #95 Operations dashboards
**Epic:** #68 · **Phase:** 8 · **Priority:** P2 · **Effort:** M · **Labels:** observability · **Blocked by:** #94, #86, #93

**Problem.** Brief Stage 10 asks for system, agent, LLM, evaluation and alert-quality views.

**Proposal.** Provisioned Grafana dashboards over Prometheus and the Postgres tables
(`runs`, `run_events`, `llm_calls`, `alerts`, review records). GPU and VRAM panels only if
an exporter runs on the LM Studio host.

**Acceptance criteria**
- [ ] Dashboards committed as JSON and provisioned by Compose
- [ ] Each panel names its source table or metric

### #96 Users, roles and authentication
**Epic:** #69 · **Phase:** 7 · **Priority:** P0 · **Effort:** L · **Labels:** security, backend, frontend · **Blocked by:** #72

**Problem.** One shared admin token (F2) cannot record who approved an alert.

**Proposal.** Roles `viewer`, `reviewer`, `admin`, using the mechanism chosen in ADR 0006.
State-changing routes check the role; the admin token remains only for machine-triggered
cycles. Sign-ins and role changes are written to an append-only audit table.

**Acceptance criteria**
- [ ] A test enumerates routes and checks each state-changing one requires the right role
- [ ] Passwords, if local, are hashed with a memory-hard algorithm; sessions expire
- [ ] Audit records cannot be edited through the API

### #97 Keep secrets and data dumps out of the repository
**Epic:** #69 · **Phase:** 1 · **Priority:** P0 · **Effort:** S · **Labels:** security, technical-debt

**Problem.** A database backup reached the public repo (F11).

**Proposal.** Ignore `backups/`, `*.dump` and `*.sql.gz`; add secret scanning (e.g.
gitleaks) to CI; decide whether to purge the dump from the branch history.

**Acceptance criteria**
- [ ] CI fails on a committed secret or dump in a test branch
- [ ] Decision on the existing dump recorded

### #98 Backups and restore drill
**Epic:** #70 · **Phase:** 9 · **Priority:** P1 · **Effort:** M · **Labels:** production-readiness, database

**Problem.** There is no backup schedule or tested restore.

**Proposal.** A scheduled `pg_dump` to encrypted storage outside the repository, retention
policy, and a documented restore that is rehearsed. Propose RPO and RTO values.

**Acceptance criteria**
- [ ] Restore rehearsed into a fresh database and the app starts against it
- [ ] Backups are encrypted and never written inside the repository

### #99 Readiness, liveness and graceful shutdown
**Epic:** #70 · **Phase:** 9 · **Priority:** P2 · **Effort:** S · **Labels:** production-readiness · **Blocked by:** #31

**Problem.** `/api/health` mixes liveness and dependency checks; shutdown behaviour of an
in-progress cycle is undefined.

**Proposal.** Separate liveness and readiness endpoints; on SIGTERM the worker finishes or
fails the current run cleanly within a timeout.

**Acceptance criteria**
- [ ] Compose healthchecks use the right endpoint
- [ ] Test: shutdown mid-run leaves the run failed, not running

### #100 Service-level indicators and objectives
**Epic:** #70 · **Phase:** 9 · **Priority:** P2 · **Effort:** S · **Labels:** production-readiness, observability · **Blocked by:** #94

**Proposal.** Define SLIs (cycle success rate, forecast freshness, time from detection to
review, model availability) and proposed SLOs, measured from existing data. No claim of
meeting them until measured over the shadow trial.

**Acceptance criteria**
- [ ] Each SLI has a query and a dashboard panel

### #101 Staging environment and deployment pipeline
**Epic:** #70 · **Phase:** 9 · **Priority:** P2 · **Effort:** M · **Labels:** production-readiness · **Triage:** ready-for-human

**Problem.** There is only local Compose. Hosting is undecided.

**Proposal.** Decide the host (on-premises server with the LM Studio GPU, or other); build
images in CI; migrations on deploy; rollback procedure documented.

**Acceptance criteria**
- [ ] A staging deploy from a tagged commit, and a rehearsed rollback

---

## Existing issues

| Issue | Action | Why |
|---|---|---|
| #60 Human review and publication workflow | **Rewrite** as review states and API under E1; **remove** the publication outbox and `publish-sandbox` | The brief excludes dissemination. New scope: cycle writes `pending_review` not `active`; statuses held, pending_review, revision_requested, approved, rejected, superseded, expired; append-only review records with reviewer, action, reason; blocked by #96 |
| #31 Scheduled unattended cycles | Keep; **P0**; E2 | F3 |
| #20 Calibrate hazard thresholds | Keep; **P0**; E3; add "each value cites a source" | F7 |
| #59 Fog, cold and compound hazards | Keep; P2; E3 | |
| #58 Ensemble corroboration | Keep; P2; E3 | |
| #30 Model and provider bake-off | Keep; P1; E4; candidates are **local models**, Groq as reference only | Brief: local-first |
| #32 Run budgets and degraded modes | Keep; P1; E4 | |
| #36 Full eval set and report | Keep; P1; E6; add POD, FAR, CSI and lead time; blocked by #91 | |
| #37 Security hardening | Keep; P1; E8; route test checks roles once #96 lands; LM Studio not reachable beyond the host | |
| #26 Analyst tools for air quality | Keep; P2; E5 | |
| #42 CAP XML export | Keep; P3; E1; blocked by #77; say "CAP-compatible" until validated | Brief Stage 8 |
| #29 Province summaries | Keep; P3; E1; built from **approved** alerts only | |
| #21 Dashboard layers and filters | Keep; P2 | |
| #33 48-hour soak run | **Rewrite** as a shadow-mode trial: run for weeks alongside official bulletins, reviewers compare; E9 | Brief Phase 10 |
| #34, #35 Analyst copilot | Label `future` | Not in the brief; revisit after review workflow |
| #38 Replay demo, #39 Host demo, #40 Case-study README, #41 Demo video | Label `future` | Portfolio goals, superseded by the operational direction |

## Labels to create

`epic`, `P0`, `P1`, `P2`, `P3`, and the brief's set: `architecture`, `backend`, `frontend`,
`agentic-ai`, `llmops`, `meteorology`, `geospatial`, `data-engineering`, `database`,
`observability`, `evaluation`, `security`, `testing`, `technical-debt`, `production-readiness`
(`documentation` exists).

## First milestone: human-gated, observable ingestion

#97 → #72, #73 → #31, #78 → #96 → #60 → #75

At the end: cycles run on schedule, every external call is recorded and retried, named
reviewers approve every alert, and nothing becomes active without them.

## Open decisions for the project owner

1. ADRs in #72, especially the authentication mechanism and the agent roster.
2. Open-Meteo plan for operational use (#73).
3. Whether to purge the committed backup from history (#97).
4. Who labels historical events and calibrates thresholds (#91, #20).
5. Hosting for staging and production (#101).
