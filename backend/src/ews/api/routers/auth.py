"""Sign-in, sign-out and account management.

There is no self-registration and no route that changes the audit: an admin
creates accounts, and every sign-in and account change is recorded (ADR 0006).
"""

import datetime as dt
from typing import Annotated

from fastapi import APIRouter, Cookie, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ews.api.dependencies import (
    SESSION_COOKIE,
    AdminDep,
    SessionDep,
    SettingsDep,
    SignedInUserDep,
    client_address,
)
from ews.auth.models import User
from ews.auth.service import (
    Role,
    SignInRefusedError,
    TooManyAttemptsError,
    create_user,
    sign_in,
    sign_out,
    update_user,
)

router = APIRouter(tags=["auth"])

Password = Annotated[str, Field(min_length=12, max_length=256)]


class SignIn(BaseModel):
    """A username and password."""

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class UserOut(BaseModel):
    """An account, without its password."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    role: Role
    active: bool
    created_at: dt.datetime


class NewUser(BaseModel):
    """An account for an admin to create."""

    username: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")
    password: Password
    role: Role


class UserChange(BaseModel):
    """Changes an admin makes to an account; omitted fields stay as they are."""

    role: Role | None = None
    active: bool | None = None
    # Resets the password and ends the user's sessions
    password: Password | None = None


@router.post(
    "/auth/login",
    responses={
        status.HTTP_401_UNAUTHORIZED: {"description": "Wrong username or password"},
        status.HTTP_429_TOO_MANY_REQUESTS: {"description": "Too many failed sign-ins"},
    },
)
async def login(
    body: SignIn,
    request: Request,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
) -> UserOut:
    """Sign in and receive the session cookie."""
    try:
        user, token = await sign_in(
            session, body.username, body.password, client_address(request)
        )
    except TooManyAttemptsError as error:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many failed sign-ins. Try again in 15 minutes.",
        ) from error
    except SignInRefusedError as error:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Wrong username or password."
        ) from error
    response.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite="strict",
        path="/api",
    )
    return UserOut.model_validate(user)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    response: Response,
    session: SessionDep,
    ews_session: Annotated[str | None, Cookie()] = None,
) -> None:
    """End this browser's session. Safe to call when signed out."""
    if ews_session:
        await sign_out(session, ews_session, client_address(request))
    response.delete_cookie(SESSION_COOKIE, path="/api")


@router.get(
    "/auth/me",
    responses={status.HTTP_401_UNAUTHORIZED: {"description": "Not signed in"}},
)
async def me(user: SignedInUserDep) -> UserOut:
    """The signed-in user."""
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in first.")
    return UserOut.model_validate(user)


@router.get("/users")
async def list_users(session: SessionDep, _admin: AdminDep) -> list[UserOut]:
    """Every account, by username. Admin only."""
    users = await session.scalars(select(User).order_by(User.username))
    return [UserOut.model_validate(user) for user in users]


@router.post(
    "/users",
    status_code=status.HTTP_201_CREATED,
    responses={status.HTTP_409_CONFLICT: {"description": "Username taken"}},
)
async def add_user(
    body: NewUser, request: Request, session: SessionDep, admin: AdminDep
) -> UserOut:
    """Create an account. Admin only."""
    user = await create_user(
        session,
        body.username,
        body.password,
        body.role,
        admin,
        client_address(request),
    )
    try:
        await session.commit()
    except IntegrityError as error:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Username taken.") from error
    return UserOut.model_validate(user)


@router.patch(
    "/users/{user_id}",
    responses={
        status.HTTP_404_NOT_FOUND: {"description": "No such user"},
        status.HTTP_409_CONFLICT: {
            "description": "An admin cannot demote or deactivate themselves"
        },
    },
)
async def change_user(
    user_id: int,
    body: UserChange,
    request: Request,
    session: SessionDep,
    admin: AdminDep,
) -> UserOut:
    """Change an account's role, active state or password. Admin only."""
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such user.")
    # Guards against locking every admin out
    if user.id == admin.id and (
        (body.role is not None and body.role != "admin") or body.active is False
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "You cannot demote or deactivate yourself."
        )
    await update_user(
        session,
        user,
        admin,
        client_address(request),
        role=body.role,
        active=body.active,
        password=body.password,
    )
    await session.commit()
    return UserOut.model_validate(user)
