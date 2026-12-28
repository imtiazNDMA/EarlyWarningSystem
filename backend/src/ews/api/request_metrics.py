"""Count and time every API request, by normalized route and how it ended.

A pure ASGI middleware, so a streamed response is timed until it closes and a
client that disconnects is seen as one. The route is the template the router
matched (``/runs/{run_id}/events``), never the path, and a path nothing matched
is ``unmatched``: neither ids nor probing can multiply the series.
"""

import asyncio
import time

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ews.core.metrics import (
    HTTP_IN_FLIGHT,
    HTTP_REQUESTS,
    HTTP_SECONDS,
    HTTP_STREAM_SECONDS,
)

METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
SERVICE = "api"
CLIENT_ERROR = 400
SERVER_ERROR = 500


def _template(scope: Scope) -> str:
    """The matched route's template, with the prefix its router was included under.

    The router keeps a route's own path; the prefix (``/api``) is the part of the
    request path before the match.
    """
    route = scope.get("route")
    if route is None:
        return "unmatched"
    path: str = scope["path"]
    for start in range(len(path)):
        if route.path_regex.match(path[start:]):
            return path[:start] + str(route.path)
    return str(route.path)


class _Request:
    """What one request did, as the ASGI messages go by."""

    def __init__(self) -> None:
        self.started = time.monotonic()
        self.status: int | None = None
        self.streamed = False
        self.finished = False
        self.disconnected = False
        self.raised: str | None = None

    def saw_received(self, message: Message) -> None:
        if message["type"] == "http.disconnect":
            self.disconnected = True

    def saw_sent(self, message: Message) -> None:
        if message["type"] == "http.response.start":
            self.status = message["status"]
            self.streamed = any(
                name.lower() == b"content-type"
                and value.startswith(b"text/event-stream")
                for name, value in message.get("headers", [])
            )
        elif message["type"] == "http.response.body":
            # BaseHTTPMiddleware still closes the body after the client has gone
            self.finished = not (message.get("more_body", False) or self.disconnected)

    @property
    def outcome(self) -> str:
        if self.raised:
            return self.raised
        # A response cut short by the client is a cancellation, not a success
        if self.disconnected and not self.finished:
            return "cancelled"
        if self.status is None or self.status >= SERVER_ERROR:
            return "server_error"
        return "client_error" if self.status >= CLIENT_ERROR else "success"

    def record(self, scope: Scope) -> None:
        template = _template(scope)
        method = scope["method"] if scope["method"] in METHODS else "OTHER"
        elapsed = time.monotonic() - self.started
        HTTP_REQUESTS.labels(template, method, self.outcome).inc()
        if self.streamed:
            HTTP_STREAM_SECONDS.labels(template, self.outcome).observe(elapsed)
        else:
            HTTP_SECONDS.labels(template, method, self.outcome).observe(elapsed)


class RequestMetricsMiddleware:
    """Records ``ews_http_*`` for each HTTP request."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = _Request()

        async def watching_receive() -> Message:
            message = await receive()
            request.saw_received(message)
            return message

        async def watching_send(message: Message) -> None:
            request.saw_sent(message)
            await send(message)

        HTTP_IN_FLIGHT.labels(SERVICE).inc()
        try:
            await self.app(scope, watching_receive, watching_send)
        except asyncio.CancelledError:
            request.raised = "cancelled"
            raise
        except TimeoutError:
            request.raised = "timeout"
            raise
        except Exception:
            request.raised = "server_error"
            raise
        finally:
            HTTP_IN_FLIGHT.labels(SERVICE).dec()
            request.record(scope)
