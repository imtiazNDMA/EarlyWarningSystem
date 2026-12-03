---
status: accepted
---

# Local accounts for reviewers and administrators

Human approval (ADR 0003) needs identified users with roles: `viewer`, `reviewer` and `admin`. The current shared admin token cannot say who acted. It stays only for machine-triggered cycles.

## Considered options

1. **Organisational identity provider through OpenID Connect** (for example Microsoft Entra ID or Google Workspace, if NDMA runs one). People use their work accounts, leavers lose access when IT disables them, and no passwords are stored here. Needs an app registration from NDMA IT, and roles mapped from groups or kept in our own table.
2. **Self-hosted Keycloak:** an identity provider we would run ourselves. Full control, but one more service to secure, upgrade and back up, for a handful of reviewers.
3. **Local accounts in the application:** passwords hashed with Argon2id, server-side sessions in Postgres, and accounts managed by an admin. No dependency on NDMA IT, but we own password resets, lockout and leavers.

## Decision

Option 3, local accounts. NDMA has no organisational identity provider this application can use, and option 2 costs the most to operate for a handful of users. Authentication sits behind a small interface, so an OpenID Connect provider can replace local accounts later without touching route code.

## Consequences

- Passwords are hashed with Argon2id (adds `argon2-cffi`). Sessions are server-side rows in Postgres behind an HttpOnly, Secure, SameSite cookie, with an idle timeout, and are revoked on logout or password change.
- An admin creates accounts and assigns roles. There is no self-registration. Password resets are done by an admin, since the system sends no email (ADR 0004).
- Repeated failed sign-ins are rate-limited per account and per address.
- Every state-changing route checks a role, enforced by a test that enumerates routes (#37, #96).
- Sign-ins and role changes go to an append-only audit table.
