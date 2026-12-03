---
status: proposed
---

# Observability: JSON logs, Prometheus and Grafana; our own tables are the agent trace

We use structured JSON logs, a Prometheus `/metrics` endpoint, and Grafana dashboards that read Prometheus and Postgres directly. We do not add an LLM-tracing platform. The agent trace already exists as our own data: `run_events` records every step and tool call of a run, `LLMCall` records model, prompt version, tokens and latency (stored per call by #86), and alerts store their evidence. A second store for the same trace would duplicate it and need its own operation and backups.

## Considered options

- **Langfuse or Arize Phoenix:** rejected for now. Both are good at trace inspection, but our traces are already queryable rows tied to alerts and runs in the same transaction. Revisit if prompt-level debugging in Grafana and the run timeline proves insufficient.
- **OpenTelemetry tracing:** not now. One process makes distributed tracing low-value. The OpenTelemetry API is already a transitive dependency, so adopting it later is cheap.

## Consequences

- Prometheus and Grafana are added to Compose. Dashboards are committed as JSON and provisioned, not built by hand (#82, #95).
- GPU and VRAM panels need an exporter on the LM Studio host, which is outside Compose.
