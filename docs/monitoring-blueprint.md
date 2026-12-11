# Early Warning System monitoring at `/monitoring`

**Proposal.** Build a privileged React operations console at `/monitoring`. In the first release, an operator should be able to answer: Is the system able to run? Are its data current? Are API/provider/LLM calls succeeding? Where did the last cycle fail? Did the latest evaluation find a critical error? The default view prioritizes freshness, failures and next action over aggregate charts. It is a separate surface from public weather briefings and the alert review workflow.

Read alongside the [repository audit](monitoring-audit.md), [technology notes](monitoring-technology-notes.md), [metric registry](monitoring-metrics.yaml), [policy proposals](monitoring-policy.yaml) and [issue drafts](monitoring-issue-drafts.md).

## Architecture and technology decisions

| Decision | Why it fits / alternative | Acceptance test |
|---|---|---|
| Keep one application and a bounded, same-origin FastAPI monitoring query module | Reuses sessions, generated OpenAPI and existing workers. An independent service or direct browser-to-Prometheus access increases deployment or access-control burden. Keep `/monitoring` read-only first, with a route-level bundle separate from the map. | Direct navigation and reload work in Compose and dev. Tests cover 401, 403, successful admin reads, and p95 query cost under representative load. |
| Prometheus for aggregate series, Postgres for operational detail, JSON logs for diagnosis, Grafana for engineering | Extends ADR 0005 and #94/#82/#95. No second source of truth for usage, readiness, run events or review. Use private API **and worker** scrape targets. Postgres handles bounded per-run / per-attempt / eval result records; large redacted artifacts stay out of high-frequency tables. | API and worker measurements both appear once; scrape loss, restart and no-traffic intervals look different; raw telemetry is unreachable through nginx and directly published service ports. |
| Use stable application IDs first; pilot OpenTelemetry traces where cross-process timing pays off | Map HTTP/tool/DB boundaries to standard conventions where practical; pin GenAI mappings. An in-process waterfall built from already-recorded events is cheaper initially. Add private OTel Collector and one trace store (Tempo or Jaeger) only after one cross-process diagnosis proves value. | Follow a failed request through worker/tool/provider where controlled, or explicitly report trace unavailable. Saturating or losing exporter/Collector must not stall cycles or warnings. |
| Grafana links for infrastructure, optional Loki for centralized search | Avoid cloning Grafana, or adding Loki just to browse one container. Use a restricted SQL role/views for Grafana. Compare JSON log search to Loki on one real incident before adoption. Keep Langfuse/Phoenix optional for one measured evaluation/debugging gap after the internal eval UI exists. | Links carry a bounded/validated time range; no auth bypass; triggered privileges or prompt capture require a separate policy. Verify storage, licensing and operational ownership before choosing optional services. |

```mermaid
flowchart LR
    API[FastAPI] --> M[(Private Prometheus)]
    W[Scheduler / ECMWF worker] --> M
    G[LM Studio host exporter if supported] --> M
    API --> P[(PostgreSQL: runs, attempts, eval summaries, incidents)]
    W --> P
    E[Offline eval and verification] --> P
    E --> A[(Restricted artifacts)]
    API -. optional bounded spans .-> O[Private Collector and trace store]
    W -. optional bounded spans .-> O
    M --> Q[Monitoring query API]
    P --> Q
    Q --> R[React /monitoring]
    M --> F[Private engineering Grafana]
    P --> F
    M --> I[Internal incident rules and routing]
    I --> P
```

### Data and access contract

