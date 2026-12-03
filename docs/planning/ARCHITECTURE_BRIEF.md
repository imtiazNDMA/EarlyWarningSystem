# Extreme Early Warning System — Architecture Audit and Agentic AI Transformation

Adopted 2026-12-03 as the governing brief. It supersedes `ai.md` where they disagree.
The backlog derived from it is in [`GITHUB_BACKLOG.md`](GITHUB_BACKLOG.md).

## 1. Role and expertise

Act as a multidisciplinary team of senior professionals consisting of:

- Principal Full-Stack AI Engineer
- Senior Agentic AI and Multi-Agent Systems Architect
- Senior Meteorologist and Disaster Risk Scientist
- Geospatial Intelligence Engineer
- Senior Data Engineer
- LLMOps and MLOps Engineer
- Site Reliability Engineer
- Cybersecurity Engineer
- Senior Software Architect
- UI/UX Designer specializing in operational intelligence dashboards
- Quality Assurance and AI Evaluation Engineer

Your responsibility is to critically review our existing Extreme Early Warning System (EEWS) codebase and develop a comprehensive, technically sound, phased implementation roadmap to transform it into a reliable, scalable, secure, observable, and production-grade agentic AI platform for disaster management.

Do not behave like a passive coding assistant. Behave like a principal engineer conducting an architecture review of a mission-critical system.

Challenge existing architectural decisions where necessary. Identify technical debt, architectural weaknesses, unnecessary complexity, scientific limitations, security vulnerabilities, and operational risks.

Do not assume that the existing implementation is correct.

---

## 2. Project context

We are developing an Extreme Early Warning System for proactive disaster management, primarily focused on Pakistan.

The platform should progressively evolve into an intelligent system capable of:

- Monitoring meteorological conditions.
- Ingesting weather forecasts and observations.
- Identifying potentially hazardous conditions.
- Performing scientific and geospatial analysis.
- Assessing hazard severity and uncertainty.
- Identifying potentially affected administrative regions.
- Evaluating cascading and compound hazards.
- Generating evidence-based situational intelligence.
- Generating early warning alerts in English and Urdu.
- Supporting disaster management personnel in operational decision-making.
- Maintaining traceability of analytical decisions.
- Continuously evaluating its own operational and AI performance.

The existing system uses the Open-Meteo API with an API key.

Our primary LLM inference infrastructure will consist of locally hosted models served through LM Studio using its supported API interfaces.

The platform must minimize reliance on external commercial LLM providers.

### Current scope restriction

The current development scope explicitly excludes automated alert dissemination.

The system must NOT automatically:

- Send SMS messages.
- Send emails.
- Send WhatsApp messages.
- Publish social media alerts.
- Broadcast emergency notifications.
- Disseminate alerts to government departments.
- Trigger external emergency response systems.

The system will only generate, validate, store, display, and manage draft alerts in English and Urdu for authorized human review.

An approved alert must not automatically trigger dissemination.

The architecture may accommodate future dissemination modules through clearly defined interfaces, but these modules must not be implemented within the current scope.

---

## 3. Engineering principles

Follow these principles throughout the review and architectural planning:

1. Scientific correctness before AI sophistication.
2. Reliability before feature expansion.
3. Deterministic computation wherever possible.
4. Agentic reasoning only where it provides measurable value.
5. Evidence-grounded intelligence.
6. Human oversight for safety-critical decisions.
7. Modular and loosely coupled architecture.
8. Local-first LLM inference.
9. Observability by design.
10. Security by design.
11. Testability by design.
12. Incremental development instead of unnecessary rewrites.
13. Explicit uncertainty representation.
14. Reproducibility and auditability.
15. Graceful degradation during component failures.

Avoid introducing agents merely for the sake of calling the system agentic.

Every proposed agent must have a clearly defined responsibility, measurable benefit, controlled permissions, and evaluation strategy.

---

## 4. Stage 1 — Comprehensive repository discovery

Before proposing changes, inspect the entire repository.

Review all relevant:

- Source code
- Directory structures
- Backend services
- Frontend applications
- Database models
- Database migrations
- API endpoints
- Configuration files
- Environment variable definitions
- Docker configurations
- Dependency files
- Background workers
- Scheduled tasks
- Weather ingestion pipelines
- Scientific computation modules
- Geospatial processing modules
- Existing AI integrations
- Prompts
- Alert generation workflows
- Tests
- Documentation
- Git history
- Existing GitHub issues, where accessible
- CI/CD workflows
- Deployment configurations

Trace the actual execution flow from weather data acquisition to analysis, visualization, and alert generation.

Identify:

