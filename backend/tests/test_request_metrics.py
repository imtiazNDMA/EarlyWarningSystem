"""Inbound request metrics and the staff traffic report built on them."""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse
from httpx import ASGITransport, AsyncClient
from prometheus_client import REGISTRY
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.routing import Route
from starlette.types import Message, Receive, Scope, Send

from ews.api.dependencies import get_prometheus
from ews.api.prometheus import PrometheusClient
from ews.api.request_metrics import RequestMetricsMiddleware
from ews.auth.service import Role
from tests.test_auth import signed_in

REPORT = "/api/monitoring/requests"


def sample(name: str, **labels: str) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0.0


def requests_of(route: str, method: str, outcome: str) -> float:
    return sample(
        "ews_http_requests_total",
        route_template=route,
        method=method,
        outcome=outcome,
    )


def durations_of(route: str, method: str, outcome: str) -> float:
    return sample(
        "ews_http_request_duration_seconds_count",
        route_template=route,
        method=method,
        outcome=outcome,
    )


def streams_of(route: str, outcome: str) -> float:
    return sample(
        "ews_http_stream_duration_seconds_count",
        route_template=route,
        outcome=outcome,
    )


def in_flight() -> float:
    return sample("ews_http_in_flight", service="api")


def tiny_app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(RequestMetricsMiddleware)

    @app.get("/items/{item_id}")
    async def item(item_id: int) -> dict[str, int]:
        return {"id": item_id, "in_flight": int(in_flight())}

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("boom")

    @app.get("/slow")
    async def slow() -> None:
        raise TimeoutError

    @app.get("/stream")
    async def stream() -> StreamingResponse:
        async def events() -> Any:
            yield b"data: one\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")

    return app


@pytest.fixture
async def tiny() -> Any:
    async with AsyncClient(
        transport=ASGITransport(app=tiny_app(), raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        yield client


class TestMiddleware:
    async def test_a_route_is_counted_by_its_template_not_its_path(
        self, tiny: AsyncClient
    ) -> None:
        before = requests_of("/items/{item_id}", "GET", "success")

        await tiny.get("/items/1")
        await tiny.get("/items/2")

        assert requests_of("/items/{item_id}", "GET", "success") == before + 2
        assert durations_of("/items/{item_id}", "GET", "success") >= 2

    async def test_an_unmatched_path_is_one_series(self, tiny: AsyncClient) -> None:
        before = requests_of("unmatched", "GET", "client_error")

        await tiny.get("/nothing/at/this/path/1")
        await tiny.get("/nothing/at/this/path/2")

        assert requests_of("unmatched", "GET", "client_error") == before + 2

    async def test_an_unhandled_error_is_a_server_error(
        self, tiny: AsyncClient
    ) -> None:
        before = requests_of("/boom", "GET", "server_error")

        response = await tiny.get("/boom")

        assert response.status_code == 500
        assert requests_of("/boom", "GET", "server_error") == before + 1

    async def test_a_timeout_is_not_a_plain_server_error(
        self, tiny: AsyncClient
    ) -> None:
        before = requests_of("/slow", "GET", "timeout")

        await tiny.get("/slow")

        assert requests_of("/slow", "GET", "timeout") == before + 1
        assert requests_of("/slow", "GET", "server_error") == 0

    async def test_requests_in_flight_rise_during_a_request_and_fall_after(
        self, tiny: AsyncClient
    ) -> None:
        idle = in_flight()

        body = (await tiny.get("/items/3")).json()

        assert body["in_flight"] == idle + 1
        assert in_flight() == idle

    async def test_a_stream_is_timed_apart_from_requests(
        self, tiny: AsyncClient
    ) -> None:
        streams = streams_of("/stream", "success")
        timed = durations_of("/stream", "GET", "success")

        await tiny.get("/stream")

        assert streams_of("/stream", "success") == streams + 1
        assert requests_of("/stream", "GET", "success") >= 1
        # Not in the request histogram, where minutes-long streams would swamp p95
        assert durations_of("/stream", "GET", "success") == timed

    async def test_the_real_api_counts_its_normalized_routes(
        self, client: AsyncClient
    ) -> None:
        route = "/api/runs/{run_id}/events"
        before = requests_of(route, "GET", "client_error")

        await client.get("/api/runs/999999/events")

        assert requests_of(route, "GET", "client_error") == before + 1


async def disconnecting_stream(_scope: Scope, receive: Receive, send: Send) -> None:
    """An event stream whose client goes away before it ends."""
    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"content-type", b"text/event-stream")],
        }
    )
    await send(
        {"type": "http.response.body", "body": b"data: 1\n\n", "more_body": True}
    )
    await receive()  # the disconnect