- Propose typed reads under `/api/monitoring`: `/overview`, `/api-traffic`, `/providers`, `/llm`, `/runs` and `/runs/{id}`, `/evaluations` and `/evaluations/{id}`, `/forecast-runs`, `/verification`, `/incidents`, `/slos`. Use generated TypeScript types. Responses carry source, timestamp, window, resolution, coverage/sample count, unit and status (`ok`, `no_samples`, `not_instrumented`, `unavailable`, `stale`). Partial Overview renders one failed panel without erasing usable panels. Explicit no-data does not satisfy an SLO.
- Reuse named admin sessions for initial reads. Backend authorization is mandatory even with a hidden link. Deeper access should use explicit permissions for read-only operators, evaluation reviewers, incident responders and engineering admins, rather than granting all monitoring users alert approval. Redact at the emitter; allowlist trace attributes and public run projections. Never capture auth headers, arbitrary prompts, raw model/tool output, SQL arguments or chain-of-thought by default. Audit access to restricted case artifacts and future writes. Any future mutations use CSRF protections and append-only actor/action records.
- Server-side named queries only: bounded time/step and filter sets, cursor pagination, range/limit validation, statement timeouts, query concurrency and rate limits. Use private per-panel caches where useful and never share authenticated responses through a public cache. Apply monitoring status/rate limits before accepting a heavy query. HTTP polling with backoff and pause on hidden tabs suffices initially; existing SSE can support a single active Run view after redaction. No routine inference or upstream downloads from dashboard reads.
- Use UTC for storage and correlation; display UTC or explicit PKT. Link request ID ↔ trace ID ↔ Run and stage/attempt/tool IDs ↔ source forecast-run/evidence IDs ↔ eval and alert draft IDs. Include deployment, model and prompt versions on structured records; IDs, raw URLs, user IDs and district IDs are not metric labels. Explicitly distinguish persisted operational/audit state from best-effort logs/metrics/spans; cap optional queues, count drops, time out exports, and test behavior under backpressure. If an incident prevents a durable evaluation/review/evidence write, expose that failure; never claim the outcome was recorded.

## Dashboard layout

| Navigation | Primary operational question | Display |
|---|---|---|
| **Overview** `/monitoring` | What should I investigate now? | API, worker, DB, model and source status; data ready-to-use age; last cycle; top incidents; latest independent AI eval result; drill to the affected service/run. |
| **API & Providers** | Is delay or loss inbound, or at a dependency? | Request/s and request/min, latency bands and endpoint table; external attempts vs logical operations, retries, bytes/s, 429s, quota estimate and confidence, cache/failover outcomes. |
| **LLM** | Are model calls slow, queued, failing, or consuming more tokens? | Logical vs attempt latency, first-visible-text distribution, known token counts and coverage, output tok/s, queue wait, configured model/build/quantization, links to attempts and host exporter. |
| **Runs & Tools** | Which stage or tool failed? | Cycle timeline with stages, retries, timeouts, skips, tool schemas, evidence availability and review links; request/service waterfalls when trace data exists. Preserve ordered events even if span data are sampled. |
| **Evaluation Center** and **Experiments** | Did an output or a release regress? | Dataset/rubric/version filters, denominator and critical flags, failed cases, bilingual equivalence, paired baseline/candidate deltas, measured latency/resources, human disagreements. |
| **Forecast Data** and **Forecast Verification** | Do we have complete guidance, and how skillful is it? | IFS/AIFS product/run × step/parameter/member matrix from manifests; source vs ingestion delay; rainfall score by lead and reference, coverage, sample sizes, observed vs forecast time windows. Blank until that source/product is wired. |
| **Infrastructure**, **Database & GIS**, **Logs & Traces** | What underlying resource caused the issue? | Curated CPU/RAM/storage/worker, host GPU/VRAM, pool/query/tile panels; protected links to Grafana or logs/traces. Graceful unknown for unsupported exporters and not-yet-built GIS. |
| **Incidents & SLOs**, **Settings** | What needs an owner or a policy change? | Health transitions, open/acknowledged/resolved incidents by stable key, runbook, error budget with exclusion rules; later scoped policy editing and audit. Internal incidents never trigger weather alerts. |

Keep time range and relevant filters in the URL for reproducible drills. Default to a recent operational window; allow time-range comparison only on like-for-like windows. Propose 30 s health/overview and 60 s aggregates to start, manifests on readiness changes or a slower poll, verification and evals on a new result/manual refresh. Use semantic text + color, keyboard-accessible table and chart alternatives, visible event gaps and readable units; retain the app’s visual language. Loading, stale cached, missing samples, and failed fetch each need separate states. Forecast initialization, valid coverage and readiness are displayed together. Zero is valid only for a successfully observed series.

## Measurement contracts

