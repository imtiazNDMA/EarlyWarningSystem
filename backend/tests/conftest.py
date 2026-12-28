"""Shared fixtures: a disposable database per run and a rolled-back session per test."""

import asyncio
import copy
import datetime as dt
import itertools
import json
import os
import uuid
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import asyncpg
import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from sqlalchemy.pool import NullPool

from ews.api.app import create_app
from ews.api.dependencies import (
    get_air_quality_client,
    get_forecast_client,
    get_llm_gateway,
    get_session,
    get_session_factory,
)
from ews.auth.models import User
from ews.auth.service import hash_password
from ews.core.db import create_engine
from ews.core.settings import Settings
from ews.cycles.events import SessionFactory
from ews.districts.registry import sync_districts
from ews.llm.gateway import LLMGateway
from ews.sources.open_meteo import OpenMeteoForecastClient
from ews.sources.open_meteo_air_quality import OpenMeteoAirQualityClient
from ews.sources.transport import RetryPolicy
from ews.sources.usage import ApiRequestLog

BACKEND_ROOT = Path(__file__).resolve().parent.parent

# Server used to create the disposable database; the user needs CREATEDB
ADMIN_URL = os.getenv(
    "EWS_TEST_ADMIN_DATABASE_URL", "postgresql://ews:ews@localhost:5434/postgres"
)

ADMIN_TOKEN = "test-admin-token"  # noqa: S105 - not a real credential

# One location of a real Open-Meteo response: three calm days in Lahore
RECORDED_FORECAST: dict[str, Any] = json.loads(
    (BACKEND_ROOT / "tests/fixtures/open_meteo_forecast_two_locations.json").read_text(
        encoding="utf-8"
    )
)[0]
RECORDED_AIR_QUALITY: dict[str, Any] = json.loads(
    (BACKEND_ROOT / "tests/fixtures/open_meteo_air_quality_lahore.json").read_text(
        encoding="utf-8"
    )
)
CALM_AIR_QUALITY = copy.deepcopy(RECORDED_AIR_QUALITY)
CALM_AIR_QUALITY["hourly"]["pm2_5"] = [0.0 for _ in CALM_AIR_QUALITY["hourly"]["pm2_5"]]


# LM Studio's model listing with one model loaded
LOADED_MODELS = {"data": [{"id": "qwen-test", "type": "llm", "state": "loaded"}]}

_call_ids = itertools.count(1)


