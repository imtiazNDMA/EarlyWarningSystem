"""Tests for the private run timeline: stages, tool outcomes and evidence."""

import datetime as dt
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from ews.auth.service import Role
from ews.cycles.events import RunEventLog, RunRecorder, SessionFactory
from ews.cycles.models import LLMAttemptRecord, LLMCallRecord, Run, RunEvent
from ews.sources.models import SourceSnapshot
from tests.test_auth import signed_in
from tests.test_run_events import events_of

SUBJECT = {"district_id": "lahore", "hazard": "heavy_rain"}


async def a_run(db_session: AsyncSession, status: str = "failed") -> Run:
    run = Run(trigger="manual", status=status, started_at=dt.datetime.now(dt.UTC))
    db_session.add(run)
    await db_session.commit()
    return run


async def snapshot(db_session: AsyncSession, hours_ago: float) -> int:
    row = SourceSnapshot(
        district_id="lahore",
        source="open_meteo_forecast",
        fetched_at=dt.datetime.now(dt.UTC) - dt.timedelta(hours=hours_ago),
        payload={},
    )
    db_session.add(row)
    await db_session.commit()
    return row.id


async def timeline(client: AsyncClient, db_session: AsyncSession, run_id: int) -> Any:
    await signed_in(client, db_session, "root", "admin")
    response = await client.get(f"/api/monitoring/runs/{run_id}/timeline")
    assert response.status_code == 200, response.text
    return response.json()


async def analyse_step(
    recorder: RunRecorder, *events: tuple[str, dict[str, Any]]
) -> None:
    await recorder.emit("step_started", step="analyse")
    for event_type, payload in events:
        await recorder.emit(event_type, **payload)  # type: ignore[arg-type]


