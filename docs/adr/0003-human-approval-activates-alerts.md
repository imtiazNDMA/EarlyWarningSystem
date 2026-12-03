---
status: accepted
---

# A reviewer's approval, not the verifier, makes an alert active

Under `ai.md`, a draft that passed the verifier became active on its own. We reverse that. The verifier still decides whether a draft is fit for a person to read: a failing draft is `held`. But only a named reviewer's approval makes an alert active. A wrong warning costs public trust and can trigger an unnecessary response. The verifier checks numbers, dates and terms against the evidence, but it cannot judge whether the warning is right.

## Consequences

- The cycle writes drafts as `pending_review` (#60). Review records are append-only, like alerts: each names the reviewer, the action and the reason.
- Every reviewer must be an identified person, so this depends on authentication (ADR 0006, #96).
- The time from detection to approval becomes a service-level indicator (#100). If no reviewer is available, alerts wait; the system does not fall back to auto-approval.
- The public map shows approved alerts only.
