---
status: proposed — needs the owner's choice
---

# Authentication for reviewers and administrators

Human approval (ADR 0003) needs identified users with roles: `viewer`, `reviewer` and `admin`. The current shared admin token cannot say who acted. It stays only for machine-triggered cycles.

## Considered options

1. **Organisational identity provider through OpenID Connect** (for example Microsoft Entra ID or Google Workspace, if NDMA runs one). People use their work accounts, leavers lose access when IT disables them, and no passwords are stored here. Needs an app registration from NDMA IT, and roles mapped from groups or kept in our own table.
2. **Self-hosted Keycloak:** an identity provider we would run ourselves. Full control, but one more service to secure, upgrade and back up, for a handful of reviewers.
3. **Local accounts in the application:** passwords hashed with Argon2id, server-side sessions in Postgres, and accounts managed by an admin. No dependency on NDMA IT, but we own password resets, lockout and leavers.

## Recommendation

Option 1 if NDMA has an identity provider we can register an application with; otherwise option 3, behind a small interface so option 1 can replace it later. Option 2 costs the most to operate for the fewest users.

## Consequences

- Every state-changing route checks a role, enforced by a test that enumerates routes (#37, #96).
- Sign-ins and role changes go to an append-only audit table.
