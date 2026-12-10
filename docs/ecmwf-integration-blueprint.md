# ECMWF integration: architecture and decision gates

Status: proposal for backlog review. Companion: [source research and live checks](ecmwf-open-data-feasibility.md). This is an ECMWF integration readiness assessment, not a replacement for repository audit #71.

## Current system

| Capability | Code evidence | Assessment |
|---|---|---|
| Ingestion and scheduling | `ews.sources.open_meteo`, `ews.forecasts.service`, `ews.cycles.worker`, `ews.cycles.service`, `docker-compose.yml` | Implemented. The worker schedules cycles; daily weather ingestion and optional air-quality ingestion already have integration points. Forecast browsing also has an on-demand path; ECMWF browsing should use published artifacts only. |
| Evidence and database | `ews.sources.models.SourceSnapshot`, `ews.cycles.models`, Alembic 0003–0012 | Implemented for district-scoped JSON source payloads and cycle records. No equivalent ECMWF forecast-run or gridded artifact lifecycle demonstrated. Compose provisions plain PostgreSQL, not PostGIS. |
| Screening and hazards | `ews.screening.rules`, `ews.screening.data/thresholds.yaml`, `ews.alerts.lifecycle` | Implemented threshold screening of daily values. A model-specific parser and a point forecast cannot establish a district-scale hazard. Threshold provenance and calibration are tracked separately. |
| GIS and API | `ews.api.routers`, `frontend/src/features/districts/DistrictMap.tsx`, `frontend/src/features/forecast/`, generated OpenAPI types | Implemented district map, forecasts and alert views. ECMWF gridded tiles, synchronized model timelines, basin aggregation and weather-system tracks are new capabilities. |
| Agent workflow | `ews.cycles.service`, `ews.analyst.tools`, `ews.llm.gateway`, `ews.drafting.verifier`, `ews.drafting.urdu` | Implemented fixed LangGraph workflow and configured LM Studio integration. Analyst tools read district-scoped evidence. No demonstrated interface for scientific diagnostics or model comparison. |
| Review and access | `ews.auth`, `ews.api.routers.review`, `ews.alerts.review`, Alembic 0011–0012 | Implemented backend review and authentication. Reviewer-queue UI is tracked in #75. Only approval activates an alert under ADR 0003; ADR 0004 excludes dissemination. |
| Monitoring and evaluation | `ews.cycles.events`, `ews.sources.usage`, `ews.evals.runner`, backend and frontend tests | Partial for this integration. Existing event logs, request accounting and evaluations provide reuse points. ECMWF readiness, ensemble completeness, observation-based verification and recovery targets need explicit work. ADR 0005 defines the monitoring direction. |

These are code and tracker findings, not a production uptime or deployment audit.

```mermaid
flowchart LR
    S[Open-Meteo] --> C[Scheduled EWS cycle]
    C --> P[(PostgreSQL snapshots and cycle Runs)]
    C --> H[Deterministic threshold screening]
    H --> A[Analyst and English draft]
    A --> U[Urdu and deterministic verification]
    U --> R[Named reviewer]
    R --> F[FastAPI and React / MapLibre]
    P --> F
```

## Target architecture

```mermaid
flowchart LR
    E[ECMWF indexes and equivalent mirrors] --> W[Bounded Linux ingestion worker]
    W --> O[(Immutable GRIB2 / BUFR artifacts)]
    O --> D[Validate metadata, decode, normalize and clip]
    D --> G[(Analysis fields and derived map artifacts)]
    D --> M[(Forecast-run manifests, quality and provenance)]
    G --> Q[Deterministic diagnostics and spatial summaries]
    M --> Q
    Q --> V[FastAPI and MapLibre]
    Q --> T[Typed evidence tools]
    T --> C[Fixed EWS cycle and verifier]
    C --> R[Named reviewer]
```

* Keep the modular monolith and existing API as the default. Isolate network and scientific workloads in the worker so model outages or expensive decoding do not block browsing or the Open-Meteo cycle. Test with failed, delayed and corrupt provider responses. Add an external queue or cache only when measured contention or recovery requirements justify it.
* Publish validated bundles per product/grid/required-field profile. An archive key includes model, identifiable version, initialization, product and grid; the manifest keeps expected versus available windows and members. Record publication time when known, independently of retrieval and readiness. Keep the previous complete bundle visible with its real age when a new bundle is incomplete. Do not confuse an EWS cycle **Run** with an ECMWF **forecast run**.
* Use immutable artifacts and checksums with manifest references, not gridded cells in PostgreSQL. Pilot a mounted volume; evaluate object storage for retention and recovery, COG or tiled derivatives for the first map, and Zarr when multi-variable/time reads justify it. Adopt PostGIS for indexed operations only when a spatial slice demonstrates the need. Protect evidence pinned by historical alerts or evaluation cases from retention cleanup.
* Start with polling and manifest deduplication. WIS2 is an optimization after demonstrated coverage and reliability. Ranges reduce bytes by selecting complete messages, so the selected GRIB still needs regional clipping after fetch. Test mirror identity and integrity before treating responses as equivalent.
* Give the scientific services UTC interval boundaries, explicit unit and level mappings, member IDs and completeness flags. For rain, compare common accumulation windows; for gradients, record grid, metric and boundary buffer; for pressure surfaces, mask below-ground values. Publish derivation and limitations with evidence. Route typed results through the existing fixed graph and deterministic gates; a new LLM role requires the ADR 0002 decision process.

