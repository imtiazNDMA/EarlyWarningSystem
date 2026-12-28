"""Request-scoped dependencies shared by the routers."""

import datetime as dt
import secrets
from collections.abc import AsyncIterator, Callable
from typing import Annotated

from fastapi import Cookie, Depends, Header, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from ews.api.prometheus import PrometheusClient
from ews.auth.models import User
from ews.auth.service import ROLE_RANK, Role, user_for_token
from ews.core.settings import Settings
from ews.cycles.events import RunEventLog, SessionFactory
from ews.llm.gateway import LLMGateway
from ews.sources.open_meteo import OpenMeteoForecastClient
from ews.sources.open_meteo_air_quality import OpenMeteoAirQualityClient


def get_app_settings(request: Request) -> Settings:
    """Return the settings the application was created with."""
    settings: Settings = request.app.state.settings
    return settings


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Yield a database session for the duration of one request."""
    async with request.app.state.session_factory() as session:
        yield session


def get_session_factory(request: Request) -> SessionFactory:
    """Return the factory for sessions that are not tied to one request."""
    factory: SessionFactory = request.app.state.session_factory
    return factory


def get_forecast_client(request: Request) -> OpenMeteoForecastClient:
    """Return the forecast client opened at application start-up."""
    client: OpenMeteoForecastClient = request.app.state.forecast_client
    return client


def get_air_quality_client(request: Request) -> OpenMeteoAirQualityClient:
    """Return the air-quality client opened at application start-up."""
    client: OpenMeteoAirQualityClient = request.app.state.air_quality_client
    return client


def get_llm_gateway(request: Request) -> LLMGateway:
    """Return the LLM gateway opened at application start-up."""
    gateway: LLMGateway = request.app.state.llm_gateway
    return gateway


def get_prometheus(request: Request) -> PrometheusClient | None:
    """The Prometheus query client, or None when no server is configured."""
    client: PrometheusClient | None = request.app.state.prometheus
    return client


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
PrometheusDep = Annotated[PrometheusClient | None, Depends(get_prometheus)]


SessionDep = Annotated[AsyncSession, Depends(get_session)]

SESSION_COOKIE = "ews_session"


def client_address(request: Request) -> str | None:
    """The caller's address, as the proxy reported it."""
    return request.client.host if request.client else None


async def signed_in_user(
    session: SessionDep,
    settings: SettingsDep,
    ews_session: Annotated[str | None, Cookie()] = None,
) -> User | None:
    """The user whose live session cookie came with the request, if any."""
    if not ews_session:
        return None
    idle = dt.timedelta(minutes=settings.session_idle_minutes)
    return await user_for_token(session, ews_session, idle)


SignedInUserDep = Annotated[User | None, Depends(signed_in_user)]


def require_role(role: Role) -> Callable[[User | None], User]:
    """A dependency that admits signed-in users holding at least ``role``."""

    def check(user: SignedInUserDep) -> User:
        if user is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in first.")
        if ROLE_RANK[user.role] < ROLE_RANK[role]:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, f"The {role} role is required."
            )
        return user

    return check


AdminDep = Annotated[User, Depends(require_role("admin"))]


def require_admin(
    settings: SettingsDep,
    user: SignedInUserDep,
    x_admin_token: Annotated[str | None, Header()] = None,
) -> None:
    """Admit a machine carrying the admin token, or a signed-in admin."""
    token_ok = bool(settings.admin_token) and secrets.compare_digest(
        (x_admin_token or "").encode(), (settings.admin_token or "").encode()
    )
    if token_ok or (user is not None and user.role == "admin"):
        return
    if user is not None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "The admin role is required.")
    if not settings.admin_token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Admin actions are disabled: no admin token is configured.",
        )
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Sign in as an admin, or send a valid admin token.",
    )


ForecastClientDep = Annotated[OpenMeteoForecastClient, Depends(get_forecast_client)]
SessionFactoryDep = Annotated[SessionFactory, Depends(get_session_factory)]


def get_run_event_log(open_session: SessionFactoryDep) -> RunEventLog:
    """Return the log that monitoring cycles record their events in."""
    return RunEventLog(open_session)


RunEventLogDep = Annotated[RunEventLog, Depends(get_run_event_log)]
AirQualityClientDep = Annotated[
    OpenMeteoAirQualityClient, Depends(get_air_quality_client)
]
LLMGatewayDep = Annotated[LLMGateway, Depends(get_llm_gateway)]