class TestAccess:
    async def test_refuses_anyone_signed_out(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        run = await a_run(db_session)

        response = await client.get(f"/api/monitoring/runs/{run.id}/timeline")

        assert response.status_code == 401

    @pytest.mark.parametrize("role", ["viewer", "reviewer"])
    async def test_refuses_anyone_below_admin(
        self, client: AsyncClient, db_session: AsyncSession, role: Role
    ) -> None:
        run = await a_run(db_session)
        await signed_in(client, db_session, f"as-{role}", role)

        response = await client.get(f"/api/monitoring/runs/{run.id}/timeline")

        assert response.status_code == 403

    async def test_an_unknown_run_is_not_found(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await signed_in(client, db_session, "root", "admin")

        response = await client.get("/api/monitoring/runs/999999/timeline")

        assert response.status_code == 404


class TestStages:
    async def test_groups_events_into_stages_with_outcomes_and_durations(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
        open_session: SessionFactory,
    ) -> None:
        run = await a_run(db_session)
        recorder = RunEventLog(open_session).for_run(run.id)
        await recorder.emit("run_started", trigger="manual")
        await recorder.emit("step_started", step="fetch_forecasts")
        await recorder.emit(
            "step_finished", step="fetch_forecasts", snapshots=155, duration_ms=812
        )
        await recorder.emit("step_started", step="screen")
        await recorder.emit(
            "step_failed", step="screen", error="RuntimeError", duration_ms=40
        )
        await recorder.emit("error", message="RuntimeError: boom")
        await recorder.emit(
            "run_finished", status="failed", district_count=155, signal_count=0
        )

        body = await timeline(client, db_session, run.id)

        assert body["run"]["id"] == run.id
        assert [(s["name"], s["status"], s["duration_ms"]) for s in body["stages"]] == [
            ("fetch_forecasts", "succeeded", 812),
            ("screen", "failed", 40),
        ]
        assert [e["type"] for e in body["events"]] == [
            "run_started",
            "error",
            "run_finished",
        ]
        assert body["complete"] is True
        assert body["missing_seqs"] == []

    async def test_a_stage_that_never_finished_is_incomplete(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
        open_session: SessionFactory,
    ) -> None:
        run = await a_run(db_session)
        recorder = RunEventLog(open_session).for_run(run.id)
        await analyse_step(recorder)

        body = await timeline(client, db_session, run.id)

        (stage,) = body["stages"]
        assert stage["status"] == "incomplete"
        assert stage["duration_ms"] is None
        # A finished run with no run_finished event lost the end of its log
        assert body["complete"] is False

    async def test_lost_events_are_listed(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        run = await a_run(db_session, status="succeeded")
        now = dt.datetime.now(dt.UTC)
        for seq, event_type, payload in [
            (1, "run_started", {"trigger": "manual"}),
            (2, "step_started", {"step": "screen"}),
            (5, "run_finished", {"status": "succeeded"}),
        ]:
            db_session.add(
                RunEvent(
                    run_id=run.id, seq=seq, at=now, type=event_type, payload=payload
                )
            )
        await db_session.commit()

        body = await timeline(client, db_session, run.id)

        assert body["missing_seqs"] == [3, 4]
        assert body["complete"] is False
        assert body["stages"][0]["status"] == "incomplete"


class TestToolOutcomes:
    async def test_invalid_arguments_show_privately_with_secrets_redacted(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
        open_session: SessionFactory,
    ) -> None:
        run = await a_run(db_session)
        recorder = RunEventLog(open_session).for_run(run.id)
        error = 'Invalid arguments: [{"loc": ["days"], "msg": "not an integer"}]'
        await analyse_step(
            recorder,
            (
                "tool_called",
                {
                    **SUBJECT,
                    "tool": "get_forecast",
                    "arguments": {"days": "many", "api_key": "sk-secret"},
                },
            ),
            (
                "tool_result",
                {
                    **SUBJECT,
                    "tool": "get_forecast",
                    "ok": False,
                    "result": error,
                    "duration_ms": 3,
                },
            ),
        )

        body = await timeline(client, db_session, run.id)

        called, result = body["stages"][0]["events"][1:]
        assert called["payload"]["arguments"] == {
            "days": "many",
            "api_key": "[redacted]",
        }
        assert result["payload"]["ok"] is False
        assert result["payload"]["error"] == error
        assert result["payload"]["duration_ms"] == 3
        assert "sk-secret" not in str(body)
        # The public feed shows neither the arguments nor the error text
        public = await events_of(client, run.id)
        assert "many" not in str(public)
        assert "Invalid arguments" not in str(public)

    async def test_a_successful_tool_shows_its_size_not_its_output(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
        open_session: SessionFactory,
    ) -> None:
        run = await a_run(db_session)
        recorder = RunEventLog(open_session).for_run(run.id)
        await analyse_step(
            recorder,
            (
                "tool_result",
                {
                    **SUBJECT,
                    "tool": "get_district_profile",
                    "ok": True,
                    "result": '{"raw": "model-facing output"}',
                    "items": 1,
                    "duration_ms": 2,
                },
            ),
        )

        body = await timeline(client, db_session, run.id)

        payload = body["stages"][0]["events"][1]["payload"]
        assert payload == {
            **SUBJECT,
            "tool": "get_district_profile",
            "ok": True,
            "items": 1,
            "duration_ms": 2,
        }

    async def test_an_analysis_that_ran_out_of_time_says_so(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
        open_session: SessionFactory,
    ) -> None:
        run = await a_run(db_session)
        recorder = RunEventLog(open_session).for_run(run.id)
        await analyse_step(
            recorder,
            ("analysis_started", {**SUBJECT, "level": "severe"}),
            (
                "analysis_failed",
                {**SUBJECT, "reason": "time_budget", "duration_ms": 60000},
            ),
            ("analysis_skipped", {"reason": "over the per-run limit", "signals": 4}),
        )

        body = await timeline(client, db_session, run.id)

        failed, skipped = body["stages"][0]["events"][2:]
        assert failed["payload"] == {
            **SUBJECT,
            "reason": "time_budget",
            "duration_ms": 60000,
        }
        assert skipped["payload"] == {"reason": "over the per-run limit", "signals": 4}


class TestEvidence:
    async def test_marks_fresh_stale_empty_and_unknown_evidence(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
        open_session: SessionFactory,
    ) -> None:
        fresh = await snapshot(db_session, hours_ago=1)
        stale = await snapshot(db_session, hours_ago=30)
        run = await a_run(db_session)
        recorder = RunEventLog(open_session).for_run(run.id)
        forecast = {**SUBJECT, "tool": "get_forecast", "ok": True, "duration_ms": 1}
        await analyse_step(
            recorder,
            ("tool_result", {**forecast, "items": 1, "snapshot_ids": [fresh]}),
            ("tool_result", {**forecast, "items": 1, "snapshot_ids": [stale]}),
            ("tool_result", {**forecast, "items": 0, "snapshot_ids": []}),
            ("tool_result", {**forecast, "items": 1, "snapshot_ids": [987654]}),
        )

        body = await timeline(client, db_session, run.id)

        evidence = [e["evidence"] for e in body["stages"][0]["events"][1:]]
        assert [e["empty"] for e in evidence] == [False, False, True, False]
        refs = [e["snapshots"] for e in evidence]
        assert [(r["snapshot_id"], r["stale"]) for r in refs[0]] == [(fresh, False)]
        assert [(r["snapshot_id"], r["stale"]) for r in refs[1]] == [(stale, True)]
        assert refs[2] == []
        assert refs[3] == [{"snapshot_id": 987654, "fetched_at": None, "stale": None}]

    async def test_a_raised_signal_cites_its_snapshot(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
        open_session: SessionFactory,
    ) -> None:
        fresh = await snapshot(db_session, hours_ago=1)
        run = await a_run(db_session)
        recorder = RunEventLog(open_session).for_run(run.id)
        await recorder.emit("step_started", step="screen")
        await recorder.emit(
            "signal_raised", **SUBJECT, level="severe", snapshot_id=fresh
        )

        body = await timeline(client, db_session, run.id)

        raised = body["stages"][0]["events"][1]
        assert raised["evidence"]["snapshots"][0]["snapshot_id"] == fresh
        assert body["stages"][0]["events"][0]["evidence"] is None


async def stored_call(
    db_session: AsyncSession,
    run: Run,
    node: str,
    attempts: list[tuple[str, str]],
    outcome: str = "ok",
) -> LLMCallRecord:
    call = LLMCallRecord(
        at=dt.datetime.now(dt.UTC),
        run_id=run.id,
        node=node,
        district_id="lahore",
        provider="lm_studio",
        model="qwen",
        prompt_version="v1",
        prompt_tokens=10,
        completion_tokens=5,
        latency_ms=900,
        requests=len(attempts),
        outcome=outcome,
        slot_wait_ms=0,
    )
    db_session.add(call)
    await db_session.flush()
    db_session.add_all(
        LLMAttemptRecord(
            call_id=call.id, kind=kind, outcome=result, status_code=200, duration_ms=300
        )
        for kind, result in attempts
    )
    await db_session.commit()
    return call


async def draft_stage(
    recorder: RunRecorder, *events: tuple[str, dict[str, Any]]
) -> None:
    await recorder.emit("step_started", step="draft_alerts")
    for event_type, payload in events:
        await recorder.emit(event_type, **payload)  # type: ignore[arg-type]
    await recorder.emit("step_finished", step="draft_alerts", duration_ms=5)


class TestModelCalls:
    async def test_a_retried_and_repaired_draft_stays_grouped_in_its_stage(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
        open_session: SessionFactory,
    ) -> None:
        run = await a_run(db_session)
        first = await stored_call(
            db_session, run, "draft", [("first", "timeout"), ("retry", "ok")]
        )
        second = await stored_call(
            db_session, run, "draft", [("first", "ok"), ("repair", "ok")]
        )
        await stored_call(db_session, run, "analyse", [("first", "ok")])
        await draft_stage(
            RunRecorder(open_session, run.id),
            ("draft_checked", {**SUBJECT, "attempt": 1, "passed": False}),
            ("draft_checked", {**SUBJECT, "attempt": 2, "passed": True}),
        )

        [stage] = (await timeline(client, db_session, run.id))["stages"]

        assert [call["id"] for call in stage["calls"]] == [first.id, second.id]
        assert [a["kind"] for a in stage["calls"][0]["attempts"]] == ["first", "retry"]
        assert [a["kind"] for a in stage["calls"][1]["attempts"]] == ["first", "repair"]
        assert all("id" in a for call in stage["calls"] for a in call["attempts"])
        assert stage["unrecorded_districts"] == []

    async def test_calls_carry_no_prompt_or_reply_text(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
        open_session: SessionFactory,
    ) -> None:
        run = await a_run(db_session)
        await stored_call(db_session, run, "draft", [("first", "ok")])
        await draft_stage(RunRecorder(open_session, run.id))

        [stage] = (await timeline(client, db_session, run.id))["stages"]

        [call] = stage["calls"]
        assert set(call) == {
            "id", "at", "run_id", "node", "district_id", "provider", "model",
            "outcome", "latency_ms", "slot_wait_ms", "attempts",
        }  # fmt: skip
        assert set(call["attempts"][0]) == {
            "id", "kind", "outcome", "status_code", "duration_ms",
            "prompt_tokens", "completion_tokens",
        }  # fmt: skip

    async def test_a_reply_without_a_stored_call_is_missing_telemetry(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
        open_session: SessionFactory,
    ) -> None:
        run = await a_run(db_session)
        await draft_stage(
            RunRecorder(open_session, run.id),
            ("draft_checked", {**SUBJECT, "attempt": 1, "passed": True}),
        )

        [stage] = (await timeline(client, db_session, run.id))["stages"]

        assert stage["calls"] == []
        assert stage["unrecorded_districts"] == ["lahore"]

    async def test_a_stage_that_made_no_call_is_not_missing_telemetry(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
        open_session: SessionFactory,
    ) -> None:
        run = await a_run(db_session)
        await draft_stage(
            RunRecorder(open_session, run.id),
            ("draft_failed", {**SUBJECT, "reason": "model_unavailable"}),
        )

        [stage] = (await timeline(client, db_session, run.id))["stages"]

        assert stage["calls"] == []
        assert stage["unrecorded_districts"] == []

    async def test_steps_without_a_model_have_no_calls(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
        open_session: SessionFactory,
    ) -> None:
        run = await a_run(db_session)
        await stored_call(db_session, run, "draft", [("first", "ok")])
        recorder = RunRecorder(open_session, run.id)
        await recorder.emit("step_started", step="screen_weather")
        await recorder.emit("step_finished", step="screen_weather", duration_ms=1)

        [stage] = (await timeline(client, db_session, run.id))["stages"]

        assert stage["calls"] == []