async def run_asgi(app: Any, path: str) -> None:
    scope: dict[str, Any] = {
        "type": "http",
        "method": "GET",
        "path": path,
        "headers": [],
    }
    sent: list[Message] = []

    async def receive() -> Message:
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        sent.append(message)

    await RequestMetricsMiddleware(app)(scope, receive, send)


class TestCancellation:
    async def test_a_client_that_leaves_a_stream_is_a_cancellation(self) -> None:
        before = streams_of("unmatched", "cancelled")

        await run_asgi(disconnecting_stream, "/events")

        assert streams_of("unmatched", "cancelled") == before + 1

    async def test_a_disconnect_is_seen_behind_an_http_middleware(self) -> None:
        # BaseHTTPMiddleware closes the body itself after the client has gone
        async def endless() -> AsyncIterator[bytes]:
            while True:
                yield b"data: 1\n\n"
                await asyncio.sleep(0.01)

        async def passthrough(request: Request, call_next: Any) -> Any:
            return await call_next(request)

        inner = Starlette(
            routes=[
                Route(
                    "/events",
                    lambda _: StreamingResponse(
                        endless(), media_type="text/event-stream"
                    ),
                )
            ],
            middleware=[Middleware(BaseHTTPMiddleware, dispatch=passthrough)],
        )
        incoming = [{"type": "http.request", "body": b"", "more_body": False}]

        async def receive() -> Message:
            if incoming:
                return incoming.pop()
            await asyncio.sleep(0.05)
            return {"type": "http.disconnect"}

        async def send(_message: Message) -> None:
            pass

        scope: dict[str, Any] = {
            "type": "http",
            "method": "GET",
            "path": "/events",
            "query_string": b"",
            "headers": [],
        }
        before = streams_of("/events", "cancelled")

        await RequestMetricsMiddleware(inner)(scope, receive, send)

        assert streams_of("/events", "cancelled") == before + 1

    async def test_a_cancelled_task_is_counted_and_still_cancelled(self) -> None:
        async def hang(_scope: Scope, _receive: Receive, _send: Send) -> None:
            await asyncio.sleep(60)

        before = requests_of("unmatched", "GET", "cancelled")
        task = asyncio.create_task(run_asgi(hang, "/slow"))
        await asyncio.sleep(0.05)
        idle = in_flight()
        task.cancel()

        with pytest.raises(asyncio.CancelledError):
            await task

        assert requests_of("unmatched", "GET", "cancelled") == before + 1
        assert in_flight() == idle - 1


def prometheus_answering(
    answers: dict[str, list[dict[str, Any]]], seen: list[str] | None = None
) -> PrometheusClient:
    """A Prometheus whose answer depends on which metric the query reads."""

    def handle(request: httpx.Request) -> httpx.Response:
        query = request.url.params["query"]
        if seen is not None:
            seen.append(query)
        for marker, result in answers.items():
            if marker in query:
                return httpx.Response(
                    200,
                    json={
                        "status": "success",
                        "data": {"resultType": "vector", "result": result},
                    },
                )
        return httpx.Response(
            200,
            json={"status": "success", "data": {"resultType": "vector", "result": []}},
        )

    http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    return PrometheusClient(http, "http://prometheus.test:9090", 3.0)


def series(value: str, **labels: str) -> dict[str, Any]:
    return {"metric": labels, "value": [1700000000, value]}


def route_labels(
    route: str, outcome: str | None = None, method: str = "GET"
) -> dict[str, str]:
    labels = {"route_template": route, "method": method}
    return {**labels, "outcome": outcome} if outcome else labels


ANSWERS = {
    "increase(ews_http_requests_total": [
        series("90", **route_labels("/api/alerts", "success")),
        series("6", **route_labels("/api/alerts", "server_error")),
        series("3", **route_labels("/api/alerts", "timeout")),
        series("1", **route_labels("/api/alerts", "cancelled")),
        series("20", **route_labels("/api/districts", "success")),
    ],
    "ews_http_request_duration_seconds_bucket": [
        series("0.42", **route_labels("/api/alerts")),
        series("NaN", **route_labels("/api/districts")),
    ],
    "ews_http_stream_duration_seconds_count": [
        series("4", route_template="/api/runs/{run_id}/events")
    ],
    "ews_http_stream_duration_seconds_bucket": [
        series("120", route_template="/api/runs/{run_id}/events")
    ],
    "ews_http_in_flight": [series("2")],
}


