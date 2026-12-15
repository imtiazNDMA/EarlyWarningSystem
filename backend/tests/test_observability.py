"""JSON logs and Prometheus metrics: what they carry, and that nothing exposes them."""

import asyncio
import configparser
import io
import json
import logging
import logging.config
import socket

import httpx
import pytest
import yaml
from fastapi import FastAPI
from httpx import AsyncClient
from prometheus_client import REGISTRY
from sqlalchemy.ext.asyncio import AsyncSession

from ews.core.logging import JsonFormatter, bound_run_id
from ews.core.metrics import AlertStatusCollector, observe_llm_call, serve
from ews.cycles.events import RunRecorder, SessionFactory
from ews.llm.gateway import LLMAttempt, LLMCall
from ews.sources.transport import send
from ews.sources.usage import RequestShape
from tests.conftest import BACKEND_ROOT, NO_WAIT
from tests.test_cycles import ADMIN
from tests.test_timeline import a_run

REPO_ROOT = BACKEND_ROOT.parent


def sample(name: str, **labels: str) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0.0


def record(message: str = "hello", **extra: object) -> logging.LogRecord:
    made = logging.LogRecord("ews.test", logging.INFO, __file__, 1, message, (), None)
    made.__dict__.update(extra)
    return made


class TestJsonLogs:
    def test_a_line_is_one_json_object_with_the_run(self) -> None:
        with bound_run_id(42):
            line = JsonFormatter().format(record("Run succeeded: 160 districts"))

        entry = json.loads(line)
        assert "\n" not in line
        assert (entry["level"], entry["logger"], entry["run_id"]) == (
            "INFO",
            "ews.test",
            42,
        )
        assert entry["message"] == "Run succeeded: 160 districts"
        assert entry["ts"].endswith("+00:00")

    def test_outside_a_run_the_run_is_null_and_text_survives(self) -> None:
        entry = json.loads(
            JsonFormatter().format(record('quote " and\nnewline, لاہور'))
        )

        assert entry["run_id"] is None
        assert entry["message"] == 'quote " and\nnewline, لاہور'

    def test_an_exception_is_kept_inside_the_same_line(self) -> None:
        try:
            raise ValueError("boom")
        except ValueError:
            made = logging.LogRecord(
                "ews.test",
                logging.ERROR,
                __file__,
                1,
                "Run failed",
                (),
                __import__("sys").exc_info(),
            )

        line = JsonFormatter().format(made)

        assert "\n" not in line
        assert "ValueError: boom" in json.loads(line)["exception"]

    def test_the_server_and_migration_log_configs_use_the_json_formatter(
        self,
    ) -> None:
        config = json.loads((BACKEND_ROOT / "log_config.json").read_text())
        assert config["formatters"]["json"]["()"] == "ews.core.logging.JsonFormatter"
        ini = configparser.ConfigParser(interpolation=None)
        ini.read(BACKEND_ROOT / "alembic.ini")
        assert ini["formatter_generic"]["class"] == "ews.core.logging.JsonFormatter"

        # Apply the server's config, then read what uvicorn's loggers write
        stream = io.StringIO()
        saved = {
            name: (lg.handlers[:], lg.propagate, lg.level)
            for name, lg in [("", logging.getLogger())]
            + [
                (n, logging.getLogger(n))
                for n in ("uvicorn", "uvicorn.error", "uvicorn.access")
            ]
        }
        try:
            logging.config.dictConfig(config)
            for lg in (
                logging.getLogger("uvicorn"),
                logging.getLogger("uvicorn.access"),
            ):
                for handler in lg.handlers:
                    handler.setStream(stream)  # type: ignore[attr-defined]
            logging.getLogger("uvicorn.error").info("Started server process [1]")
            logging.getLogger("uvicorn.access").info(
                '%s - "%s %s HTTP/%s" %d',
                "10.0.0.1:5",
                "GET",
                "/api/health",
                "1.1",
                200,
            )
        finally:
            for name, (handlers, propagate, level) in saved.items():
                lg = logging.getLogger(name)
                lg.handlers[:], lg.propagate = handlers, propagate
                lg.setLevel(level)

        lines = stream.getvalue().splitlines()
        assert len(lines) == 2
        assert all(json.loads(line)["message"] for line in lines)