- **HTTP:** count terminal API requests by templated route, method and bounded result, with cancellation separate. Record in-flight and duration on ASGI completion; SSE connection duration is not normal request latency and gets its own panel. Normalize unmatched paths. Separate HTTP success from business outcomes: a recorded failed cycle can return HTTP 201. For p50/p95/p99 aggregate bucket rates across instruments first, then calculate quantiles; show low sample counts. Exact maximum or raw request sizes are unavailable unless directly measured; keep units and counting point explicit.
- **External providers:** record physical attempts before dispatch (including failures to connect) and one terminal logical operation per grouped request. Throughput is attempts/s or received bytes/s by interval. Label quota units estimated or confirmed and define account/plan/window. Project quota exhaustion only with enough representative usage data and disclose forecast horizon and missing history. Reuse #79 for guard decisions; dashboard reads do not change cycle limits.
- **LLM:** keep three distinct clocks: logical entry→outcome; semaphore wait before acquiring a slot; individual dispatch→terminal attempt. Use monotonic time. Capture attempt failures/cancellation even without usage; repair, fallback and retry are separately identifiable attempts. Provider usage counts are nullable by direction; tagged estimates name the tokenizer. **Client-observed first visible text** is dispatch→first non-empty visible text delta, ignoring metadata, tool fragments and reasoning; if validating raw token boundaries is impossible, call it first-text latency rather than exact TTFT. Tool-only/buffered/interrupted-before-text requests have no such sample; report coverage. Provider-native TTFT is a different field. When engine supplies exact timing/counts, TPOT is `(last token time − first token time)/(output tokens − 1)` on like-for-like tokens for `N > 1`; exact ITL requires token timestamps. Otherwise show unavailable. Decode tok/s needs a matching decode interval; known output tokens / full wall-clock seconds is **system** tok/s, independent of request/s. Account once per observed attempt and display usage coverage. Keep inference benchmarks separate from production traffic.
- **Weather:** record expected/discovered/published (if observable), ingest/ready times and valid coverage independently. Report transfer bytes/seconds and decode/clip/tile elapsed separately. Readiness computes available vs required steps/parameters/members per product contract; never manifest an absent measurement as a partial ensemble. Track provider, grid, and forecast-run IDs in drilldowns, with only bounded product/tier labels in metrics. #142 is the existing base.

```mermaid
sequenceDiagram
    participant Cycle
    participant Gateway
    participant Model as LM Studio
    participant Obs as Telemetry
    Cycle->>Gateway: Logical request, stage and prompt version
    Gateway->>Gateway: Record wait for slot
    Gateway->>Model: Dispatch attempt
    Model-->>Gateway: Stream metadata or content
    Gateway->>Obs: First visible text only if observed
    Model-->>Gateway: Terminal output and usage if available
    Gateway->>Gateway: Validate or repair within budget
    Gateway->>Obs: Outcomes, durations, known usage and coverage
    Gateway-->>Cycle: Validated result or explicit failure
```

## Evaluation and verification

Reuse the offline rules baseline, pinned fixtures and version hashes. Add versioned case-level results (evaluation ID, suite/dataset/rubric hashes, case split, code, model/config, prompt/tool versions and source evidence), explicit `pass/fail/abstain/not_applicable`, scored denominators, reason codes, evaluator metadata and restricted artifact references. Run same-case baseline/candidate comparisons with matching configurations. Preserve development/held-out separation and record versioned human judgements independently. A model judge can add rubric scores only after checking agreement on an expert-labelled sample; it cannot override a critical gate. Report RAG scores only after a retriever and labelled relevance exist. Admission to operational model capacity is controlled and benchmark workers are isolated or run in approved idle windows.

For the first English and Urdu rainfall brief cases, deterministic gates check schema, numbers with units, valid local dates/times, district scope, fresh evidence IDs, uncertainty limits and language parity. Negative cases include 70→170 mm, tomorrow→today, wrong district, stale/missing evidence, incomplete ensemble, wrong uncertainty wording and unsupported impact. Non-numeric semantics and advice still need labelled expert review. Failures keep a draft held; weather forecasts and observations remain independently viewable.

**Forecast verification is a different dataset and UI.** Start with #128’s read-only matched rainfall pairs against qualified references (#124). Persist reference source/version, spatial and time matching, publication cutoff, observation flags, lead bins and denominator. Display MAE/RMSE/bias and Brier score for appropriate samples; add CRPS, Brier skill with a declared reference, reliability and rank histograms after ensemble coverage and sample suitability. Show hazard POD/FAR/CSI and lead time from labelled events; track position error and continuity are a separate western-disturbance extension. Use no retrospective information in as-of replay and expose satellite/reference limitations.

```mermaid
flowchart LR
    D[Versioned cases and evidence] --> B[Rules baseline and paired candidate]
    B --> V[Deterministic schema, facts and bilingual checks]
    V --> H[Expert review and calibrated advisory scores]
    V --> K[Critical gates and regression checks]
    H --> A[Versioned results and restricted artifacts]
    K --> A --> U[Evaluation Center]
    P[Archived forecast runs] --> F[As-of matched forecast and observation pairs]
    F --> S[Forecast skill and coverage]
```

