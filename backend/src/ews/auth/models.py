"""ORM models for accounts, their sessions and the authentication audit."""

import datetime as dt
from typing import Any

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Identity, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ews.core.db import Base


class User(Base):
    """A person who signs in. Accounts are made by an admin, never by sign-up."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    # Argon2id, in the encoded form that carries its own parameters and salt
    password_hash: Mapped[str] = mapped_column(String(200))
    # viewer, reviewer or admin
    role: Mapped[str] = mapped_column(String(20))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class UserSession(Base):
    """A signed-in browser. Only a hash of its token is stored."""

    __tablename__ = "user_sessions"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    # SHA-256 of the cookie's token, hex
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class AuthEvent(Base):
    """One sign-in, sign-out or account change. The table refuses updates and
    deletes, so the record can only grow."""

    __tablename__ = "auth_events"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), index=True)
    # sign_in, sign_in_failed, sign_out, user_created, user_updated
    action: Mapped[str] = mapped_column(String(30))
    # Who acted; None for a failed sign-in or the bootstrap command
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    # The account acted on, or the username tried in a failed sign-in
    subject: Mapped[str] = mapped_column(String(64), index=True)
    address: Mapped[str | None] = mapped_column(String(64), index=True)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
