"""Accounts, sessions, roles on state-changing routes, and the sign-in audit."""

import datetime as dt

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from ews.auth.models import AuthEvent, User, UserSession
from ews.auth.service import (
    MAX_FAILURES_PER_ACCOUNT,
    MAX_FAILURES_PER_ADDRESS,
    Role,
)
from ews.auth.service import create_user as add_user
from tests.conftest import Upstream

PASSWORD = "correct horse battery"  # noqa: S105 - test credential


async def make_user(
    db_session: AsyncSession, username: str, role: Role = "viewer"
) -> User:
    user = await add_user(db_session, username, PASSWORD, role, actor=None)
    await db_session.commit()
    return user


async def signed_in(
    client: AsyncClient, db_session: AsyncSession, username: str, role: Role
) -> User:
    """Create a user and sign the client in as them."""
    user = await make_user(db_session, username, role)
    response = await client.post(
        "/api/auth/login", json={"username": username, "password": PASSWORD}
    )
    assert response.status_code == 200
    return user


async def actions(db_session: AsyncSession, subject: str) -> list[str]:
    rows = await db_session.scalars(
        select(AuthEvent.action)
        .where(AuthEvent.subject == subject)
        .order_by(AuthEvent.id)
    )
    return list(rows)


class TestPasswords:
    async def test_are_stored_as_argon2id(self, db_session: AsyncSession) -> None:
        user = await make_user(db_session, "hasher")

        assert user.password_hash.startswith("$argon2id$")
        assert PASSWORD not in user.password_hash


