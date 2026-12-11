# Pakistan Early Warning System

[![CI Pipeline](https://github.com/imtiazNDMA/EarlyWarningSystem/actions/workflows/ci.yml/badge.svg)](https://github.com/imtiazNDMA/EarlyWarningSystem/actions/workflows/ci.yml)

A full-stack, agentic AI decision-support system for district-level weather hazards in Pakistan. It turns Open-Meteo forecasts into evidence-backed English and Urdu alert drafts and gives human reviewers the evidence and controls to decide what goes live.

**Engineering focus:** A fixed LangGraph workflow gives the analyst access to district-scoped tools while keeping hazard screening, factual checks, and alert activation outside the model's control. Reviewers can trace a draft back to the forecast snapshot and threshold that produced it.

## Product walkthrough

![Interactive Pakistan weather map with a district selector, alert history, weekly forecast wheel, and hourly chart](docs/screenshot-weather-map.png)

**Forecast and alert map.** Select a district to explore daily and hourly forecasts, PM2.5 guidance, and active alerts. The alert-history dock links back to affected districts. The displayed daily forecast contains illustrative values.

![Reviewer workspace with English and Urdu drafts, forecast evidence, and approve, reject, and request revision controls](docs/screenshot-review-queue.jpg)

**Bilingual review queue.** A reviewer compares both drafts with the source values and thresholds, checks the forecast issue and alert validity times in Pakistan Standard Time, then approves, rejects, or requests a revision. Screenshot uses a fictional draft and reviewer account.

## How it works

```mermaid
flowchart LR
    A["Open-Meteo forecasts"] --> B["Store source snapshots"]
    B --> C["Screen district hazards with rules"]
    C --> D["Analyst: district-scoped tools"]
    D --> E["Draft in English and Urdu"]
    E --> F["Verify wording against evidence"]
    F -->|Verified draft| G["Human review"]
    F -->|Failed checks| H["Hold or revise"]
    G -->|Approved| I["Activate versioned alert"]
```

- **Data and provenance:** A scheduled worker ingests weather and air-quality forecasts. PostgreSQL stores source snapshots, screening signals, and alert history so operators can inspect the inputs behind a decision.
- **Agent orchestration:** The analyst uses read-only tools. Model calls have configurable budgets, and the workflow can screen hazards without a model. LM Studio is the default inference provider; Groq is configurable.
- **Checks and review:** Deterministic checks validate numerical claims and dates against the supplied evidence and check Urdu against the English wording. Only an authorized reviewer can activate an alert; there is no automated public dissemination.
- **Operational visibility:** The app exposes dependency health and cycle history, streams ordered Run events with server-sent events, and records external request attempts. The model gateway logs completed-call latency and reported token usage where supplied. These are operational signals, not a published latency or throughput benchmark.

## Evaluation

Measured with the checked-in **`rules-baseline-v1`** suite: **12 offline scenarios** covering 12 district cases and 10 expected hazards.

| Metric | Result |
| --- | ---: |
| Hazard precision | 10 / 10 predicted hazards matched (100%) |
| Hazard recall | 10 / 10 expected hazards detected (100%) |
| False positives / false negatives | 0 / 0 |
| Severity agreement | 10 / 10 matched hazards (100%) |
| Rule-generated wording passed the evidence verifier | 10 / 10 (100%) |
| Urdu samples scored in this run | 0 — no score reported |

This is a small fixture-based regression baseline. It measures the screening rules and deterministic wording checks, not real-world forecast skill, live agent accuracy, or Urdu generation quality. The runner emits JSON with scenario and rule hashes for reproducibility.

```bash
cd backend
uv sync
uv run python -m ews.evals.runner
```

[Scenario fixtures](backend/evals/scenarios/rules_baseline.yaml) · [Evaluation runner](backend/src/ews/evals/runner.py) · [CI workflow](.github/workflows/ci.yml)

## Tech stack

### Frontend
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-5-3178C6?logo=typescript&logoColor=white)
![Vite](https://img.shields.io/badge/Vite-6-646CFF?logo=vite&logoColor=white)
![Tailwind CSS](https://img.shields.io/badge/Tailwind_CSS-3-06B6D4?logo=tailwindcss&logoColor=white)
![TanStack Query](https://img.shields.io/badge/TanStack_Query-5-FF3E00?logo=react-query&logoColor=white)
![MapLibre GL JS](https://img.shields.io/badge/MapLibre_GL_JS-4-1A1A1A?logo=mapbox&logoColor=white)

### API and storage
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2-7CBB2F?logo=sqlalchemy&logoColor=white)
![Alembic](https://img.shields.io/badge/Alembic-1-000000?logo=python&logoColor=white)

### Agent workflow
![LangGraph](https://img.shields.io/badge/LangGraph-0.2-1A1A1A?logo=langchain&logoColor=white)
![LM Studio](https://img.shields.io/badge/LM_Studio-Default-4A90E2?logo=python&logoColor=white)
![Groq](https://img.shields.io/badge/Groq-Optional-00D9FF?logo=groq&logoColor=white)

### Deployment and quality
![Docker Compose](https://img.shields.io/badge/Docker_Compose-2-2496ED?logo=docker&logoColor=white)
![Nginx](https://img.shields.io/badge/Nginx-1-009639?logo=nginx&logoColor=white)
![GitHub Actions](https://img.shields.io/badge/GitHub_Actions-CI-2088FF?logo=githubactions&logoColor=white)
![pytest](https://img.shields.io/badge/pytest-8-4E9CD7?logo=pytest&logoColor=white)
![Vitest](https://img.shields.io/badge/Vitest-2-646CFF?logo=vitest&logoColor=white)
![Ruff](https://img.shields.io/badge/Ruff-0-8C0000?logo=ruff&logoColor=white)
![mypy](https://img.shields.io/badge/mypy-1-1772D5?logo=python&logoColor=white)

## Run locally

With Docker Compose, copy [`.env.example`](.env.example) to `.env`, then start the stack:

```bash
docker compose up --build -d
```

- **Dashboard:** <http://localhost:5173>
- **Reviewer queue:** <http://localhost:5173/#/review>
- **OpenAPI docs:** <http://localhost:8000/docs>
- **Health diagnostics and cycle status:** <http://localhost:8000/api/health>
- **Liveness (API only):** <http://localhost:8000/api/health/live>
- **Readiness (requires PostgreSQL):** <http://localhost:8000/api/health/ready>

To run a one-off monitoring cycle and create a local reviewer account:

```bash
docker compose exec api python -m ews.cycles.service
docker compose exec api python -m ews.auth.create_user local-reviewer --role reviewer
```

The account command prompts for a password. For LM Studio running on the host, set `EWS_LLM_BASE_URL=http://host.docker.internal:1234/v1` in `.env`. For a plain-HTTP local test environment that does not accept secure cookies, set `EWS_SESSION_COOKIE_SECURE=false` for that environment only. Windows helpers: `start.bat`, `run-cycle.bat`, `stop.bat`. To stop and keep database data, use `docker compose down`.

## Development checks

From `backend/`, run `uv sync`, then `uv run pytest`, `uv run ruff check .`, and `uv run mypy`. From `frontend/` with Node.js 24, run `npm ci`, then `npm test`, `npm run lint`, `npm run typecheck`, and `npm run build`. If the API contract changes, regenerate it with `uv run python -m ews.api.openapi` from `backend/` and `npm run generate:api` from `frontend/`.

## Engineering decisions and roadmap

- [System architecture](docs/planning/ARCHITECTURE_BRIEF.md) · [Fixed agent workflow](docs/adr/0002-fixed-graph-four-model-roles.md) · [Human approval](docs/adr/0003-human-approval-activates-alerts.md) · [Data sources and attribution](docs/sources.md)
- **Planned:** [Direct ECMWF ingestion pilot](https://github.com/imtiazNDMA/EarlyWarningSystem/issues/119), [operations dashboard](https://github.com/imtiazNDMA/EarlyWarningSystem/issues/145), and [scored analyst replay for tool choice, evidence use, and abstention](https://github.com/imtiazNDMA/EarlyWarningSystem/issues/165).

## License

Confidential - NEOC Internal Use Only.
