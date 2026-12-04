"""Sign-in, sessions and account changes, each written to the audit.

Authentication sits behind these functions, so an OpenID Connect provider can
replace local accounts later without touching route code (ADR 0006).
"""

import datetime as dt
import hashlib
import secrets
from typing import Any, Literal

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ews.auth.models import AuthEvent, User, UserSession

Role = Literal["viewer", "reviewer", "admin"]
ROLE_RANK: dict[str, int] = {"viewer": 0, "reviewer": 1, "admin": 2}

# Failed sign-ins allowed in the window, per username and per address
MAX_FAILURES_PER_ACCOUNT = 5
MAX_FAILURES_PER_ADDRESS = 20
FAILURE_WINDOW = dt.timedelta(minutes=15)

# argon2-cffi's defaults are Argon2id at the RFC 9106 low-memory profile
_hasher = PasswordHasher()
# Verified against when the username is unknown, so the reply takes as long
_DUMMY_HASH = _hasher.hash("not-a-password")


class SignInRefusedError(Exception):
    """The username or password is wrong, or the account is inactive."""


class TooManyAttemptsError(Exception):
    """Too many failed sign-ins for this account or address; try later."""


def hash_password(password: str) -> str:
    """Hash a password with Argon2id."""
    return _hasher.hash(password)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def record(
    session: AsyncSession,
    action: str,
    subject: str,
    *,
    actor: User | None = None,
    address: str | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    """Add an audit event to the session; the caller commits."""
    session.add(
        AuthEvent(
            at=_now(),
            action=action,
            actor_id=actor.id if actor else None,
            subject=subject,
            address=address,
            detail=detail or {},
        )
    )


async def _recent_failures(session: AsyncSession, matching: ColumnElement[bool]) -> int:
    count = await session.scalar(
        select(func.count())
        .select_from(AuthEvent)
        .where(
            AuthEvent.action == "sign_in_failed",
            matching,
            AuthEvent.at > _now() - FAILURE_WINDOW,
        )
    )
    return count or 0


async def sign_in(
    session: AsyncSession, username: str, password: str, address: str | None
) -> tuple[User, str]:
    """Check the password and open a session.

    Returns:
        The user and the session token for the cookie. Only its hash is stored.

    Raises:
        TooManyAttemptsError: Recent failures for the username or address hit
            the limit; nothing is checked.
        SignInRefusedError: The credentials are wrong or the account inactive.
            The failure is committed to the audit.
    """
    account = await _recent_failures(session, AuthEvent.subject == username)
    if account >= MAX_FAILURES_PER_ACCOUNT:
        raise TooManyAttemptsError
    if address:
        from_address = await _recent_failures(session, AuthEvent.address == address)
        if from_address >= MAX_FAILURES_PER_ADDRESS:
            raise TooManyAttemptsError

    user = await session.scalar(select(User).where(User.username == username))
    try:
        _hasher.verify(user.password_hash if user else _DUMMY_HASH, password)
        if user is None or not user.active:
            raise VerificationError
    except VerificationError as error:
        record(session, "sign_in_failed", username, address=address)
        await session.commit()
        raise SignInRefusedError from error

    token = secrets.token_urlsafe(32)
    now = _now()
    session.add(
        UserSession(
            user_id=user.id,
            token_hash=_token_hash(token),
            created_at=now,
            last_seen_at=now,
        )
    )
    record(session, "sign_in", username, actor=user, address=address)
    if _hasher.check_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    await session.commit()
    return user, token


async def user_for_token(
    session: AsyncSession, token: str, idle: dt.timedelta
) -> User | None:
    """The active user a live session token belongs to, marking it used.

    A session is dead once revoked, or after ``idle`` without use.
    """
    now = _now()
    found = (
        await session.execute(
            select(UserSession, User)
            .join(User, User.id == UserSession.user_id)
            .where(
                UserSession.token_hash == _token_hash(token),
                UserSession.revoked_at.is_(None),
                UserSession.last_seen_at > now - idle,
                User.active.is_(True),
            )
        )
    ).first()
    if found is None:
        return None
    user_session, user = found
    user_session.last_seen_at = now
    await session.commit()
    return user


async def sign_out(session: AsyncSession, token: str, address: str | None) -> None:
    """Revoke the session the token opened, if it is still live."""
    found = (
        await session.execute(
            select(UserSession, User)
            .join(User, User.id == UserSession.user_id)
            .where(
                UserSession.token_hash == _token_hash(token),
                UserSession.revoked_at.is_(None),
            )
        )
    ).first()
    if found is None:
        return
    user_session, user = found
    user_session.revoked_at = _now()
    record(session, "sign_out", user.username, actor=user, address=address)
    await session.commit()


async def revoke_sessions(session: AsyncSession, user: User) -> None:
    """End every live session of the user; the caller commits."""
    await session.execute(
        update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=_now())
    )


async def create_user(
    session: AsyncSession,
    username: str,
    password: str,
    role: Role,
    actor: User | None,
    address: str | None = None,
) -> User:
    """Add an account and audit it; the caller commits."""
    user = User(
        username=username,
        password_hash=hash_password(password),
        role=role,
        active=True,
        created_at=_now(),
    )
    session.add(user)
    record(
        session,
        "user_created",
        username,
        actor=actor,
        address=address,
        detail={"role": role},
    )
    return user


async def update_user(
    session: AsyncSession,
    user: User,
    actor: User,
    address: str | None,
    *,
    role: Role | None = None,
    active: bool | None = None,
    password: str | None = None,
) -> None:
    """Change an account and audit it; the caller commits.

    A new password or deactivation ends the user's sessions. A role change
    needs no revocation: each request reads the role afresh.
    """
    detail: dict[str, Any] = {}
    if role is not None and role != user.role:
        detail["role"] = {"from": user.role, "to": role}
        user.role = role
    if active is not None and active != user.active:
        detail["active"] = active
        user.active = active
    if password is not None:
        detail["password_reset"] = True
        user.password_hash = hash_password(password)
    if not detail:
        return
    if "password_reset" in detail or detail.get("active") is False:
        await revoke_sessions(session, user)
    record(
        session,
        "user_updated",
        user.username,
        actor=actor,
        address=address,
        detail=detail,
    )
