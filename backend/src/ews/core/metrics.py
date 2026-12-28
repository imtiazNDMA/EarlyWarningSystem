"""Prometheus metrics: what the API and the worker measure about themselves.

Names follow ``docs/monitoring-metrics.yaml``. Labels are small, fixed sets (a
stage, a provider, an outcome); a district, run or URL is never a label.
Metrics are best effort: nothing here may stop a cycle or a request.

Each process serves its own ``/metrics`` on ``EWS_METRICS_PORT``, a port Compose
does not publish and nginx does not proxy, so only Prometheus on the internal
network can read it.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Coroutine, Iterator
from typing import TYPE_CHECKING, Any

from prometheus_client import Counter, Gauge, Histogram, start_http_server
from prometheus_client.core import GaugeMetricFamily, Metric
from prometheus_client.registry import REGISTRY, Collector

if TYPE_CHECKING:
    from ews.llm.gateway import LLMCall

logger = logging.getLogger(__name__)

# From a quick source call to a cycle that runs near its timeout
_SECONDS = (0.05, 0.25, 1, 2.5, 10, 30, 60, 180, 600, 1800, 3600)

CYCLE_SECONDS = Histogram(
    "ews_cycle_duration_seconds",
    "Cycle start to terminal state",
    ["trigger", "outcome"],
    buckets=_SECONDS,
)
STAGE_SECONDS = Histogram(
    "ews_workflow_stage_duration_seconds",
    "Cycle stage start to terminal state",
    ["stage", "outcome"],
    buckets=_SECONDS,
)
PROVIDER_ATTEMPTS = Counter(
    "ews_provider_attempts_total",
    "Physical requests to a data source, by how each ended",
    ["provider", "outcome"],
)
PROVIDER_SECONDS = Histogram(
    "ews_provider_attempt_duration_seconds",
    "Data source request dispatch to response or error; excludes retry backoff",
    ["provider", "outcome"],
    buckets=_SECONDS,
)
LLM_CALLS = Counter(
    "ews_llm_logical_calls_total",
    "Model calls, one per invocation however many requests it took",
    ["provider", "stage", "outcome"],
)
LLM_SECONDS = Histogram(
    "ews_llm_logical_duration_seconds",
    "Model call start to validated result or error, retries and repairs included",
    ["provider", "stage", "outcome"],
    buckets=_SECONDS,
)
# Only tokens a provider reported: a missing count is unknown, not zero
LLM_TOKENS = Counter(
    "ews_llm_tokens_total",
    "Reported model tokens",
    ["provider", "direction"],
)

# Requests are quick; a stream stays open for minutes, so the two are never mixed
_REQUEST_SECONDS = (0.005, 0.025, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60)
_STREAM_SECONDS = (1, 5, 15, 60, 180, 300, 600, 900)

HTTP_REQUESTS = Counter(
    "ews_http_requests_total",
    "API requests by normalized route and how each ended",
    ["route_template", "method", "outcome"],
)
HTTP_SECONDS = Histogram(
    "ews_http_request_duration_seconds",
    "API request entry to final body or failure, streams excluded",
    ["route_template", "method", "outcome"],
    buckets=_REQUEST_SECONDS,
)
HTTP_STREAM_SECONDS = Histogram(
    "ews_http_stream_duration_seconds",
    "How long a streamed response (server-sent events) stayed open",
    ["route_template", "outcome"],
    buckets=_STREAM_SECONDS,
)
HTTP_IN_FLIGHT = Gauge(
    "ews_http_in_flight",
    "API requests admitted and not yet finished",
    ["service"],
)

_serving = False


def serve(port: int) -> bool:
    """Serve this process's metrics on ``port`` (0 turns it off). Once per process."""
    global _serving  # noqa: PLW0603
    if port == 0 or _serving:
        return _serving
    try:
        start_http_server(port)
    except OSError:
        logger.warning("Could not serve metrics on port %s", port, exc_info=True)
        return False
    _serving = True
    logger.info("Serving metrics on port %s", port)
    return True


class AlertStatusCollector(Collector):
    """``ews_alerts``: alerts by status, counted in the database at each scrape.

    The count runs on the event loop that owns the database engine; a count that
    fails or takes too long leaves the metric out of that scrape, not at zero.
    """

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        count: Callable[[], Coroutine[Any, Any, dict[str, int]]],
        timeout_seconds: float = 2.0,
    ) -> None:
        self._loop = loop
        self._count = count
        self._timeout = timeout_seconds

    def collect(self) -> Iterator[Metric]:
        try:
            counts = asyncio.run_coroutine_threadsafe(self._count(), self._loop).result(
                self._timeout
            )
        except Exception:
            logger.warning("Could not count alerts for metrics", exc_info=True)
            return
        family = GaugeMetricFamily("ews_alerts", "Alerts by status", labels=["status"])
        for status, count in counts.items():
            family.add_metric([status], count)
        yield family


def register_alerts(collector: AlertStatusCollector) -> Callable[[], None]:
    """Register the collector; return the function that removes it."""
    REGISTRY.register(collector)
    return lambda: REGISTRY.unregister(collector)


def observe_llm_call(call: LLMCall, stage: str, outcome: str) -> None:
    """Count one model call, its duration, and the tokens its attempts reported."""
    LLM_CALLS.labels(call.provider, stage, outcome).inc()
    LLM_SECONDS.labels(call.provider, stage, outcome).observe(call.latency_ms / 1000)
    for attempt in call.attempts:
        for direction, tokens in (
            ("prompt", attempt.prompt_tokens),
            ("completion", attempt.completion_tokens),
        ):
            if tokens is not None:
                LLM_TOKENS.labels(call.provider, direction).inc(tokens)
