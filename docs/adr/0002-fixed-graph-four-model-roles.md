---
status: proposed
---

# A fixed graph orchestrates four model roles

The brief proposes ten agents, including an LLM supervisor. We keep a fixed LangGraph graph (`ingest → screen → analyse → draft → write_urdu → apply_lifecycle` in `ews.cycles.service`) as the orchestrator, and use the model in four places only. An LLM supervisor could choose to skip validation or review, and the brief forbids that. A fixed graph cannot, and it is testable without a model.

| Role | Where | Brief agents it covers |
|---|---|---|
| Analyst | `ews.analyst` | Meteorological (2), hazard assessment (3), cascading hazards (6) |
| Drafter | `ews.drafting` | Alert generation (7) |
| Urdu writer | `ews.drafting.urdu` | Urdu localisation (8) |
| Verifier | `ews.drafting.verifier`, **deterministic** | Verification (9); a model check may add an advisory flag (#90), never a verdict |

- **Geospatial (4)** is deterministic tools the analyst calls; a model must not compute spatial relationships.
- **Exposure (5)** waits for an exposure dataset (#85); without one, the only possible output is fabricated numbers.
- **Operational intelligence (10)** waits until the dashboards exist and operators ask for summaries.

## Considered options

- **Supervisor agent routing to specialists:** rejected. Routing is the same every cycle, so a model adds latency, cost and a way to bypass the gates, and decides nothing.
- **Separate meteorological, hazard and cascading agents:** rejected. They read the same evidence through the same tools and must agree on one assessment, so splitting them only adds a reconciliation step.

## Consequences

- Adding a model role needs a new ADR that states what it decides, how it is evaluated, and what happens when it fails.
- LM Studio is the default provider. The Groq provider stays as a reference point for the model bake-off (#30), not as a fallback.