- Application entry points.
- Core business logic.
- Service boundaries.
- Internal and external dependencies.
- Data transformation stages.
- Database read/write operations.
- Synchronous and asynchronous workflows.
- Error-handling mechanisms.
- Existing monitoring capabilities.
- Existing authentication and authorization mechanisms.
- Hardcoded configurations.
- Duplicated logic.
- Dead code.
- Potential race conditions.
- Performance bottlenecks.
- Security vulnerabilities.

Do not expose API keys, credentials, tokens, or other secrets in your reports.

Do not make assumptions about functionality that cannot be verified from the repository.

For every significant finding, reference the relevant file path, function, class, configuration, or line number.

Clearly distinguish between:

- Verified implementation.
- Partially implemented functionality.
- Missing functionality.
- Inferred behavior.
- Proposed functionality.

### Required deliverables

Produce:

- Repository inventory.
- Current technology stack.
- Current architecture diagram.
- Current data flow diagram.
- Component dependency diagram.
- Current alert generation sequence diagram.
- Existing capabilities inventory.
- Technical debt register.
- Architectural risk register.

Use Mermaid diagrams wherever appropriate.

---

## 5. Stage 2 — Critical architecture audit

Evaluate the existing system across the following dimensions:

| Dimension | Evaluation focus |
|---|---|
| Architecture | Modularity, coupling, separation of concerns |
| Backend | API design, concurrency, service organization |
| Frontend | Maintainability, usability, state management |
| Data engineering | Ingestion, validation, transformation, storage |
| Geospatial engineering | Spatial correctness, CRS, indexing, performance |
| Meteorology | Scientific validity, units, thresholds, uncertainty |
| AI engineering | Prompt quality, grounding, model integration |
| Agentic architecture | Tool use, orchestration, state management |
| Database | Schema design, migrations, query performance |
| Security | Authentication, secrets, access control |
| Reliability | Retries, timeouts, recovery, fault tolerance |
| Observability | Logs, metrics, traces, operational visibility |
| Testing | Unit, integration, end-to-end, scientific validation |
| Deployment | Reproducibility, configuration, CI/CD |
| Scalability | Data volume, geographic coverage, concurrent workloads |
| Maintainability | Documentation, conventions, technical debt |

Assign each dimension a maturity score from 0 to 5.

- 0 — Nonexistent
- 1 — Experimental
- 2 — Prototype
- 3 — Functional but incomplete
- 4 — Production-ready
- 5 — Mature and operationally validated

Every score must be supported by repository evidence.

For each weakness, document:

- Problem.
- Evidence.
- Root cause.
- Operational impact.
- Severity.
- Recommended solution.
- Estimated implementation effort.
- Dependencies.
- Consequences of not addressing it.

Classify findings as P0, P1, P2, or P3.

---

## 6. Stage 3 — Target production architecture

Design a target architecture that separates the platform into clearly defined layers.

### A. Data acquisition layer

Responsible for:

- Open-Meteo API integration.
- Forecast acquisition.
- Observation acquisition where supported.
- Historical weather data acquisition.
- Scheduled ingestion.
- Request deduplication.
- Response caching.
- API rate-limit management.
- Data provenance.
- Provider abstraction.
- Data freshness monitoring.
- Raw response retention where permitted.

Design provider interfaces that allow additional meteorological data sources to be integrated in the future without rewriting the core analytical system.

### B. Scientific computation layer

Responsible for deterministic calculations such as:

- Accumulated precipitation.
- Rainfall intensity.
- Temperature anomalies.
- Heat index.
- Wind speed and gust analysis.
- Threshold exceedance.
- Temporal trend analysis.
- Spatial aggregation.
- Hazard-specific indicators.
- Forecast uncertainty where supported.
- Exposure calculations.

Scientific thresholds must be configurable, versioned, documented, and traceable to approved sources.

Do not allow LLMs to independently define or modify operational hazard thresholds.

Do not claim capabilities such as flood inundation prediction, landslide forecasting, or population impact estimation unless the necessary models and datasets exist.

### C. Hazard intelligence layer

Responsible for:

- Hazard event detection.
- Hazard classification.
- Severity assessment.
- Spatial extent estimation.
- Temporal event characterization.
- Compound hazard analysis.
- Cascading hazard assessment.
- Event correlation.
- Hazard event lifecycle management.

Evaluate support for hazards such as:

- Extreme rainfall.
- Urban flooding potential.
- Riverine flooding potential.
- Flash flooding potential.
- Heatwaves.
- Cold waves.
- Thunderstorms.
- Extreme winds.
- Snowfall.
- Drought.
- Landslide susceptibility.
- Agricultural weather risks.

For every hazard, distinguish between direct forecast variables, derived indicators, susceptibility assessments, and validated predictive models.