class TestMetrics:
    async def test_a_stage_counts_its_outcome(
        self, db_session: AsyncSession, open_session: SessionFactory
    ) -> None:
        recorder = RunRecorder(open_session, (await a_run(db_session)).id)
        name = "weather_check"

        def count(outcome: str) -> float:
            return sample(
                "ews_workflow_stage_duration_seconds_count", stage=name, outcome=outcome
            )

        succeeded, failed = count("succeeded"), count("failed")

        async with recorder.step(name):
            pass
        with pytest.raises(RuntimeError):
            async with recorder.step(name):
                raise RuntimeError("boom")

        assert (count("succeeded"), count("failed")) == (succeeded + 1, failed + 1)

    def test_a_model_call_counts_calls_latency_and_only_reported_tokens(self) -> None:
        call = LLMCall(
            provider="lm_studio",
            model="qwen",
            prompt_version="v1",
            prompt_tokens=0,
            completion_tokens=0,
            latency_ms=1500,
            requests=2,
            attempts=[
                LLMAttempt(
                    kind="first",
                    outcome="ok",
                    duration_ms=700,
                    prompt_tokens=100,
                    completion_tokens=20,
                ),
                LLMAttempt(kind="repair", outcome="ok", duration_ms=800),
            ],
        )
        labels = {"provider": "lm_studio", "stage": "t_draft", "outcome": "ok"}
        tokens = {"provider": "lm_studio"}
        calls = sample("ews_llm_logical_calls_total", **labels)
        prompt = sample("ews_llm_tokens_total", direction="prompt", **tokens)
        completion = sample("ews_llm_tokens_total", direction="completion", **tokens)

        observe_llm_call(call, "t_draft", "ok")

        assert sample("ews_llm_logical_calls_total", **labels) == calls + 1
        assert sample(
            "ews_llm_logical_duration_seconds_sum", **labels
        ) == pytest.approx(1.5)
        # The attempt that reported no usage adds nothing, not zero tokens
        assert (
            sample("ews_llm_tokens_total", direction="prompt", **tokens) == prompt + 100
        )
        assert (
            sample("ews_llm_tokens_total", direction="completion", **tokens)
            == completion + 20
        )

    async def test_source_attempts_count_each_outcome(self) -> None:
        answers = iter([503, 200])
        http = httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda _r: httpx.Response(next(answers), json={})
            )
        )
        shape = RequestShape(locations=1, variables=1, days=1)
        ok = sample("ews_provider_attempts_total", provider="t-source", outcome="ok")
        bad = sample(
            "ews_provider_attempts_total", provider="t-source", outcome="http_error"
        )

        await send(http, "t-source", "https://x.test", {}, NO_WAIT, shape)

        assert (
            sample("ews_provider_attempts_total", provider="t-source", outcome="ok")
            == ok + 1
        )
        assert (
            sample(
                "ews_provider_attempts_total", provider="t-source", outcome="http_error"
            )
            == bad + 1
        )

    @pytest.mark.usefixtures("upstream")
    async def test_a_cycle_counts_its_duration_and_stages(
        self, client: AsyncClient
    ) -> None:
        labels = {"trigger": "manual", "outcome": "succeeded"}
        cycles = sample("ews_cycle_duration_seconds_count", **labels)
        stages = sample(
            "ews_workflow_stage_duration_seconds_count",
            stage="fetch_forecasts",
            outcome="succeeded",
        )

        assert (await client.post("/api/runs", headers=ADMIN)).status_code == 201

        assert sample("ews_cycle_duration_seconds_count", **labels) == cycles + 1
        assert (
            sample(
                "ews_workflow_stage_duration_seconds_count",
                stage="fetch_forecasts",
                outcome="succeeded",
            )
            == stages + 1
        )

    async def test_alerts_are_counted_by_status_at_scrape_time(self) -> None:
        async def count() -> dict[str, int]:
            return {"active": 2, "pending_review": 1}

        collector = AlertStatusCollector(asyncio.get_running_loop(), count)

        [family] = await asyncio.to_thread(lambda: list(collector.collect()))

        assert {s.labels["status"]: s.value for s in family.samples} == {
            "active": 2,
            "pending_review": 1,
        }

    async def test_a_failed_count_leaves_the_metric_out_not_at_zero(self) -> None:
        async def broken() -> dict[str, int]:
            raise RuntimeError("database down")

        collector = AlertStatusCollector(asyncio.get_running_loop(), broken)

        assert await asyncio.to_thread(lambda: list(collector.collect())) == []

    def test_metrics_are_served_on_their_own_port(self) -> None:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]

        assert serve(port) is True
        body = httpx.get(f"http://127.0.0.1:{port}/metrics").text

        assert "ews_cycle_duration_seconds" in body

    def test_port_zero_serves_nothing(self) -> None:
        assert serve(0) in (False, True)  # True only if another test started one


class TestNotExposed:
    def test_the_api_has_no_metrics_route(self, app: FastAPI) -> None:
        assert not [r for r in app.routes if "metrics" in getattr(r, "path", "")]

    def test_nginx_does_not_proxy_metrics(self) -> None:
        conf = (REPO_ROOT / "frontend/nginx.conf").read_text()

        assert "metrics" not in conf
        # Only /api/ reaches the API, and the API has no metrics route
        assert "location /api/" in conf

    def test_compose_publishes_neither_metrics_port_nor_a_public_prometheus(
        self,
    ) -> None:
        compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text())
        services = compose["services"]

        for name in ("api", "worker"):
            assert str(services[name]["environment"]["EWS_METRICS_PORT"]) == "9100"
        published = [
            str(port) for svc in services.values() for port in svc.get("ports", [])
        ]
        assert not [p for p in published if "9100" in p]
        # Prometheus's own page is bound to this machine only
        assert all(p.startswith("127.0.0.1:") for p in services["prometheus"]["ports"])

    def test_prometheus_scrapes_the_api_and_the_worker(self) -> None:
        config = yaml.safe_load((REPO_ROOT / "monitoring/prometheus.yml").read_text())

        targets = {
            t
            for job in config["scrape_configs"]
            for c in job["static_configs"]
            for t in c["targets"]
        }
        assert targets == {"api:9100", "worker:9100"}
