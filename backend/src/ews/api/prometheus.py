"""A small client for Prometheus's query API, which only the backend can reach."""

import math

import httpx


class PrometheusError(Exception):
    """Prometheus could not be queried, or did not answer with a result."""


class PrometheusClient:
    """Runs instant PromQL queries against the private Prometheus server."""

    def __init__(
        self, http: httpx.AsyncClient, base_url: str, timeout_seconds: float
    ) -> None:
        self._http = http
        self._url = f"{base_url.rstrip('/')}/api/v1/query"
        self._timeout = timeout_seconds

    async def query(self, promql: str) -> list[tuple[dict[str, str], float | None]]:
        """The vector a query returns: each series' labels and value.

        A value Prometheus cannot compute (such as a quantile with no samples)
        comes back as ``None``, not as zero.
        """
        try:
            response = await self._http.get(
                self._url, params={"query": promql}, timeout=self._timeout
            )
            response.raise_for_status()
            body = response.json()
            if body["status"] != "success" or body["data"]["resultType"] != "vector":
                raise PrometheusError("unexpected result")
            return [
                (series["metric"], _number(series["value"][1]))
                for series in body["data"]["result"]
            ]
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as error:
            raise PrometheusError(type(error).__name__) from error


def _number(raw: str) -> float | None:
    value = float(raw)
    return None if math.isnan(value) else value