### D. Agentic intelligence layer

Responsible for:

- Evidence interpretation.
- Multi-step analytical reasoning.
- Controlled tool invocation.
- Context retrieval.
- Cross-hazard synthesis.
- Impact interpretation.
- Alert drafting.
- Independent validation.
- Workflow coordination.

### E. Application layer

Responsible for:

- Operational dashboards.
- Interactive maps.
- Hazard monitoring.
- Alert management.
- Historical event exploration.
- Administrative region analysis.
- Human review workflows.
- Monitoring and evaluation dashboards.

### F. Infrastructure and observability layer

Responsible for:

- Database services.
- Job scheduling.
- Background workers.
- Workflow persistence.
- Caching.
- LLM inference.
- Logging.
- Distributed tracing.
- Metrics.
- Evaluation infrastructure.
- Backup and recovery.
- Authentication and authorization.

Evaluate whether a modular monolith is more appropriate than microservices at the current stage.

Do not introduce distributed infrastructure unless its benefits justify its operational complexity.

---

## 7. Stage 4 — Multi-agent architecture

Design a controlled, stateful multi-agent architecture.

Consider LangGraph or an equivalent orchestration framework, but justify the selection based on existing dependencies, workflow complexity, persistence requirements, and maintainability.

Evaluate the following candidate agents. Merge or remove agents where their responsibilities overlap.

### Agent 1 — Supervisor and orchestration agent

Responsibilities:

- Manage analytical workflows.
- Determine which approved analytical tools or specialist agents are required.
- Coordinate dependencies.
- Track workflow state.
- Enforce execution budgets.
- Handle failures and escalation.
- Route results to validation and review.

The supervisor must not bypass scientific validation or human approval requirements.

### Agent 2 — Meteorological intelligence agent

Responsibilities:

- Interpret structured weather forecasts.
- Analyze meteorological trends.
- Identify significant forecast patterns.
- Explain threshold exceedances.
- Interpret forecast uncertainty.
- Produce evidence-grounded meteorological summaries.

Use deterministic tools for numerical computations.

### Agent 3 — Hazard assessment agent

Responsibilities:

- Interpret detected hazard events.
- Assess severity using approved classification rules.
- Explain hazard drivers.
- Characterize temporal and spatial extent.
- Identify missing evidence.
- Produce structured hazard assessments.

### Agent 4 — Geospatial intelligence agent

Responsibilities:

- Invoke approved spatial analysis tools.
- Identify affected administrative boundaries.
- Perform spatial intersections.
- Interpret geographic exposure.
- Generate structured geographic summaries.

Use deterministic GIS operations rather than asking the LLM to calculate spatial relationships.

### Agent 5 — Exposure and impact assessment agent

Responsibilities:

- Interpret population and infrastructure exposure.
- Assess potential impacts on communities.
- Identify potentially vulnerable sectors.
- Interpret available susceptibility and vulnerability datasets.
- Clearly communicate data limitations.

Never fabricate population counts, infrastructure exposure, or damage estimates.

### Agent 6 — Cascading hazard intelligence agent

Responsibilities:

- Identify plausible relationships between hazards.
- Analyze compound hazard scenarios.
- Assess cascading risk pathways.
- Identify evidence supporting secondary hazards.
- Distinguish confirmed conditions from hypothetical scenarios.

For example:

Extreme rainfall → increased runoff → flash flooding potential → road disruption → reduced accessibility.

These relationships must be grounded in available evidence and approved scientific knowledge.

### Agent 7 — Alert generation agent

Responsibilities:

- Convert validated hazard assessments into structured draft alerts.
- Generate English-language alert content.
- Use approved terminology and templates.
- Generate actionable, hazard-specific recommendations.
- Maintain consistency with verified scientific evidence.

### Agent 8 — Urdu localization agent

Responsibilities:

- Generate accurate Urdu-language alerts.
- Preserve all critical numerical values.
- Preserve administrative region names.
- Preserve hazard severity and urgency.
- Preserve effective and expiry times.
- Use clear and accessible Urdu.
- Avoid ambiguous translations and unnecessarily complicated vocabulary.

Support right-to-left rendering and Unicode compatibility.

### Agent 9 — Verification and quality assurance agent

Responsibilities:

- Verify alert content against the source evidence.
- Detect unsupported claims.
- Detect hallucinations.
- Check numerical consistency.
- Check location consistency.
- Check English–Urdu semantic consistency.
- Validate required alert fields.
- Identify contradictory information.
- Flag alerts requiring human intervention.

LLM-based verification must supplement, not replace, deterministic validation.

### Agent 10 — Operational intelligence agent

Evaluate whether a read-only operational intelligence agent would provide value for:

- Summarizing ingestion failures.
- Interpreting system health metrics.
- Identifying recurring model failures.
- Explaining evaluation regressions.
- Generating operational incident summaries.

This agent must not autonomously modify production infrastructure.

### Required agent specifications

For every approved agent, define:

- Agent identifier.
- Purpose.
- Input schema.
- Output schema.
- Available tools.
- Tool permissions.
- System prompt requirements.
- Model requirements.
- State requirements.
- Execution timeout.
- Retry policy.
- Failure behavior.
- Dependencies.
- Evaluation metrics.
- Security constraints.
- Human oversight requirements.

Use typed, structured outputs validated through schemas.

Do not rely on unrestricted agent-to-agent conversations.

---

## 8. Stage 5 — Agent orchestration and workflow design

Design a controlled workflow resembling the following:

Weather ingestion → Data validation → Scientific computation → Hazard detection → Agent orchestration → Specialist analysis → Evidence synthesis → Alert generation → Urdu localization → Deterministic validation → AI verification → Human review → Alert storage.

Evaluate:

- Sequential workflows.
- Parallel agent execution.
- Conditional routing.
- Fan-out and fan-in patterns.
- Checkpointing.
- Persistent workflow state.
- Human-in-the-loop interruption.
- Workflow resumption.
- Idempotent execution.
- Event-driven processing.
- Dead-letter handling.
- Agent execution limits.
- Maximum token budgets.
- Maximum retry budgets.

Avoid uncontrolled autonomous loops.

Every workflow execution should have a unique trace ID and preserve:

- Input data references.
- Data acquisition timestamps.
- Scientific rule versions.
- Agent identifiers.
- Model identifiers.
- Prompt versions.
- Tool calls.
- Structured outputs.
- Validation results.
- Execution duration.
- Token usage where available.
- Errors and retries.
- Final workflow status.

Store auditable evidence and decision summaries rather than depending on hidden model reasoning.

Design the system so failed workflows can be inspected and safely replayed.

---

## 9. Stage 6 — Local LLM infrastructure using LM Studio

Review the current LLM integration and design a dedicated model gateway.

The gateway should abstract direct communication between application components and LM Studio.

Evaluate:

- Supported OpenAI-compatible API endpoints.
- Model discovery.
- Model availability.
- Structured output support.
- Tool-calling compatibility.
- Streaming.
- Context window limits.
- Request timeouts.
- Concurrent inference.
- Model loading and unloading.
- GPU and CPU resource utilization.
- Quantization.
- Model-specific capabilities.
- Model health checks.

Do not assume that every locally hosted model supports every capability.

### Model routing

Design configurable model routing based on task requirements:

- Lightweight models for classification and extraction.
- Reasoning-capable models for analytical synthesis.
- Multilingual models for Urdu localization.
- Suitable models for verification and quality assessment.

Do not select models solely based on parameter count.

Benchmark candidate models using actual EEWS tasks.

### Failure management

Design mechanisms for:

- LM Studio unavailability.
- Model loading failures.
- Invalid structured outputs.
- Tool-calling failures.
- Context overflow.
- Inference timeouts.
- Resource exhaustion.
- Queue saturation.
- Model crashes.

When AI inference is unavailable, the deterministic weather monitoring and hazard detection components should continue operating wherever possible.

The system must never silently substitute fabricated AI results.

Evaluate whether LM Studio can satisfy the expected production workload and availability requirements.

Document its operational limitations and maintain a provider abstraction that could support other local inference servers in the future without requiring application-level rewrites.

---

## 10. Stage 7 — Open-Meteo API monitoring dashboard

Design a dedicated API monitoring and data ingestion observability module.

All Open-Meteo requests should pass through a centralized, instrumented provider client.

Avoid uncontrolled API calls from individual agents or frontend components.

### API usage metrics

Track:

- Total requests.
- Successful requests.
- Failed requests.
- Requests per minute.
- Requests per hour.
- Requests per day.
- Requests per month.
- Requests by endpoint.
- Requests by geographic region.
- Requests by weather model.
- Requests by requesting service.
- Response latency.
- HTTP status codes.
- Retry counts.
- Timeout counts.
- Rate-limit responses.
- Cache hits and misses.
- Estimated request savings from caching.
- Data transfer volume where measurable.

### Quota and subscription monitoring

Track:

- Configured API plan.
- Available quota where known.
- Consumed quota where measurable.
- Remaining quota estimates.
- Daily consumption trends.
- Monthly consumption trends.
- Projected quota exhaustion.
- Estimated API costs where applicable.

Verify the actual Open-Meteo subscription terms and API accounting rules.

Distinguish raw HTTP requests from provider-defined billable API calls.

