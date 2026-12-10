"""Cross-origin access is an explicit allow-list and inputs are bounded."""

import httpx
import pytest
from httpx import AsyncClient
from pydantic import ValidationError

from ews.api.app import create_app
from ews.core.settings import Settings

ALLOWED = "https://ews.example.org"


def client_for(**settings: object) -> AsyncClient:
    app = create_app(Settings(_env_file=None, **settings))  # type: ignore[arg-type]
    return AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def preflight(client: AsyncClient, origin: str) -> httpx.Response:
    return await client.options(
        "/api/alerts",
        headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
    )


class TestCors:
    async def test_no_origin_is_allowed_unless_configured(self) -> None:
        async with client_for() as client:
            response = await preflight(client, ALLOWED)

        assert "access-control-allow-origin" not in response.headers

    async def test_a_listed_origin_is_allowed_and_another_is_not(self) -> None:
        async with client_for(cors_allowed_origins=[ALLOWED]) as client:
            allowed = await preflight(client, ALLOWED)
            other = await preflight(client, "https://evil.example.com")

        assert allowed.headers["access-control-allow-origin"] == ALLOWED
        assert "access-control-allow-origin" not in other.headers

    @pytest.mark.parametrize("origin", ["*", "example.org"])
    def test_a_wildcard_or_bare_host_is_refused(self, origin: str) -> None:
        with pytest.raises(ValidationError, match="explicit"):
            Settings(_env_file=None, cors_allowed_origins=[origin])


class TestBounds:
    async def test_an_oversized_body_is_refused_before_it_is_read(self) -> None:
        async with client_for(max_request_bytes=100) as client:
            response = await client.post(
                "/api/auth/login",
                content=b"x" * 101,
                headers={"Content-Type": "application/json"},
            )

        assert response.status_code == 413

    async def test_an_overlong_filter_is_rejected(self, client: AsyncClient) -> None:
        for path, name in [
            ("/api/alerts", "province"),
            ("/api/alerts", "hazard"),
            ("/api/alerts", "district_id"),
            ("/api/districts", "province"),
        ]:
            response = await client.get(path, params={name: "x" * 65})
            assert response.status_code == 422, (path, name)
