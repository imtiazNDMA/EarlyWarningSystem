"""Tests for the record of each physical request to the model, and its report."""

import asyncio
import datetime as dt
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ews.core.settings import Settings
from ews.cycles.events import RunEventLog, SessionFactory
from ews.llm.gateway import LLMCall, LLMError, LLMGateway
from tests.conftest import model_turn
from tests.test_auth import signed_in
from tests.test_monitoring import finished_run

LLM = "/api/monitoring/llm"


class Answer(BaseModel):
    word: str


async def no_wait(_seconds: float) -> None:
    pass


def without_usage(content: str) -> dict[str, Any]:
    turn = model_turn(content=content)
    del turn["usage"]
    return turn


async def call_with(*replies: httpx.Response | Exception) -> LLMCall:
    """Make one typed call against the scripted replies and return its record."""
    script = list(replies)
    seen: list[LLMCall] = []

    def handle(_request: httpx.Request) -> httpx.Response:
        reply = script.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    async def keep(call: LLMCall, _outcome: str) -> None:
        seen.append(call)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        gateway = LLMGateway.from_settings(
            Settings(_env_file=None), http, sleep=no_wait
        )
        try:
            await gateway.complete([], Answer, prompt_version="v", on_call=keep)
        except LLMError:
            pass
    (call,) = seen
    return call


def shape(call: LLMCall) -> list[tuple[str, str, int | None]]:
    return [(a.kind, a.outcome, a.completion_tokens) for a in call.attempts]


def good() -> httpx.Response:
    return httpx.Response(200, json=model_turn(content='{"word": "rain"}'))


class TestAttempts:
    async def test_a_network_failure_before_a_response_is_an_attempt(self) -> None:
        call = await call_with(httpx.ConnectError("refused"))

        assert shape(call) == [("first", "network_error", None)]
        assert call.requests == 0

    async def test_a_rate_limit_retry_is_a_second_attempt(self) -> None:
        call = await call_with(httpx.Response(429), good())

        assert shape(call) == [
            ("first", "rate_limited", None),
            ("retry", "ok", 20),
        ]

    async def test_a_repair_is_its_own_attempt_and_tokens_count_once(self) -> None:
        bad = httpx.Response(200, json=model_turn(content="nonsense"))

        call = await call_with(bad, good())

        assert shape(call) == [("first", "ok", 20), ("repair", "ok", 20)]
        assert call.completion_tokens == 40

    async def test_missing_usage_is_unknown_not_zero(self) -> None:
        reply = httpx.Response(200, json=without_usage('{"word": "rain"}'))

        call = await call_with(reply)

        assert [(a.prompt_tokens, a.completion_tokens) for a in call.attempts] == [
            (None, None)
        ]

    async def test_waiting_for_the_slot_is_measured(self) -> None:
        seen: list[LLMCall] = []

        async def handle(_request: httpx.Request) -> httpx.Response:
            await asyncio.sleep(0.05)
            return good()

        async def keep(call: LLMCall, _outcome: str) -> None:
            seen.append(call)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            # LM Studio serves one request at a time
            gateway = LLMGateway.from_settings(Settings(_env_file=None), http)
            await asyncio.gather(
                *(
                    gateway.complete([], Answer, prompt_version="v", on_call=keep)
                    for _ in range(2)
                )
            )

        assert max(call.slot_wait_ms for call in seen) >= 30


class TestReport:
    async def test_is_for_admins(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        assert (await client.get(LLM)).status_code == 401
        await signed_in(client, db_session, "rev", "reviewer")
        assert (await client.get(LLM)).status_code == 403

    async def test_says_when_there_are_no_calls(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await signed_in(client, db_session, "root", "admin")

        body = (await client.get(LLM)).json()

        assert (body["status"], body["attempts"], body["recent"]) == (
            "no_samples",
            0,
            [],
        )
        assert body["output_tokens_per_second"] is None

    async def test_rates_coverage_and_drill_down(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
        open_session: SessionFactory,
    ) -> None:
        run = finished_run("succeeded", minutes_ago=5)
        db_session.add(run)
        await db_session.commit()
        record = RunEventLog(open_session).for_run(run.id).llm_calls("draft", "lahore")
        silent = httpx.Response(200, json=without_usage("nonsense"))
        await record(await call_with(silent, good()), "ok")
        await signed_in(client, db_session, "root", "admin")

        body = (await client.get(LLM)).json()

        day = dt.timedelta(hours=24).total_seconds()
        assert body["status"] == "ok"
        assert (body["calls"], body["attempts"], body["repairs"]) == (1, 2, 1)
        assert body["attempts_with_usage"] == 1
        assert body["output_tokens"] == 20
        assert body["attempts_per_second"] == pytest.approx(2 / day)
        assert body["output_tokens_per_second"] == pytest.approx(20 / day)
        (call,) = body["recent"]
        assert (call["run_id"], call["node"]) == (run.id, "draft")
        assert [a["completion_tokens"] for a in call["attempts"]] == [None, 20]
