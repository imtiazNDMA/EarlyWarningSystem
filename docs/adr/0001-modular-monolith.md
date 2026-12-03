---
status: accepted
---

# One deployable backend, not microservices

The system stays a modular monolith: one Python package (`ews`) whose modules own their own tables and talk through function calls, deployed as the API, one scheduled worker process from the same image (#31), Postgres and the nginx-served frontend. The workload is a few cycles an hour over 155 districts on one machine with one GPU, and one team maintains it. Splitting services would add network failure modes, distributed transactions and deployment work without relieving any bottleneck we have. A monitoring cycle is a single database transaction today, and keeping that is what lets a failed cycle roll back cleanly.

## Consequences

- A new capability is a new module under `ews/`, not a new service. A worker is a second process from the same codebase, not a separate deployable.
- Revisit only when a measured limit forces it: for example, inference needing a separate host (which is already an HTTP boundary through the LLM gateway), or ingestion volume outgrowing one process.