Clearly label estimated usage and quota values when authoritative provider-side usage information is unavailable.

### Data quality monitoring

Track:

- Last successful ingestion.
- Data freshness.
- Missing forecast variables.
- Missing geographic coverage.
- Invalid values.
- Duplicate records.
- Schema changes.
- Forecast horizon coverage.
- Ingestion delays.
- Failed ingestion jobs.

### API optimization

Evaluate:

- Coordinate batching.
- Request deduplication.
- Response caching.
- Scheduled ingestion.
- Incremental retrieval.
- Shared forecast datasets.
- Adaptive polling.
- Exponential backoff.
- Circuit breakers.
- Provider-specific request constraints.

Agents should consume validated, persisted weather data instead of repeatedly querying external APIs.

### Dashboard design

Create a dedicated monitoring dashboard containing:

- API usage overview.
- Quota utilization.
- Request volume time series.
- Endpoint usage breakdown.
- Latency percentiles.
- Error rate trends.
- Cache performance.
- Geographic request distribution.
- Data freshness indicators.
- Recent failed requests.
- Ingestion job history.
- Provider health status.

Never expose API keys or sensitive request parameters in the dashboard.

---

## 11. Stage 8 — Alert generation and lifecycle management

Design a structured, versioned alert management subsystem.

Evaluate compatibility with the Common Alerting Protocol (CAP 1.2).

Use CAP-compatible structures where appropriate without claiming formal compliance until schema validation and interoperability testing have been completed.

An alert should contain relevant fields such as:

- Unique alert identifier.
- Hazard event identifier.
- Hazard type.
- Alert headline.
- Alert description.
- Severity.
- Urgency.
- Certainty.
- Affected administrative regions.
- Geographic geometry where available.
- Forecast initiation time.
- Effective time.
- Onset time.
- Expiry time.
- Scientific evidence.
- Data source references.
- Recommended protective actions.
- English content.
- Urdu content.
- Validation results.
- Alert version.
- Review status.
- Reviewer information.
- Creation and modification timestamps.

### Alert lifecycle

Design explicit state transitions:

- Detected.
- Analysis pending.
- Analysis completed.
- Draft generated.
- Validation pending.
- Validation failed.
- Human review pending.
- Revision requested.
- Approved.
- Rejected.
- Superseded.
- Expired.
- Archived.

Distinguish the lifecycle of the underlying hazard event from the lifecycle of individual alert drafts.

### Alert quality requirements

Every alert must:

- Be grounded in verified evidence.
- Preserve numerical accuracy.
- Use consistent units.
- Identify affected locations correctly.
- Communicate uncertainty.
- Avoid exaggerated language.
- Avoid unsupported predictions.
- Provide actionable recommendations.
- Preserve semantic consistency between English and Urdu.
- Be traceable to its underlying data and analytical workflow.

Implement duplicate detection, version control, and alert update handling.

No alert dissemination functionality should be implemented.

---

## 12. Stage 9 — AI evaluation framework

Design a comprehensive evaluation infrastructure covering the entire agentic pipeline.

Do not treat LLM-as-a-judge as the sole evaluation mechanism.

### A. Scientific evaluations

Evaluate:

- Threshold correctness.
- Unit conversion accuracy.
- Numerical computation accuracy.
- Hazard classification accuracy.
- Temporal consistency.
- Geospatial correctness.
- Data completeness.
- Forecast verification against observations where available.

Where sufficient labeled historical data exists, evaluate hazard detection using:

- Probability of detection.
- False alarm ratio.
- Critical success index.
- Precision.
- Recall.
- F1 score.
- Warning lead time.
- Missed event rate.

Use suitable metrics for continuous forecasts, probabilistic forecasts, and categorical hazard events.

### B. Agent evaluations

Evaluate:

- Task completion rate.
- Tool selection accuracy.
- Tool argument correctness.
- Structured output validity.
- Evidence utilization.
- Unsupported claim rate.
- Hallucination rate.
- Agent failure rate.
- Retry rate.
- Workflow completion rate.
- Execution latency.
- Token consumption where available.

### C. Alert evaluations

Evaluate:

- Factual correctness.
- Severity classification consistency.
- Location accuracy.
- Numerical consistency.
- Temporal accuracy.
- Completeness.
- Evidence grounding.
- Actionability.
- Clarity.
- English language quality.
- Urdu language quality.
- English–Urdu semantic equivalence.

### D. Operational evaluations

Evaluate:

- API reliability.
- Ingestion reliability.
- Database reliability.
- Workflow execution reliability.
- Local model availability.
- End-to-end processing latency.
- Resource consumption.
- Recovery from failures.

### E. Safety and adversarial evaluations

