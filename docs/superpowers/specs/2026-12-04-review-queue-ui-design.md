# Review Queue UI

Implements #75. The user handed the design calls to the builder; every choice below is the
builder's call.

## Intent

Reviewers need somewhere to approve, reject or return the drafts monitoring cycles write
(ADR 0003). The backend already has sign-in (#96), the queue, draft detail with `changes`
(#76) and transitions; the frontend has none of it.

## Goals

- A sign-in form, and a header that shows who is signed in and a way to sign out.
- A review page, reachable only by reviewers and admins: the drafts awaiting review, oldest
  first, and the selected draft in full.
- Each draft shows English and Urdu side by side (Urdu right to left in Noto Nastaliq Urdu),
  the evidence values against their thresholds, the wording checks, and the live alert it
  would replace with what changed.
- Actions: approve; reject with a reason category and reason; request revision with the same.

## Non-goals

- Viewing rejected, held or returned drafts (the queue API supports it; later).
- Account management, password change, editing a draft's text.
- Any change to the backend.

## Anti-goals

- A reviewer losing track of which alert a decision applies to.
- Showing review controls to someone who cannot use them.
- Public views showing unapproved alerts.

## Approaches

1. **A separate review page (chosen).** The header shows "Review queue (n)" to reviewers;
   it opens a full-screen page with the queue on the left and the draft on the right. Room
   for English and Urdu side by side. Navigation is a `#/review` hash, so no router
   dependency is added and the back button works.
2. A panel over the map, like Monitoring runs. Less to build, but side-by-side text is
   cramped at that width.

## Design

- **Auth** (`features/auth`): `useMe()` reads `/api/auth/me`, treating 401 as signed out.
  `SignInForm` posts `/api/auth/login`; 401 says the username or password is wrong, 429 says
  to wait. Sign out posts `/api/auth/logout`. Both refresh `me` and the review queries.
- **Header**: "Sign in" when signed out; the username, "Sign out" and, for reviewer and admin,
  "Review queue (n)" when signed in.
- **Review page** (`features/review`), shown when the hash is `#/review` and the user is a
  reviewer or admin; anyone else gets the sign-in form or a "needs the reviewer role" line.
  - Queue: district, hazard and severity, issued time, oldest first. Loading, error with
    retry, and empty ("No drafts are waiting for review.") states.
  - Draft: headline area with district, hazard, severity, window, urgency and certainty, and
    who wrote it (rules or model). "Replaces the live alert": each change as
    `severity: severe → extreme`, or "New alert: nothing is live for this hazard".
    English and Urdu columns; without Urdu, "Will be published in English only".
    Evidence table: date, value with unit, threshold. Checks: a draft in the queue passed
    the verifier, so it reads "Wording checks passed"; held reasons are listed if present.
  - Decision: Approve; Reject and Request revision open a reason category (the eight API
    values in plain words) and a reason, both required. A 409 says the draft was decided or
    replaced meanwhile and reloads the queue. After any decision the queue, active alerts,
    alert history and signals refresh and the next draft is selected.
- The public map already reads `/api/alerts`, which serves approved alerts only (backend
  tested); unchanged.

## Testing

Component tests with a mocked `api`: sign-in success and both errors; header per role;
queue empty, error and list; draft text, RTL Urdu, English-only, evidence, changes; each
action, the reason requirement and the 409 path. A browser check signs in and approves a
draft.
