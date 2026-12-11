"""Tests for the health endpoint."""

import datetime as dt
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.pool import NullPool

from ews.api.app import create_app
from ews.api.dependencies import get_llm_gateway, get_session
from ews.core.db import create_engine
from ews.core.settings import Settings
from ews.cycles.models import Run
from tests.conftest import Model, llm_gateway_answering

# Nothing listens on port 1, so connections are refused immediately
UNREACHABLE_DATABASE_URL = "postgresql+asyncpg://ews:ews@127.0.0.1:1/ews"


class TestProbes:
    async def test_liveness_does_not_resolve_dependency_checks(self) -> None:
        app = create_app(Settings(_env_file=None))

        def unexpected_dependency() -> None:
            pytest.fail("Liveness must not resolve a database or model dependency")

        app.dependency_overrides[get_session] = unexpected_dependency
        app.dependency_overrides[get_llm_gateway] = unexpected_dependency
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/api/health/live")

        assert response.status_code == 200
        assert response.json() == {"status": "alive"}

    @pytest.mark.parametrize("database_up", [True, False])
    async def test_readiness_requires_only_the_database(
        self, database_up: bool
    ) -> None:
        app = create_app(Settings(_env_file=None))

        class Database:
            async def execute(self, _query: object) -> None:
                if not database_up:
                    raise OSError("database unreachable")

        def unexpected_model() -> None:
            pytest.fail("Readiness must not resolve the model dependency")

        app.dependency_overrides[get_session] = Database
        app.dependency_overrides[get_llm_gateway] = unexpected_model
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/api/health/ready")

        assert response.status_code == (200 if database_up else 503)
        assert response.json() == {"status": "ready" if database_up else "not_ready"}


class TestHealth:
    """Test cases for GET /api/health"""

    async def test_reports_healthy_when_database_is_reachable(
        self, client: AsyncClient, model: Model
    ) -> None:
        model.loaded = True

        response = await client.get("/api/health")

        assert response.status_code == 200
        assert response.json() == {
            "status": "healthy",
            "checks": {
                "database": {"status": "pass", "message": "reachable"},
                "llm": {"status": "pass", "message": "lm_studio: qwen-test is loaded"},
            },
            "cycles": {
                "last_run_at": None,
                "last_status": None,
                "last_success_at": None,
                "failures_last_24h": 0,
                "overdue": False,
            },
        }

    async def test_stays_healthy_when_the_llm_provider_is_down(
        self, app: FastAPI
    ) -> None:
        def refuse(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("connection refused", request=request)

        app.dependency_overrides[get_llm_gateway] = lambda: llm_gateway_answering(
            refuse
        )

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/api/health")

        body = response.json()
        assert response.status_code == 200
        assert body["status"] == "healthy"
        assert body["checks"]["llm"] == {
            "status": "fail",
            "message": "lm_studio: unreachable",
        }

    async def test_reports_unhealthy_when_database_is_unreachable(
        self, app: FastAPI
    ) -> None:
        engine = create_engine(UNREACHABLE_DATABASE_URL, poolclass=NullPool)

        async def unreachable_session() -> AsyncIterator[AsyncSession]:
            async with AsyncSession(engine) as session:
                yield session

        app.dependency_overrides[get_session] = unreachable_session

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/api/health")

        body = response.json()
        assert response.status_code == 503
        assert body["status"] == "unhealthy"
        assert body["checks"]["database"]["status"] == "fail"

    async def test_reports_recent_cycle_statistics(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        now = dt.datetime.now(dt.UTC)
        succeeded_at = now - dt.timedelta(hours=2)
        db_session.add_all(
            [
                Run(
                    trigger="scheduled",
                    status="failed",
                    started_at=now - dt.timedelta(hours=30),
                    finished_at=now - dt.timedelta(hours=30),
                ),
                Run(
                    trigger="scheduled",
                    status="succeeded",
                    started_at=succeeded_at - dt.timedelta(minutes=5),
                    finished_at=succeeded_at,
                ),
                Run(
                    trigger="scheduled",
                    status="failed",
                    started_at=now - dt.timedelta(hours=1),
                    finished_at=now - dt.timedelta(hours=1),
                ),
            ]
        )
        await db_session.commit()

        cycles = (await client.get("/api/health")).json()["cycles"]

        assert cycles["last_status"] == "failed"
        assert dt.datetime.fromisoformat(cycles["last_success_at"]) == succeeded_at
        # The failure 30 hours ago is outside the window
        assert cycles["failures_last_24h"] == 1
        assert cycles["overdue"] is False

    async def test_flags_an_overdue_schedule(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        # Interval (3 h) plus timeout (1 h) has passed with no new cycle
        db_session.add(
            Run(
                trigger="scheduled",
                status="succeeded",
                started_at=dt.datetime.now(dt.UTC) - dt.timedelta(hours=5),
            )
        )
        await db_session.commit()

        cycles = (await client.get("/api/health")).json()["cycles"]

        assert cycles["overdue"] is True
