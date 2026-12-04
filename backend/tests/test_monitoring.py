"""Tests for the staff monitoring overview: admin only, each panel on its own."""

import datetime as dt

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from ews.api.dependencies import get_llm_gateway
from ews.auth.service import Role
from ews.cycles.models import Run
from tests.conftest import Model, llm_gateway_answering
from tests.test_auth import signed_in

OVERVIEW = "/api/monitoring/overview"


def finished_run(status: str, minutes_ago: int) -> Run:
    started = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=minutes_ago)
    return Run(
        trigger="scheduled",
        status=status,
        started_at=started,
        finished_at=started + dt.timedelta(minutes=2),
        district_count=160,
        signal_count=3,
        error="Open-Meteo answered 503" if status == "failed" else None,
    )


class TestAccess:
    async def test_refuses_anyone_signed_out(self, client: AsyncClient) -> None:
        assert (await client.get(OVERVIEW)).status_code == 401

    @pytest.mark.parametrize("role", ["viewer", "reviewer"])
    async def test_refuses_anyone_below_admin(
        self, client: AsyncClient, db_session: AsyncSession, role: Role
    ) -> None:
        await signed_in(client, db_session, f"as-{role}", role)

        assert (await client.get(OVERVIEW)).status_code == 403


class TestOverview:
    async def test_a_failed_model_probe_leaves_the_cycle_results_in_view(
        self, app: FastAPI, db_session: AsyncSession
    ) -> None:
        def refuse(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("connection refused", request=request)

        app.dependency_overrides[get_llm_gateway] = lambda: llm_gateway_answering(
            refuse
        )
        db_session.add(finished_run("succeeded", minutes_ago=10))
        await db_session.flush()

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            await signed_in(client, db_session, "root", "admin")
            response = await client.get(OVERVIEW)

        assert response.status_code == 200
        body = response.json()
        assert body["api"]["status"] == "ok"
        assert body["database"]["status"] == "ok"
        assert body["model"] == {
            "status": "unavailable",
            "summary": "lm_studio: unreachable",
        }
        cycles = body["cycles"]
        assert cycles["status"] == "ok"
        assert cycles["last_run"]["status"] == "succeeded"
        assert cycles["last_run"]["signal_count"] == 3
        assert cycles["last_success_at"] is not None

    async def test_says_when_no_cycle_has_run(
        self, client: AsyncClient, db_session: AsyncSession, model: Model
    ) -> None:
        model.loaded = True
        await signed_in(client, db_session, "root", "admin")

        body = (await client.get(OVERVIEW)).json()

        assert body["model"]["status"] == "ok"
        assert body["cycles"]["status"] == "no_samples"
        assert body["cycles"]["last_run"] is None
        assert body["cycles"]["recent"] == []

    async def test_a_failed_latest_cycle_is_failing_with_its_error(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        db_session.add(finished_run("succeeded", minutes_ago=90))
        db_session.add(finished_run("failed", minutes_ago=10))
        await db_session.flush()
        await signed_in(client, db_session, "root", "admin")

        cycles = (await client.get(OVERVIEW)).json()["cycles"]

        assert cycles["status"] == "failing"
        assert cycles["summary"] == "Open-Meteo answered 503"
        assert [run["status"] for run in cycles["recent"]] == ["failed", "succeeded"]
        assert cycles["failures_last_24h"] == 1

    async def test_reports_the_schedule(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await signed_in(client, db_session, "root", "admin")

        schedule = (await client.get(OVERVIEW)).json()["schedule"]

        assert set(schedule) == {
            "status",
            "summary",
            "interval_minutes",
            "next_run_at",
            "overdue",
        }
