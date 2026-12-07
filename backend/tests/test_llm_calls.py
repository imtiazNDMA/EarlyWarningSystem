"""Tests for the stored record of every model call a cycle makes."""

from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from ews.core.db import create_session_factory
from ews.core.settings import Settings
from ews.cycles.events import RunEventLog
from ews.cycles.models import LLMCallRecord, Run, RunEvent
from ews.cycles.service import run_cycle
from ews.sources.open_meteo import OpenMeteoForecastClient
from ews.sources.open_meteo_air_quality import OpenMeteoAirQualityClient
from tests.conftest import (
    Model,
    Upstream,
    draft_turn,
    llm_gateway_answering,
    model_turn,
    urdu_turn,
)
from tests.test_analyst import analysed_run, submit
from tests.test_cycles import wet_in_lahore


async def calls_of(session: AsyncSession, run_id: int) -> list[LLMCallRecord]:
    statement = (
        select(LLMCallRecord)
        .where(LLMCallRecord.run_id == run_id)
        .order_by(LLMCallRecord.id)
    )
    return list(await session.scalars(statement))


class TestStoredCalls:
    """Test cases for one row per model call"""

    async def test_every_call_of_a_cycle_has_a_row(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
        upstream: Upstream,
        model: Model,
    ) -> None:
        model.drafts = [draft_turn()]
        model.urdu = [urdu_turn()]

        finished = await analysed_run(client, upstream, model, submit())

        rows = await calls_of(db_session, finished["id"])
        assert [(row.node, row.outcome) for row in rows] == [
            ("analyse", "ok"),
            ("draft", "ok"),
            ("write_urdu", "ok"),
        ]
        first = rows[0]
        assert (first.district_id, first.provider, first.model) == (
            "lahore",
            "lm_studio",
            "qwen-test",
        )
        assert first.prompt_version == "analyst-v1"
        assert (first.prompt_tokens, first.completion_tokens, first.requests) == (
            100,
            20,
            1,
        )

    @pytest.mark.parametrize(
        ("reply", "outcome"),
        [
            (httpx.Response(503, json={"error": {"message": "busy"}}), "unavailable"),
            (httpx.Response(200, json={"nonsense": True}), "invalid_output"),
        ],
    )
    async def test_a_failed_call_has_a_row(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
        upstream: Upstream,
        model: Model,
        reply: httpx.Response,
        outcome: str,
    ) -> None:
        finished = await analysed_run(client, upstream, model, reply)

        rows = await calls_of(db_session, finished["id"])
        assert [row.outcome for row in rows if row.node == "analyse"] == [outcome]
        made = (model.requests, model.draft_requests, model.urdu_requests)
        assert len(rows) == sum(map(len, made))

    async def test_a_draft_that_is_not_an_alert_is_invalid_output(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
        upstream: Upstream,
        model: Model,
    ) -> None:
        model.drafts = [model_turn(content="not json")]

        finished = await analysed_run(client, upstream, model, submit())

        rows = await calls_of(db_session, finished["id"])
        drafted = [row for row in rows if row.node == "draft"]
        assert drafted
        assert {(row.outcome, row.requests) for row in drafted} == {
            ("invalid_output", 2)
        }

    async def test_a_call_cut_off_by_the_time_budget_is_a_timeout(
        self,
        app: FastAPI,
        client: AsyncClient,
        db_session: AsyncSession,
        upstream: Upstream,
        model: Model,
    ) -> None:
        app.state.settings.analyst_time_budget_seconds = 0.05
        model.delay = 0.5

        finished = await analysed_run(client, upstream, model, submit())

        rows = await calls_of(db_session, finished["id"])
        assert [row.outcome for row in rows if row.node == "analyse"] == ["timeout"]


class TestCallsOutliveARollback:
    """Test cases for call rows on their own connections, with real commits"""

    async def test_a_run_that_fails_after_the_model_keeps_its_calls(
        self, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        upstream = Upstream()
        upstream.payload_for = wet_in_lahore
        model = Model()
        model.loaded = True
        model.turns = [submit()]
        open_session = create_session_factory(engine)

        async def fail(*_: Any) -> None:
            raise RuntimeError("lifecycle broke")

        monkeypatch.setattr("ews.cycles.service.apply_plan", fail)
        run_id = None
        try:
            async with (
                httpx.AsyncClient(
                    transport=httpx.MockTransport(upstream.handle)
                ) as http,
                open_session() as session,
            ):
                with pytest.raises(RuntimeError):
                    await run_cycle(
                        session,
                        OpenMeteoForecastClient(http, base_url="https://weather.test"),
                        OpenMeteoAirQualityClient(http, base_url="https://air.test"),
                        Settings(_env_file=None),
                        trigger="manual",
                        events=RunEventLog(open_session),
                        gateway=llm_gateway_answering(model.handle),
                    )

            async with open_session() as session:
                run_id = await session.scalar(select(Run.id))
                assert run_id is not None
                rows = await calls_of(session, run_id)

            assert "analyse" in {row.node for row in rows}
        finally:
            # These rows were really committed, so the usual rollback misses them
            async with open_session() as session:
                for table in (LLMCallRecord, RunEvent):
                    await session.execute(delete(table))
                await session.execute(delete(Run))
                await session.commit()
