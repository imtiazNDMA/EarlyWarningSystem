---
status: proposed
---

# Approval does not send anything

The system generates, checks, stores and shows alerts. It does not send them anywhere: no SMS, email, WhatsApp, social media, broadcast, or messages to other systems. An approved alert is visible in this application and nowhere else. Deciding who is warned and through which channel stays with NDMA's existing processes, which carry the legal and operational responsibility.

## Consequences

- No outbox, webhook or notification code is written. The publication outbox in #60's original scope was dropped for this reason.
- If dissemination is ever added, a separate module would read approved alerts through a documented interface, under its own ADR. Nothing in the cycle anticipates it.
- Read-only exports a person downloads, such as CAP XML (#42), are not dissemination.