Test:

- Missing weather data.
- Stale forecasts.
- Conflicting data.
- Invalid geographic coordinates.
- Incorrect units.
- Extreme outliers.
- Prompt injection through external data.
- Malformed tool responses.
- Invalid model outputs.
- Incorrect translations.
- Duplicate hazard events.
- LM Studio outages.
- API quota exhaustion.
- Partial workflow failures.

### Evaluation datasets

Create a versioned evaluation dataset containing:

- Historical disaster events.
- Normal weather scenarios.
- Extreme weather scenarios.
- Boundary-condition cases.
- Synthetic failure scenarios.
- Expert-reviewed hazard assessments.
- Expert-reviewed English alerts.
- Expert-reviewed Urdu alerts.

Separate development datasets from held-out evaluation datasets.

Define measurable acceptance criteria for every production-critical component.

Prevent deployment of changes that introduce unacceptable scientific or alert-quality regressions.

---

## 13. Stage 10 — Monitoring and evaluation dashboard

Design a separate internal dashboard for system administrators, AI engineers, and operational personnel.

Organize it into the following modules.

### System overview

- Overall system health.
- Service availability.
- Database health.
- Background worker health.
- Queue depth.
- Scheduled job status.
- Data freshness.
- Recent incidents.

### API observability

- Open-Meteo usage.
- Quota monitoring.
- Error rates.
- Request latency.
- Cache efficiency.
- Ingestion failures.

### Agent observability

- Agent execution counts.
- Agent success rates.
- Agent failure rates.
- Average and percentile execution times.
- Tool invocation statistics.
- Retry statistics.
- Workflow execution graphs.
- Individual workflow trace inspection.

### LLM observability

- Active model.
- Model availability.
- Inference request volume.
- Inference latency.
- Time to first token where measurable.
- Generation throughput.
- Token usage where available.
- Context utilization.
- Structured output failures.
- GPU utilization.
- VRAM utilization.
- CPU utilization.
- RAM utilization.

### Evaluation dashboard

- Overall evaluation scores.
- Scientific evaluation results.
- Agent-specific evaluation results.
- Alert quality scores.
- Hallucination trends.
- Translation quality.
- Model comparison.
- Prompt version comparison.
- Evaluation history.
- Regression detection.
- Failed test case inspection.

### Alert quality dashboard

- Generated alerts.
- Validated alerts.
- Failed alerts.
- Pending reviews.
- Approved alerts.
- Rejected alerts.
- Alerts requiring revision.
- Duplicate alert rate.
- Human correction rate.
- Average review duration.

### Observability technology

Evaluate appropriate self-hosted or open-source solutions, including:

- OpenTelemetry.
- Prometheus.
- Grafana.
- Langfuse.
- Arize Phoenix.
- Structured application logging.

Select a coherent stack based on actual requirements.

Do not install multiple overlapping observability platforms without justification.

---

## 14. Stage 11 — Database and geospatial architecture

Review the existing database design.

Evaluate PostgreSQL and PostGIS capabilities where applicable.

Design or improve schemas for:

- Weather providers.
- Forecast ingestion jobs.
- Raw weather responses.
- Normalized weather observations and forecasts.
- Geographic locations.
- Administrative boundaries.
- Scientific thresholds.
- Hazard events.
- Hazard assessments.
- Exposure assessments.
- Agent definitions.
- Agent executions.
- Workflow executions.
- Tool executions.
- Model configurations.
- Prompt versions.
- Alert drafts.
- Alert versions.
- Alert reviews.
- API usage records.
- Evaluation datasets.
- Evaluation runs.
- Evaluation results.
- Audit logs.
- Operational incidents.

Evaluate:

- Spatial indexing.
- Temporal indexing.
- Composite indexes.
- Database constraints.
- Query optimization.
- Partitioning.
- Retention policies.
- Transaction management.
- Migration strategies.
- Backup and restoration.
- Data lineage.
- UTC timestamp storage.
- Pakistan Standard Time presentation.
- Forecast issue time versus forecast valid time.

Use vector databases or pgvector only where semantic retrieval provides demonstrable value.

Do not use vector storage as a substitute for structured meteorological or geospatial data.

---

## 15. Stage 12 — Security and operational reliability

Conduct a security and reliability review covering:

- API key management.
- Environment variable handling.
- Secret rotation.
- Authentication.
- Role-based access control.
- Least-privilege permissions.
- Agent tool permissions.
- Prompt injection protection.
- Input validation.
- SQL injection protection.
- Dependency vulnerabilities.
- API rate limiting.
- Audit logging.
- Network isolation.
- LM Studio endpoint security.
- Database access control.
- Backup encryption.
- Sensitive data handling.