class TestAccess:
    async def test_refuses_anyone_signed_out(self, client: AsyncClient) -> None:
        assert (await client.get(REPORT)).status_code == 401

    @pytest.mark.parametrize("role", ["viewer", "reviewer"])
    async def test_refuses_anyone_below_admin(
        self, client: AsyncClient, db_session: AsyncSession, role: Role
    ) -> None:
        await signed_in(client, db_session, f"as-{role}", role)

        assert (await client.get(REPORT)).status_code == 403


class TestReport:
    async def admin(self, client: AsyncClient, db_session: AsyncSession) -> None:
        await signed_in(client, db_session, "ops", "admin")

    async def test_is_unavailable_when_prometheus_is_not_configured(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await self.admin(client, db_session)

        body = (await client.get(REPORT)).json()

        assert body["status"] == "unavailable"
        assert body["routes"] == []

    async def test_reports_traffic_errors_and_p95_by_route(
        self, app: FastAPI, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await self.admin(client, db_session)
        app.dependency_overrides[get_prometheus] = lambda: prometheus_answering(ANSWERS)

        body = (await client.get(f"{REPORT}?window_minutes=60")).json()

        assert body["status"] == "ok"
        assert body["in_flight"] == 2
        alerts, districts = body["routes"]
        assert (alerts["route"], alerts["requests"]) == ("/api/alerts", 100)
        assert alerts["per_second"] == pytest.approx(100 / 3600)
        assert (alerts["success"], alerts["server_errors"]) == (90, 6)
        assert (alerts["timeouts"], alerts["cancelled"]) == (3, 1)
        assert alerts["p95_seconds"] == 0.42
        # A quantile Prometheus cannot compute is unknown, not zero
        assert districts["p95_seconds"] is None
        [stream] = body["streams"]
        assert (stream["route"], stream["streams"], stream["p95_seconds"]) == (
            "/api/runs/{run_id}/events",
            4,
            120,
        )

    async def test_quantiles_come_from_merged_histograms_not_averaged(
        self, app: FastAPI, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await self.admin(client, db_session)
        seen: list[str] = []
        app.dependency_overrides[get_prometheus] = lambda: prometheus_answering(
            ANSWERS, seen
        )

        await client.get(f"{REPORT}?window_minutes=15&route=alerts&method=GET")

        [quantile] = [
            q for q in seen if "histogram_quantile" in q and "request_duration" in q
        ]
        assert quantile.startswith(
            "histogram_quantile(0.95, sum by (le, route_template, method)"
        )
        assert "[15m]" in quantile
        assert 'route_template=~".*alerts.*"' in quantile
        assert 'method="GET"' in quantile
        # Streams are filtered by route only: they have no method label
        [stream] = [q for q in seen if "stream_duration_seconds_count" in q]
        assert "method" not in stream.split("{", 1)[1]

    @pytest.mark.parametrize(
        "query",
        [
            "window_minutes=4",
            "window_minutes=1441",
            "route=" + "a" * 101,
            'route=a"b',
            "route=a%5Cb",
            "route=a)%20or%20vector(1)",
            "method=TRACE",
        ],
    )
    async def test_refuses_filters_outside_the_bounds(
        self,
        app: FastAPI,
        client: AsyncClient,
        db_session: AsyncSession,
        query: str,
    ) -> None:
        await self.admin(client, db_session)
        seen: list[str] = []
        app.dependency_overrides[get_prometheus] = lambda: prometheus_answering(
            {}, seen
        )

        response = await client.get(f"{REPORT}?{query}")

        assert response.status_code == 422
        assert seen == []

    async def test_escapes_a_route_filter_for_the_query(
        self, app: FastAPI, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await self.admin(client, db_session)
        seen: list[str] = []
        app.dependency_overrides[get_prometheus] = lambda: prometheus_answering(
            {}, seen
        )

        await client.get(f"{REPORT}?route=/api/runs/%7Brun_id%7D")

        assert any(r'route_template=~".*/api/runs/\\{run_id\\}.*"' in q for q in seen)

    async def test_says_so_when_nothing_was_recorded(
        self, app: FastAPI, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await self.admin(client, db_session)
        app.dependency_overrides[get_prometheus] = lambda: prometheus_answering({})

        body = (await client.get(REPORT)).json()

        assert body["status"] == "no_samples"
        assert body["in_flight"] is None

    async def test_a_prometheus_failure_is_unavailable_not_an_error(
        self, app: FastAPI, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await self.admin(client, db_session)

        def refuse(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused", request=request)

        app.dependency_overrides[get_prometheus] = lambda: PrometheusClient(
            httpx.AsyncClient(transport=httpx.MockTransport(refuse)),
            "http://prometheus.test",
            3.0,
        )

        response = await client.get(REPORT)

        assert response.status_code == 200
        assert response.json()["status"] == "unavailable"
        assert json.dumps(response.json()).count("refused") == 0