class TestSignIn:
    """POST /api/auth/login and GET /api/auth/me"""

    async def test_sets_an_http_only_cookie_that_identifies_the_user(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await make_user(db_session, "amina", "reviewer")

        response = await client.post(
            "/api/auth/login", json={"username": "amina", "password": PASSWORD}
        )
        me = await client.get("/api/auth/me")

        assert response.status_code == 200
        cookie = response.headers["set-cookie"].lower()
        assert "httponly" in cookie
        assert "samesite=strict" in cookie
        assert me.json()["username"] == "amina"
        assert me.json()["role"] == "reviewer"
        assert "password_hash" not in me.json()
        assert await actions(db_session, "amina") == ["user_created", "sign_in"]

    async def test_stores_only_a_hash_of_the_token(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await signed_in(client, db_session, "bilal", "viewer")

        token = client.cookies["ews_session"]
        stored = await db_session.scalar(select(UserSession.token_hash))

        assert stored is not None
        assert token not in stored

    async def test_refuses_a_wrong_password_and_audits_it(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await make_user(db_session, "chen")

        response = await client.post(
            "/api/auth/login", json={"username": "chen", "password": "wrong"}
        )

        assert response.status_code == 401
        assert "ews_session" not in client.cookies
        assert await actions(db_session, "chen") == ["user_created", "sign_in_failed"]

    async def test_refuses_an_unknown_user_with_the_same_reply(
        self, client: AsyncClient
    ) -> None:
        response = await client.post(
            "/api/auth/login", json={"username": "nobody", "password": "wrong"}
        )

        assert response.status_code == 401
        assert response.json()["detail"] == "Wrong username or password."

    async def test_refuses_an_inactive_account(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        user = await make_user(db_session, "dara")
        user.active = False
        await db_session.commit()

        response = await client.post(
            "/api/auth/login", json={"username": "dara", "password": PASSWORD}
        )

        assert response.status_code == 401

    async def test_locks_an_account_after_repeated_failures(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await make_user(db_session, "erin")
        for _ in range(MAX_FAILURES_PER_ACCOUNT):
            await client.post(
                "/api/auth/login", json={"username": "erin", "password": "wrong"}
            )

        # Even the right password is refused until the window passes
        response = await client.post(
            "/api/auth/login", json={"username": "erin", "password": PASSWORD}
        )

        assert response.status_code == 429

    async def test_limits_failures_from_one_address(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await make_user(db_session, "farah")
        for n in range(MAX_FAILURES_PER_ADDRESS):
            await client.post(
                "/api/auth/login", json={"username": f"guess{n}", "password": "x"}
            )

        response = await client.post(
            "/api/auth/login", json={"username": "farah", "password": PASSWORD}
        )

        assert response.status_code == 429

    async def test_me_needs_a_session(self, client: AsyncClient) -> None:
        response = await client.get("/api/auth/me")

        assert response.status_code == 401


class TestSessions:
    async def test_expire_after_the_idle_timeout(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await signed_in(client, db_session, "gul", "viewer")
        await db_session.execute(
            update(UserSession).values(
                last_seen_at=dt.datetime.now(dt.UTC) - dt.timedelta(hours=2)
            )
        )
        await db_session.commit()

        response = await client.get("/api/auth/me")

        assert response.status_code == 401

    async def test_end_on_sign_out(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await signed_in(client, db_session, "hina", "viewer")
        token = client.cookies["ews_session"]

        response = await client.post("/api/auth/logout")
        # The token no longer works even if a copy of the cookie is replayed
        client.cookies["ews_session"] = token
        replayed = await client.get("/api/auth/me")

        assert response.status_code == 204
        assert replayed.status_code == 401
        assert (await actions(db_session, "hina"))[-1] == "sign_out"

    async def test_sign_out_without_a_session_is_harmless(
        self, client: AsyncClient
    ) -> None:
        response = await client.post("/api/auth/logout")

        assert response.status_code == 204


class TestUserAdmin:
    """GET/POST /api/users and PATCH /api/users/{id}"""

    async def test_admin_creates_and_lists_accounts(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await signed_in(client, db_session, "root", "admin")

        created = await client.post(
            "/api/users",
            json={"username": "ivan", "password": PASSWORD, "role": "reviewer"},
        )
        listed = await client.get("/api/users")

        assert created.status_code == 201
        assert created.json()["role"] == "reviewer"
        assert [u["username"] for u in listed.json()] == [
            "ivan",
            "root",
            "test-reviewer",
        ]
        assert await actions(db_session, "ivan") == ["user_created"]

    async def test_rejects_a_taken_username(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await signed_in(client, db_session, "root", "admin")
        body = {"username": "root", "password": PASSWORD, "role": "viewer"}

        response = await client.post("/api/users", json=body)

        assert response.status_code == 409

    async def test_rejects_a_short_password(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await signed_in(client, db_session, "root", "admin")
        body = {"username": "jo", "password": "short", "role": "viewer"}

        response = await client.post("/api/users", json=body)

        assert response.status_code == 422

    async def test_role_change_takes_effect_at_once_and_is_audited(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await signed_in(client, db_session, "root", "admin")
        kamran = await make_user(db_session, "kamran", "viewer")

        response = await client.patch(
            f"/api/users/{kamran.id}", json={"role": "reviewer"}
        )

        assert response.json()["role"] == "reviewer"
        event = await db_session.scalar(
            select(AuthEvent).where(
                AuthEvent.subject == "kamran", AuthEvent.action == "user_updated"
            )
        )
        assert event is not None
        assert event.detail == {"role": {"from": "viewer", "to": "reviewer"}}

    async def test_password_reset_ends_the_users_sessions(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        lina = await signed_in(client, db_session, "lina", "viewer")
        lina_token = client.cookies["ews_session"]
        client.cookies.clear()
        await signed_in(client, db_session, "root", "admin")

        await client.patch(
            f"/api/users/{lina.id}", json={"password": "a brand new password"}
        )
        client.cookies["ews_session"] = lina_token
        old = await client.get("/api/auth/me")

        assert old.status_code == 401

    async def test_deactivation_ends_the_users_sessions(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        mona = await signed_in(client, db_session, "mona", "viewer")
        mona_token = client.cookies["ews_session"]
        client.cookies.clear()
        await signed_in(client, db_session, "root", "admin")

        await client.patch(f"/api/users/{mona.id}", json={"active": False})
        client.cookies["ews_session"] = mona_token
        old = await client.get("/api/auth/me")

        assert old.status_code == 401

    async def test_an_admin_cannot_demote_or_deactivate_themselves(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        root = await signed_in(client, db_session, "root", "admin")

        demote = await client.patch(f"/api/users/{root.id}", json={"role": "viewer"})
        deactivate = await client.patch(f"/api/users/{root.id}", json={"active": False})

        assert demote.status_code == 409
        assert deactivate.status_code == 409

    async def test_unknown_user_is_404(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await signed_in(client, db_session, "root", "admin")

        response = await client.patch("/api/users/999999", json={"active": False})

        assert response.status_code == 404


class TestAudit:
    async def test_rows_cannot_be_changed_or_deleted(
        self, db_session: AsyncSession
    ) -> None:
        await make_user(db_session, "nadia")

        for statement in (
            "UPDATE auth_events SET action = 'x'",
            "DELETE FROM auth_events",
        ):
            with pytest.raises(DBAPIError, match="append-only"):
                async with db_session.begin_nested():
                    await db_session.execute(text(statement))


# Every route that changes state, and the least role it needs. None means open
# to anyone: signing in and out. A new state-changing route fails
# test_every_state_changing_route_is_listed until it is added here.
REQUIRED_ROLE: dict[tuple[str, str], Role | None] = {
    ("POST", "/api/auth/login"): None,
    ("POST", "/api/auth/logout"): None,
    ("POST", "/api/runs"): "admin",
    ("POST", "/api/users"): "admin",
    ("PATCH", "/api/users/{user_id}"): "admin",
    ("POST", "/api/review/alerts/{alert_id}/transitions"): "reviewer",
}
RANKS: list[Role] = ["viewer", "reviewer", "admin"]


class TestRouteRoles:
    def test_every_state_changing_route_is_listed(self, app: FastAPI) -> None:
        state_changing = {
            (method.upper(), path)
            for path, operations in app.openapi()["paths"].items()
            for method in operations
            if method != "get"
        }

        assert state_changing == set(REQUIRED_ROLE)

    @pytest.mark.parametrize(
        ("method", "path", "role"),
        [(m, p, r) for (m, p), r in REQUIRED_ROLE.items() if r is not None],
    )
    async def test_refuses_anyone_below_the_role(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
        upstream: Upstream,
        method: str,
        path: str,
        role: Role,
    ) -> None:
        url = path.replace("{user_id}", "1").replace("{alert_id}", "1")

        anonymous = await client.request(method, url, json={})
        assert anonymous.status_code == 401

        for lower in RANKS[: RANKS.index(role)]:
            client.cookies.clear()
            await signed_in(client, db_session, f"as-{lower}", lower)
            response = await client.request(method, url, json={})
            assert response.status_code == 403, (lower, response.text)

        assert upstream.calls == 0

    async def test_a_signed_in_admin_can_trigger_a_cycle(
        self, client: AsyncClient, db_session: AsyncSession, upstream: Upstream
    ) -> None:
        await signed_in(client, db_session, "root", "admin")

        response = await client.post("/api/runs")

        assert response.status_code == 201
        assert upstream.calls > 0