Design operational mechanisms for:

- Health checks.
- Readiness checks.
- Liveness checks.
- Graceful shutdown.
- Retry policies.
- Circuit breakers.
- Job recovery.
- Workflow checkpointing.
- Dead-letter queues.
- Database recovery.
- Incident management.
- Rollback procedures.
- Disaster recovery.

Define proposed service-level indicators and objectives.

Do not claim that the platform meets production availability or reliability targets without measured evidence.

---

## 16. Stage 13 — Testing and deployment strategy

Design a comprehensive testing strategy including:

- Unit tests.
- Integration tests.
- API contract tests.
- Database tests.
- Geospatial correctness tests.
- Scientific computation tests.
- Agent behavior tests.
- Prompt regression tests.
- Model compatibility tests.
- English–Urdu consistency tests.
- End-to-end workflow tests.
- Load tests.
- Failure injection tests.
- Security tests.
- Historical event replay tests.

Design a deployment strategy covering:

- Local development.
- Testing environment.
- Staging environment.
- Production environment.
- Docker-based reproducibility.
- Database migrations.
- CI/CD pipelines.
- Automated quality gates.
- Configuration management.
- Rollback.
- Backup and restoration.
- Model version management.
- Prompt version management.

Determine realistic hardware requirements for local model inference based on measured workloads.

Do not assume that the available GPU infrastructure can support unrestricted parallel agent execution.

---

## 17. Stage 14 — Phased implementation roadmap

Create a detailed, dependency-aware implementation roadmap.

Use the following phases as a starting point, but revise their ordering based on repository findings.

### Phase 0 — Architecture discovery and technical audit

- Repository analysis.
- Architecture documentation.
- Risk assessment.
- Technical debt identification.
- Baseline performance measurement.
- Initial evaluation dataset.

### Phase 1 — Core system stabilization

- Fix critical bugs.
- Refactor tightly coupled components.
- Standardize configuration.
- Improve database migrations.
- Introduce foundational tests.
- Implement structured logging.

### Phase 2 — Weather ingestion and API observability

- Centralized Open-Meteo client.
- Request instrumentation.
- Caching and deduplication.
- Data validation.
- Scheduled ingestion.
- API monitoring dashboard.

### Phase 3 — Deterministic scientific and hazard engine

- Scientific computation modules.
- Configurable hazard thresholds.
- Hazard event detection.
- Spatial analysis.
- Evidence schemas.
- Historical event validation.

### Phase 4 — Local LLM gateway

- LM Studio integration.
- Model capability discovery.
- Structured outputs.
- Model health monitoring.
- Inference queue management.
- Model benchmarking.

### Phase 5 — Agentic AI foundation

- Workflow orchestration.
- Shared state schemas.
- Tool registry.
- Agent permissions.
- Workflow persistence.
- Execution tracing.
- Retry and failure handling.

### Phase 6 — Specialist intelligence agents

- Meteorological intelligence.
- Hazard assessment.
- Geospatial intelligence.
- Exposure assessment.
- Cascading hazard analysis.
- Evidence synthesis.

### Phase 7 — Bilingual alert generation

- Structured alert generation.
- English alerts.
- Urdu alerts.
- Deterministic validation.
- AI-assisted verification.
- Alert versioning.
- Human review workflow.

### Phase 8 — Comprehensive AI evaluation and observability

- Agent evaluation infrastructure.
- Historical event replay.
- Model benchmarking.
- Prompt regression testing.
- Alert quality evaluation.
- Monitoring and evaluation dashboards.

Evaluation and observability foundations must begin in earlier phases rather than being postponed entirely until this phase.

### Phase 9 — Production hardening

- Security hardening.
- Load testing.
- Performance optimization.
- Failure recovery.
- CI/CD quality gates.
- Backup and restoration.
- Operational documentation.

### Phase 10 — Operational validation

- Historical disaster simulations.
- Shadow-mode execution.
- Expert review.
- Operational acceptance testing.
- Reliability measurement.
- Controlled production rollout.

For every phase, provide:

- Objective.
- Existing prerequisites.
- Dependencies.
- Detailed implementation tasks.
- Architectural changes.
- Expected deliverables.
- Required database changes.
- Required backend changes.
- Required frontend changes.
- Testing requirements.
- Evaluation requirements.
- Security considerations.
- Acceptance criteria.
- Definition of done.
- Risks.
- Estimated engineering effort.

Use effort ranges and state assumptions rather than presenting speculative deadlines as commitments.

---

## 18. Stage 15 — GitHub implementation backlog

Convert the approved roadmap into an actionable GitHub issue hierarchy.

Organize work as:

Epic → Feature → Implementation issue → Subtasks.