def tool_call(name: str, **arguments: Any) -> dict[str, Any]:
    """One tool call as a model writes it in an assistant message."""
    return {
        "id": f"call_{next(_call_ids)}",
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


def model_turn(*tool_calls: dict[str, Any], content: str = "") -> dict[str, Any]:
    """A chat-completions response in which the model calls the given tools."""
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = list(tool_calls)
    return {
        "model": "qwen-test",
        "choices": [{"message": message}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 20},
    }


def draft_turn(
    headline: str = "Severe heavy rain alert for Lahore",
    body: str = "Rainfall is forecast to peak at 120 mm on 9 October.",
    instructions: str = "Avoid low-lying areas and stream crossings.",
) -> dict[str, Any]:
    """A chat-completions response in which the model returns an alert draft."""
    draft = {"headline": headline, "body": body, "instructions": instructions}
    return model_turn(content=json.dumps(draft))


def urdu_turn(
    headline: str = "لاہور کے لیے شدید بارش کا انتباہ",
    body: str = "9 اکتوبر کو بارش 120 ملی میٹر تک پہنچنے کی پیش گوئی ہے۔",
    instructions: str = "نشیبی علاقوں اور ندی نالوں سے دور رہیں۔",
) -> dict[str, Any]:
    """A chat-completions response giving the Urdu of ``draft_turn``'s alert."""
    urdu = {"headline": headline, "body": body, "instructions": instructions}
    return model_turn(content=json.dumps(urdu, ensure_ascii=False))


ModelTurn = dict[str, Any] | httpx.Response


class Model:
    """Stand-in for the language model: scripted turns, and a record of requests.

    No model is loaded until a test says so, so cycles run without the analyst
    unless a test is about it.
    """

    def __init__(self) -> None:
        self.loaded = False
        # The analyst's turns, played in order; the last one repeats
        self.turns: list[ModelTurn] = []
        # The drafter's replies, played the same way. With none scripted the
        # model fails those requests, so alerts keep their rule-based wording
        self.drafts: list[ModelTurn] = []
        # The Urdu writer's replies, played the same way. With none scripted
        # the model fails those requests, so alerts are published in English
        self.urdu: list[ModelTurn] = []
        # Seconds to wait before answering a chat request
        self.delay = 0.0
        self.requests: list[dict[str, Any]] = []
        self.draft_requests: list[dict[str, Any]] = []
        self.urdu_requests: list[dict[str, Any]] = []

    async def handle(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200, json=LOADED_MODELS if self.loaded else {"data": []}
            )
        body = json.loads(request.content)
        # Only the analyst's requests offer tools
        if "tools" in body:
            self.requests.append(body)
            script = self.turns
        # Only the Urdu writer's instructions mention the language
        elif any(
            message["role"] == "system" and "Urdu" in message["content"]
            for message in body["messages"]
        ):
            self.urdu_requests.append(body)
            script = self.urdu
        else:
            self.draft_requests.append(body)
            script = self.drafts
        if self.delay:
            await asyncio.sleep(self.delay)
        if not script:
            return httpx.Response(503, json={"error": {"message": "no script"}})
        turn = script.pop(0) if len(script) > 1 else script[0]
        return (
            turn if isinstance(turn, httpx.Response) else httpx.Response(200, json=turn)
        )


def llm_gateway_answering(
    handler: Callable[[httpx.Request], Any],
) -> LLMGateway:
    """A default-configured gateway whose HTTP calls are answered by the handler."""
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return LLMGateway.from_settings(Settings(_env_file=None), http)


async def _no_wait(_seconds: float) -> None:
    """Retries in tests happen at once."""


NO_WAIT = RetryPolicy(sleep=_no_wait)


def _recorded_hourly() -> dict[str, Any]:
    """48 plausible hours for Lahore from 8 Oct 2026, daylight 07:00-17:00."""
    hours = range(48)
    return {
        "latitude": 31.46,
        "longitude": 74.36,
        "hourly": {
            "time": [f"2026-10-{8 + h // 24:02d}T{h % 24:02d}:00" for h in hours],
            "temperature_2m": [24.0 + 6 * ((h % 24) in range(10, 17)) for h in hours],
            "precipitation": [0.4 if (h % 24) in (15, 16) else 0.0 for h in hours],
            "snowfall": [0.0 for _ in hours],
            "precipitation_probability": [
                60 if (h % 24) in (15, 16) else 5 for h in hours
            ],
            "weather_code": [61 if (h % 24) in (15, 16) else 1 for h in hours],
            "cloud_cover": [80 if (h % 24) in (14, 15, 16, 17) else 10 for h in hours],
            "wind_speed_10m": [8.0 for _ in hours],
            "wind_direction_10m": [270 for _ in hours],
            "wind_gusts_10m": [18.0 for _ in hours],
            "is_day": [1 if 7 <= (h % 24) < 17 else 0 for h in hours],
        },
    }


RECORDED_HOURLY: dict[str, Any] = _recorded_hourly()


class Upstream:
    """Stand-in for Open-Meteo: counts calls and can be told how to answer."""

    def __init__(self) -> None:
        self.calls = 0
        self.requests: list[httpx.Request] = []
        self.failing = False
        # (lat, lon) as sent -> payload; None answers with the recorded forecast
        self.payload_for: Callable[[str, str], dict[str, Any]] | None = None
        self.air_quality: Upstream | None = None
        self.fail_on_call: int | None = None
        # Every call from this one on fails, so retries cannot recover
        self.fail_from_call: int | None = None

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        self.requests.append(request)
        failing_from = (
            self.fail_from_call is not None and self.calls >= self.fail_from_call
        )
        if self.failing or self.calls == self.fail_on_call or failing_from:
            body = {"error": True, "reason": "unavailable"}
            return httpx.Response(503, json=body)
        recorded = (
            RECORDED_HOURLY if "hourly" in request.url.params else RECORDED_FORECAST
        )
        latitudes = request.url.params["latitude"].split(",")
        longitudes = request.url.params["longitude"].split(",")
        payloads = [
            self.payload_for(lat, lon) if self.payload_for else recorded
            for lat, lon in zip(latitudes, longitudes, strict=True)
        ]
        # Open-Meteo sends a bare object for one location, a list for several
        body_out: Any = payloads[0] if len(payloads) == 1 else payloads
        return httpx.Response(200, json=body_out)


def run_migrations(database_url: str) -> None:
    """Apply every Alembic migration to the given database."""
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    config.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(config, "head")


async def load_reference_data(database_url: str) -> None:
    """Commit the district registry, which every test may read but none changes."""
    engine = create_engine(database_url, poolclass=NullPool)
    try:
        async with AsyncSession(engine) as session:
            await sync_districts(session)
            await session.commit()
    finally:
        await engine.dispose()


@pytest.fixture(scope="session")
async def database_url() -> AsyncIterator[str]:
    """Create a uniquely named, migrated database and drop it after the run."""
    name = f"ews_test_{uuid.uuid4().hex[:12]}"

    admin = await asyncpg.connect(ADMIN_URL)
    try:
        await admin.execute(f'CREATE DATABASE "{name}"')
    finally:
        await admin.close()

    base = ADMIN_URL.rsplit("/", 1)[0].replace("postgresql://", "postgresql+asyncpg://")
    url = f"{base}/{name}"
    try:
        # Alembic's async env starts its own event loop, so run it off this one
        await asyncio.to_thread(run_migrations, url)
        await load_reference_data(url)
        yield url
    finally:
        admin = await asyncpg.connect(ADMIN_URL)
        try:
            await admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        finally:
            await admin.close()


@pytest.fixture(scope="session")
async def engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    """Engine for the disposable database."""
    engine = create_engine(database_url, poolclass=NullPool)
    yield engine
    await engine.dispose()


@pytest.fixture
async def db_session(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """Session whose work is rolled back, so no test sees another's data."""
    async with engine.connect() as connection:
        transaction = await connection.begin()
        session = AsyncSession(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()


@pytest.fixture
def open_session(db_session: AsyncSession) -> SessionFactory:
    """Factory for further sessions on the test's connection.

    What they write is rolled back with everything else. Unlike sessions on
    their own connections, their commits are also undone when the test's main
    session rolls back.
    """

    def open_session() -> AsyncSession:
        return AsyncSession(
            bind=db_session.bind,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )

    return open_session


@pytest.fixture
def model() -> Model:
    """The stand-in language model the application's gateway talks to."""
    return Model()


# Every test app has this reviewer, so tests can approve drafts as a person would
REVIEWER = "test-reviewer"
REVIEWER_PASSWORD = "reviewer password"  # noqa: S105 - test credential
# Hashed once: Argon2id is slow by design
_REVIEWER_HASH = hash_password(REVIEWER_PASSWORD)


async def approve_drafts(client: AsyncClient) -> None:
    """Sign in as the test reviewer, approve every draft awaiting review, and
    sign out again."""
    signed_in = await client.post(
        "/api/auth/login",
        json={"username": REVIEWER, "password": REVIEWER_PASSWORD},
    )
    assert signed_in.status_code == 200
    queue = await client.get("/api/review/queue", params={"limit": 500})
    for draft in queue.json():
        approved = await client.post(
            f"/api/review/alerts/{draft['id']}/transitions",
            json={"action": "approve"},
        )
        assert approved.status_code == 200, approved.text
    await client.post("/api/auth/logout")


async def drafts(client: AsyncClient, status: str) -> list[dict[str, Any]]:
    """The drafts in one review state, oldest first, as the test reviewer sees them."""
    signed_in = await client.post(
        "/api/auth/login",
        json={"username": REVIEWER, "password": REVIEWER_PASSWORD},
    )
    assert signed_in.status_code == 200
    response = await client.get("/api/review/queue", params={"status": status})
    await client.post("/api/auth/logout")
    assert response.status_code == 200
    found: list[dict[str, Any]] = response.json()
    return found


@pytest.fixture
async def app(
    database_url: str,
    db_session: AsyncSession,
    open_session: SessionFactory,
    model: Model,
) -> FastAPI:
    """Application wired to the test's rolled-back session."""
    db_session.add(
        User(
            username=REVIEWER,
            password_hash=_REVIEWER_HASH,
            role="reviewer",
            active=True,
            created_at=dt.datetime.now(dt.UTC),
        )
    )
    await db_session.commit()
    settings = Settings(
        environment="test",
        database_url=database_url,
        admin_token=ADMIN_TOKEN,
        run_events_poll_seconds=0.01,
        # The recorded forecast covers three days
        forecast_days=3,
        # The test client speaks plain HTTP, which never carries Secure cookies
        session_cookie_secure=False,
    )
    app = create_app(settings)

    async def override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_session_factory] = lambda: open_session
    gateway = llm_gateway_answering(model.handle)
    app.dependency_overrides[get_llm_gateway] = lambda: gateway
    return app


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    """HTTP client that calls the application in-process."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.fixture
async def upstream(
    app: FastAPI, open_session: SessionFactory
) -> AsyncIterator[Upstream]:
    """Route the application's forecast client to a stand-in for Open-Meteo."""
    upstream = Upstream()
    transport = httpx.MockTransport(upstream.handle)
    air_upstream = Upstream()
    air_upstream.payload_for = lambda _lat, _lon: CALM_AIR_QUALITY
    air_transport = httpx.MockTransport(air_upstream.handle)
    async with (
        httpx.AsyncClient(transport=transport) as http,
        httpx.AsyncClient(transport=air_transport) as air_http,
    ):
        requests = ApiRequestLog(open_session, caller="api")
        forecast_client = OpenMeteoForecastClient(
            http, base_url="https://weather.test", retry=NO_WAIT, log=requests
        )
        air_quality_client = OpenMeteoAirQualityClient(
            air_http, base_url="https://air.test", retry=NO_WAIT, log=requests
        )
        app.dependency_overrides[get_forecast_client] = lambda: forecast_client
        app.dependency_overrides[get_air_quality_client] = lambda: air_quality_client
        upstream.air_quality = air_upstream
        yield upstream