## SLOs, incidents and capacity gates

Start with measurable SLIs: eligible API success and latency; expected cycle completion; product readiness by publication policy; LLM success, first-text coverage and latency where measured; verifier critical failures and review lag. Denominators and exclusions are in the proposed policy. Measure across day/night, peak provider activity, and LM Studio cold/warm execution before setting SLOs. Initial incident trial: one stale ready forecast/cycle rule and one scrape/source failure rule. Deduplicate by condition + affected service/product/environment; persist acknowledge/resolve plus actor, owner and timestamps. Add maintenance suppression, cross-condition correlation and multi-window burn rates once sufficient event volume and ownership exist. Separate an upstream delay from local processing lag and from lost telemetry.

**Estimate method; no capacity figures are claimed.** Collect a representative trace of actual request, tool and cycle volume, duration histograms, LM Studio bench/cold start and at least normal and busy forecast windows. For each histogram and target, budget `observed label combinations × (finite bucket count + 3)` series before optional auxiliary series. Samples/day ≈ `active series × 86400 / scrape interval seconds`; measure compressed bytes/sample and WAL/head/checkpoint footprint rather than assuming a vendor figure. Measure encoded log/event/trace bytes per representative event and sampling coverage; derive bytes/day, then apply retention days, observed compression, peak staging growth and backup headroom for every store. Track table/index size and PostgreSQL bloat separately. Benchmark p95 latency, CPU/RSS, bytes and throughput with emission off/on and with a failed collector. Run concurrent read-only dashboard traffic against a cycling system and an isolated benchmark; choose caps/retention from measured headroom. Critical weather evidence uses its own pinning policy, independent of diagnostic traces.

| Principal risk | Proof required before rollout |
|---|---|
| A healthy API hides a stalled worker or unavailable model | Distinct health states and a live-like test with a disabled model and still-successful screening; #99 remains the health refactor. |
| Private traces leak through old public SSE or direct ports | Contract tests on public Run/SSE projection, monitoring role and restricted artifacts; network tests on both nginx and direct API/worker listeners. |
| Model API drift yields false TTFT or breaks drafts | Pin tested LM Studio version, schema/tool streaming behavior, partial usage and cancellation; default buffered fallback until parity. |
| Dashboard/capture competes with ingestion, GPU or Postgres | Query and queue caps, offline benchmarks, collector failure injection and published latency/resource comparison. |
| Meteorological or AI score overstates quality | Run/version coverage and sample counts mandatory; separate weather skill from AI judgment; deterministic critical gates and reviewer authority. |
| Incident fatigue and unusable drill-down | Stage a real failure, confirm actionable status, run linkage, owner/runbook and recovery; test missing/backfilled series separately. |

## Operator drill-downs and deployment boundaries

```mermaid
flowchart LR
    H[Monitoring Overview] --> A[API and Providers]
    H --> L[LLM Operations]
    H --> R[Runs and Tools]
    H --> E[Evaluation Center and Experiments]
    H --> W[Forecast Data and Verification]
    H --> I[Incidents and SLOs]
    R --> T[Sanitized stage, attempt and evidence detail]
    L --> T
    A --> G[Private engineering Grafana]
    I --> R
    H --> G
```

```mermaid
flowchart LR
    S[Expected forecast product and window] --> D[Discover and record source timestamps]
    D --> V[Transfer, decode and validate coverage]
    V --> M[Forecast run manifest and phase metrics]
    M --> U[Forecast matrix and last ready forecast]
    M --> R[Internal stale or delayed rule]
    R --> I[Deduplicate by environment and product]
    I --> O[Operator acknowledges with owner and runbook]
    O --> F[Resolve on recovery and record timeline]
```

```mermaid
flowchart LR
    Browser[Authorized operator browser] --> N[Web and nginx: same origin]
    N --> API[API: monitoring and public routes have distinct projections]
    subgraph Private application network
        API --> DB[(Postgres)]
        Worker[Cycle and forecast workers] --> DB
        Scrape[Prometheus] --> API
        Scrape --> Worker
        Grafana[Restricted Grafana] --> Scrape
        Grafana --> DB
    end
    Worker --> LM[LM Studio on local host]
    Scrape -. optional hardware metrics .-> Host[Authenticated host exporter]
```