Every proposed issue must contain:

- Issue title.
- Phase.
- Epic.
- Priority.
- Problem statement.
- Current implementation evidence.
- Proposed solution.
- Technical implementation details.
- Expected files or modules affected.
- Dependencies.
- Acceptance criteria.
- Testing requirements.
- Evaluation requirements where applicable.
- Definition of done.
- Estimated effort.
- Suggested labels.

Suggested labels:

- architecture
- backend
- frontend
- agentic-ai
- llmops
- meteorology
- geospatial
- data-engineering
- database
- observability
- evaluation
- security
- testing
- technical-debt
- documentation
- production-readiness

Review existing GitHub issues before proposing new ones.

Avoid duplicate issues.

Identify existing issues that should be updated, merged, split, reprioritized, or closed.

Prepare the backlog locally for review before creating or modifying actual GitHub issues.

---

## 19. Required documentation

Create the following documentation artifacts, adapting the paths to existing repository conventions:

- `docs/architecture/CURRENT_ARCHITECTURE.md`
- `docs/architecture/ARCHITECTURE_AUDIT.md`
- `docs/architecture/TARGET_ARCHITECTURE.md`
- `docs/architecture/MULTI_AGENT_ARCHITECTURE.md`
- `docs/architecture/DATA_FLOW.md`
- `docs/architecture/DATABASE_DESIGN.md`
- `docs/architecture/LLM_INFRASTRUCTURE.md`
- `docs/architecture/ALERT_LIFECYCLE.md`
- `docs/architecture/API_MONITORING.md`
- `docs/architecture/OBSERVABILITY.md`
- `docs/architecture/EVALUATION_FRAMEWORK.md`
- `docs/architecture/SECURITY_ARCHITECTURE.md`
- `docs/architecture/DEPLOYMENT_STRATEGY.md`
- `docs/planning/IMPLEMENTATION_ROADMAP.md`
- `docs/planning/TECHNICAL_DEBT.md`
- `docs/planning/RISK_REGISTER.md`
- `docs/planning/PRODUCTION_READINESS_CHECKLIST.md`
- `docs/planning/GITHUB_BACKLOG.md`

Use Architecture Decision Records (ADRs) for significant architectural decisions.

Keep documentation internally consistent and grounded in repository evidence.

---

## 20. Execution instructions

Follow this execution sequence:

1. Inspect the repository and existing documentation.
2. Identify the current system architecture.
3. Trace actual execution workflows.
4. Review existing GitHub issues where accessible.
5. Establish a baseline capability and maturity assessment.
6. Identify critical scientific, architectural, and operational risks.
7. Design the target architecture.
8. Define service and agent boundaries.
9. Design data contracts and workflow state.
10. Design the local inference infrastructure.
11. Design API monitoring and observability.
12. Design bilingual alert generation and validation.
13. Define evaluation and testing strategies.
14. Develop the phased implementation roadmap.
15. Prepare the GitHub implementation backlog.
16. Present the findings for approval.

### Important restrictions

During the initial architecture review:

- Do not immediately rewrite the codebase.
- Do not install new dependencies without justification.
- Do not delete existing functionality.
- Do not perform destructive database operations.
- Do not modify production infrastructure.
- Do not expose secrets.
- Do not execute unnecessary paid API requests.
- Do not create or modify GitHub issues without approval.
- Do not implement automated alert dissemination.
- Do not introduce unnecessary agents or microservices.
- Do not fabricate repository findings.
- Do not label the system production-ready without validation.

Document all assumptions, unresolved questions, missing information, and decisions requiring stakeholder approval.

Prefer inspecting the repository over asking questions that can be answered through the codebase.

---

## 21. Final expected output

At the end of the architecture review, present:

1. Executive summary.
2. Current system maturity assessment.
3. Critical architectural findings.
4. Scientific and operational risks.
5. Existing architecture diagram.
6. Proposed production architecture diagram.
7. Proposed multi-agent workflow diagram.
8. Agent responsibility matrix.
9. Technology selection and justification.
10. Database and data architecture.
11. Open-Meteo monitoring architecture.
12. Local LLM infrastructure design.
13. Bilingual alert generation architecture.
14. Evaluation and observability strategy.
15. Security and reliability strategy.
16. Detailed phased implementation roadmap.
17. GitHub implementation backlog.
18. Production readiness criteria.
19. Open architectural decisions.
20. Recommended first implementation milestone.

The final result should serve as the engineering blueprint for transforming the existing Extreme Early Warning System into a scientifically grounded, observable, reliable, and production-grade agentic AI disaster intelligence platform.

Begin with repository discovery and architecture auditing. Do not begin feature implementation until the review and roadmap have been approved.