```mermaid
stateDiagram-v2
    [*] --> Discovered
    Discovered --> Retrieving
    Retrieving --> Partial
    Partial --> Retrieving
    Retrieving --> Validating
    Validating --> Ready
    Validating --> Failed
    Retrieving --> Failed
    Failed --> Retrieving: bounded retry
    Ready --> Superseded: complete replacement
```

## Initial configuration decisions

| Setting | Proposed default and validation gate |
|---|---|
| Domain | Pilot: Islamabad; regional GIS: 20–40°N, 55–85°E; synoptic tracking candidate: 0–65°N, 10–120°E with diagnostic buffers. Use a selected-field global context tier if upstream tracks demonstrably need it. Define district and basin domains as separately versioned geometries. |
| Tier 1 | Begin with IFS 0.25° surface rain, then matched AIFS Single and one IFS ENS rain window. Extend to other fields only against a tested product contract and a resource budget. |
| Tier 2 | Pressure-level fields and synoptic diagnostics, AIFS ENS, selected 0.1° IFS, wave and track products as their use cases land. |
| Tier 3 | On-demand archived cases, specialized products and diagnostics; bound size and turnaround before admitting a request. |
| Hazard policy | No new operational numeric threshold until a cited, versioned rule is tested on independently referenced cases. Raw member exceedance is not calibrated event probability; hazard, impact, confidence and urgency are separate outputs. |
| Retention | Assign hot/warm/cold policies after measured storage and replay needs; pin evidence. Audit all expiry and deletion actions. |
| Evidence tools | Require an evidence ID, product and version, initialization, valid interval, lead, geometry and grid, units, method, source attribution, coverage and quality flags. Scope access by district or explicitly authorized region. |

## Budget and scientific acceptance

The Islamabad test retrieved about **140.5 MB** of selected 0.25° deterministic global fields for one five-day request. That is one measurement, not a per-cycle, ensemble or national estimate. A first budget benchmark must measure bytes fetched once per forecast run, mirror latency/retries, peak worker RSS, decode/clip time, raw and regional artifact sizes, and repeat/cache behavior for each tested profile. Calculate transfer from measured bytes × retained cycles, and storage from measured artifact sizes × retention plus retry/staging and backup headroom. Do not assume identical field packing or mirror completeness. Separate raw data cost from storage, compute, transfer and operations costs.

| Risk | Acceptance gate |
|---|---|
| Incorrect model interval or missing member reported as certainty | Replay GRIB fixtures with accumulation resets, gaps and partial members; compare only complete, compatible windows or label coverage explicitly. |
| Point forecast overgeneralized to a district; model rain mistaken for flooding | Compare point and polygon methods against independently referenced cases. River flood conclusions require discharge/gauge evidence and resolved access permissions. |
| Look-ahead bias or unreliable historical reference | Record availability cutoff for forecast artifacts and observations; name observing gaps and satellite or reanalysis limitations. Replay writes no alerts. |
| Generic trough mislabeled as a western disturbance | Use cited methodology, tagged positive and negative events, and report track continuity and arrival errors before operational classification. |
| Provider changes, stale artifacts or LLM failure | Test late publication, model upgrade and outage scenarios; keep last complete product visibly stale and keep deterministic products usable independently. |
| Unsupported bilingual alert claim | Verify numbers, units, dates, place and supporting evidence deterministically; test rejection and reviewer authorization. |

## Delivery sequence

1. Finish the evidence and data contract decisions, then prove a stored IFS rainfall forecast through the district UI.
2. Add archive browsing, a regional map, compatible AIFS comparison and an IFS ensemble view. Build verification and shadow screening early.
3. Extend pressure-level analysis and system tracking on parallel branches of the dependency graph; independently add properly supported basin and coastal evidence.
4. Extend evidence tools, bilingual briefs and reviewed drafts after scientific replay. Reuse the existing review, threshold, CAP and observability backlog.
5. Validate loss of provider, decoder, storage and LLM services in staging against agreed objectives before any operational promotion.
