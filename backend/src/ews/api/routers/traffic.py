"""Staff view of inbound API traffic, read from the private Prometheus server.

Admin only. Every figure is computed by Prometheus from the merged histograms
of all API instances, never from one process; quantiles are not averaged here.
Filters are allow-listed and escaped, and the time range is bounded.
"""

import asyncio
import datetime as dt
import re
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel

from ews.api.dependencies import PrometheusDep
from ews.api.prometheus import PrometheusClient, PrometheusError
from ews.api.routers.monitoring import AdminDep

router = APIRouter(prefix="/monitoring/requests", tags=["monitoring"])

# Route templates are made of these; anything else is refused before a query is built
ROUTE_FILTER = r"^[A-Za-z0-9_/{}.\-]+$"
Method = Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]
MAX_ROUTES = 50
OUTCOMES = ("success", "client_error", "server_error", "timeout", "cancelled")


class RouteTraffic(BaseModel):
    route: str
    method: str
    requests: int
    per_second: float
    success: int
    client_errors: int
    server_errors: int
    timeouts: int
    cancelled: int
    # Null when no request in the window had a duration to measure
    p95_seconds: float | None


class StreamTraffic(BaseModel):
    route: str
    streams: int
    p95_seconds: float | None


class RequestReport(BaseModel):
    status: Literal["ok", "no_samples", "unavailable"]
    summary: str
    checked_at: dt.datetime
    window_minutes: int
    # Summed across every API instance; null when it could not be read
    in_flight: float | None
    # Busiest first, at most MAX_ROUTES
    routes: list[RouteTraffic]
    streams: list[StreamTraffic]


def _regex(text: str) -> str:
    """The text as a PromQL regular expression: escaped, inside a quoted string."""
    return re.sub(r"([.{}\-])", r"\\\\\1", text)


def _selector(route: str | None, method: Method | None, *, with_method: bool) -> str:
    matchers = []
    if route:
        matchers.append(f'route_template=~".*{_regex(route)}.*"')
    if method and with_method:
        matchers.append(f'method="{method}"')
    return "{" + ",".join(matchers) + "}"


def _unavailable(summary: str, window: int) -> RequestReport:
    return RequestReport(
        status="unavailable",
        summary=summary,
        checked_at=dt.datetime.now(dt.UTC),
        window_minutes=window,
        in_flight=None,
        routes=[],
        streams=[],
    )


@router.get("")
async def request_report(
    _admin: AdminDep,
    prometheus: PrometheusDep,
    window_minutes: Annotated[int, Query(ge=5, le=1440)] = 60,
    route: Annotated[str | None, Query(max_length=100, pattern=ROUTE_FILTER)] = None,
    method: Method | None = None,
) -> RequestReport:
    """Requests, requests per second, errors and p95 by route over a recent window."""
    if prometheus is None:
        return _unavailable("Prometheus is not configured.", window_minutes)
    try:
        return await _report(prometheus, window_minutes, route, method)
    except PrometheusError:
        return _unavailable("Prometheus could not be queried.", window_minutes)


async def _report(
    prometheus: PrometheusClient,
    window: int,
    route: str | None,
    method: Method | None,
) -> RequestReport:
    span = f"[{window}m]"
    both = _selector(route, method, with_method=True)
    routes_only = _selector(route, None, with_method=False)
    counts, p95, stream_counts, stream_p95, in_flight = await asyncio.gather(
        prometheus.query(
            "sum by (route_template, method, outcome) "
            f"(increase(ews_http_requests_total{both}{span}))"
        ),
        prometheus.query(
            "histogram_quantile(0.95, sum by (le, route_template, method) "
            f"(rate(ews_http_request_duration_seconds_bucket{both}{span})))"
        ),
        prometheus.query(
            "sum by (route_template) "
            f"(increase(ews_http_stream_duration_seconds_count{routes_only}{span}))"
        ),
        prometheus.query(
            "histogram_quantile(0.95, sum by (le, route_template) "
            f"(rate(ews_http_stream_duration_seconds_bucket{routes_only}{span})))"
        ),
        prometheus.query("sum(ews_http_in_flight)"),
    )

    by_route: dict[tuple[str, str], dict[str, float]] = {}
    for labels, value in counts:
        outcomes = by_route.setdefault((labels["route_template"], labels["method"]), {})
        outcomes[labels["outcome"]] = outcomes.get(labels["outcome"], 0) + (value or 0)
    quantile = {(s["route_template"], s["method"]): v for s, v in p95}
    stream_quantile = {s["route_template"]: v for s, v in stream_p95}

    rows = [
        RouteTraffic(
            route=name,
            method=verb,
            requests=round(sum(outcomes.values())),
            per_second=sum(outcomes.values()) / (window * 60),
            success=round(outcomes.get("success", 0)),
            client_errors=round(outcomes.get("client_error", 0)),
            server_errors=round(outcomes.get("server_error", 0)),
            timeouts=round(outcomes.get("timeout", 0)),
            cancelled=round(outcomes.get("cancelled", 0)),
            p95_seconds=quantile.get((name, verb)),
        )
        for (name, verb), outcomes in by_route.items()
    ]
    rows.sort(key=lambda row: row.requests, reverse=True)
    streams = [
        StreamTraffic(
            route=labels["route_template"],
            streams=round(value or 0),
            p95_seconds=stream_quantile.get(labels["route_template"]),
        )
        for labels, value in stream_counts
        if round(value or 0) > 0
    ]
    streams.sort(key=lambda row: row.streams, reverse=True)
    return RequestReport(
        status="ok" if rows or streams else "no_samples",
        summary=(
            f"Last {window} minutes, from Prometheus."
            if rows or streams
            else "No requests were recorded in this window."
        ),
        checked_at=dt.datetime.now(dt.UTC),
        window_minutes=window,
        in_flight=in_flight[0][1] if in_flight else None,
        routes=rows[:MAX_ROUTES],
        streams=streams[:MAX_ROUTES],
    )
