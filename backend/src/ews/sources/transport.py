"""The one way source clients send requests: retried, and every attempt recorded."""

import asyncio
import dataclasses
import datetime as dt
import random
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from ews.core.logging import current_run_id
from ews.core.metrics import PROVIDER_ATTEMPTS, PROVIDER_SECONDS
from ews.sources.errors import SourceError
from ews.sources.models import ApiRequest
from ews.sources.usage import ApiRequestLog, RequestShape, weighted_calls


@dataclasses.dataclass(frozen=True)
class RetryPolicy:
    """How transient failures are retried.

    Timeouts, connection failures, 429 and 5xx responses are retried with
    exponential backoff and full jitter; other responses are final.
    """

    max_attempts: int = 3
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 30.0
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep

    def delay(self, attempt: int) -> float:
        """Seconds to wait after a failed attempt, counted from 1."""
        ceiling = self.base_delay_seconds * 2 ** (attempt - 1)
        return random.uniform(0, min(ceiling, self.max_delay_seconds))  # noqa: S311


def _retryable(status: int) -> bool:
    return status == httpx.codes.TOO_MANY_REQUESTS or status >= 500


async def send(
    http: httpx.AsyncClient,
    source: str,
    url: str,
    params: dict[str, Any],
    retry: RetryPolicy,
    shape: RequestShape,
    log: ApiRequestLog | None = None,
) -> httpx.Response:
    """GET with retries, recording each attempt, and return a 200 response.

    Raises:
        SourceError: After the last attempt fails, or at once on a response
            that retrying cannot fix
    """

    cost = weighted_calls(shape.locations, shape.variables, shape.days)
    for attempt in range(1, retry.max_attempts + 1):
        last = attempt == retry.max_attempts
        if log is not None:
            await log.check(source, cost)
        started = time.monotonic()
        try:
            response = await http.get(url, params=params)
        except httpx.HTTPError as error:
            await _record(
                log,
                source,
                url,
                shape,
                cost,
                attempt,
                started,
                None,
                type(error).__name__,
            )
            if last:
                raise SourceError(source, f"request failed: {error}") from error
        else:
            await _record(log, source, url, shape, cost, attempt, started, response, "")
            if response.status_code == httpx.codes.OK:
                return response
            wait = _retry_after(response)
            if (
                last
                or not _retryable(response.status_code)
                or (wait is not None and wait > retry.max_delay_seconds)
            ):
                raise SourceError(
                    source, f"HTTP {response.status_code}: {_error_reason(response)}"
                )
            if wait is not None:
                await retry.sleep(wait)
                continue
        await retry.sleep(retry.delay(attempt))
    raise AssertionError("unreachable")  # pragma: no cover


async def _record(  # noqa: PLR0913
    log: ApiRequestLog | None,
    source: str,
    url: str,
    shape: RequestShape,
    cost: float,
    attempt: int,
    started: float,
    response: httpx.Response | None,
    error: str,
) -> None:
    """Count one attempt, and write it to the request log if there is one."""
    if response is None:
        outcome = "network_error"
    elif response.status_code == httpx.codes.OK:
        outcome = "ok"
    else:
        outcome = "http_error"
    PROVIDER_ATTEMPTS.labels(source, outcome).inc()
    PROVIDER_SECONDS.labels(source, outcome).observe(time.monotonic() - started)
    if log is None:
        return
    await log.record(
        ApiRequest(
            at=dt.datetime.now(dt.UTC),
            source=source,
            endpoint=url,
            run_id=current_run_id(),
            attempt=attempt,
            location_count=shape.locations,
            variable_count=shape.variables,
            days=shape.days,
            weighted_calls_estimate=cost,
            outcome=outcome,
            status_code=response.status_code if response is not None else None,
            latency_ms=round((time.monotonic() - started) * 1000),
            response_bytes=len(response.content) if response is not None else None,
            error=error or None,
        )
    )


def _retry_after(response: httpx.Response) -> float | None:
    """Seconds the server asked us to wait, when it says so in seconds."""
    value = response.headers.get("Retry-After")
    try:
        return max(0.0, float(value)) if value is not None else None
    except ValueError:
        # An HTTP date: fall back to our own backoff
        return None


def _error_reason(response: httpx.Response) -> str:
    """The API's own explanation when it sends one, else the start of the body."""
    try:
        reason = response.json().get("reason")
    except (ValueError, AttributeError):
        reason = None
    return str(reason) if reason else response.text[:200]
