"""Manually exercise the alert workflow with local LM Studio and fixture weather."""

# ruff: noqa: S101 -- assertions are smoke-check failures, not runtime guards

import argparse
import asyncio
import json
import re
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

import asyncpg
import httpx
from tests.conftest import (
    ADMIN_URL,
    CALM_AIR_QUALITY,
    Upstream,
    load_reference_data,
    run_migrations,
)
from tests.test_auth import signed_in
from tests.test_cycles import wet_in_lahore

from ews.api.app import create_app
from ews.core.settings import Settings
from ews.sources.open_meteo import OpenMeteoForecastClient
from ews.sources.open_meteo_air_quality import OpenMeteoAirQualityClient

# shortcut: only the Lahore heavy-rain fixture; use bilingual review for wider coverage.
_HEAVY_RAIN_UR = re.compile(r"\b(?:موسلا\s+دھار|تیز|شدید|بھاری)\s+بارش\b")


def quality_report(drafts: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Score repeated outputs for the fixed severe Lahore rain fixture."""
    if len(drafts) < 2:
        raise ValueError("Severity stability requires at least two live outputs.")
    expected = "severe"
    severities = [draft["severity"] for draft in drafts]
    explicit_hazard = [
        any(
            _HEAVY_RAIN_UR.search(draft[key] or "")
            for key in ("headline_ur", "body_ur")
        )
        for draft in drafts
    ]
    return {
        "case": "lahore-heavy-rain-v1",
        "expected_severity": expected,
        "observed_severities": severities,
        "severity_stable": len(set(severities)) == 1,
        "severity_matches_fixture": all(value == expected for value in severities),
        "urdu_heavy_rain_by_run": explicit_hazard,
        "urdu_hazard_preserved": all(explicit_hazard),
    }


@asynccontextmanager
async def disposable_database() -> AsyncIterator[str]:
    name = f"ews_smoke_{uuid4().hex}"
    admin = await asyncpg.connect(ADMIN_URL)
    try:
        await admin.execute(f'CREATE DATABASE "{name}"')
        url = f"{ADMIN_URL.rsplit('/', 1)[0]}/{name}".replace(
            "postgresql://", "postgresql+asyncpg://", 1
        )
        try:
            await asyncio.to_thread(run_migrations, url)
            await load_reference_data(url)
            yield url
        finally:
            await admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
    finally:
        await admin.close()


async def smoke(base_url: str, *, available: bool) -> dict[str, Any]:
    async with disposable_database() as database_url:
        app = create_app(
            Settings(
                _env_file=None,
                environment="test",
                database_url=database_url,
                session_cookie_secure=False,
                llm_provider="lm_studio",
                llm_base_url=base_url,
                llm_model="qwen/qwen3.8-27b",
                llm_api_key=None,
                llm_fallback_api_key=None,
                llm_temperature=0,
                cycle_interval_minutes=0,
            )
        )
        weather, air = Upstream(), Upstream()
        weather.payload_for = wet_in_lahore
        air.payload_for = lambda _lat, _lon: CALM_AIR_QUALITY
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.MockTransport(weather.handle)
            ) as forecast,
            httpx.AsyncClient(transport=httpx.MockTransport(air.handle)) as air_quality,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client,
        ):
            app.state.forecast_client = OpenMeteoForecastClient(
                forecast, "https://weather.test"
            )
            app.state.air_quality_client = OpenMeteoAirQualityClient(
                air_quality, "https://air.test"
            )
            async with app.state.session_factory() as session:
                await signed_in(client, session, "smoke-admin", "admin")
            overview = await client.get("/api/monitoring/overview")
            model = overview.raise_for_status().json()["model"]
            print("Model:", model, flush=True)
            assert model["status"] == ("ok" if available else "unavailable"), model
            run = (await client.post("/api/runs")).raise_for_status().json()
            assert run["status"] == "succeeded", run
            timeline = (
                (await client.get(f"/api/monitoring/runs/{run['id']}/timeline"))
                .raise_for_status()
                .json()
            )
            assert timeline["complete"], timeline
            events: dict[str, list[dict[str, Any]]] = {}
            for stage in timeline["stages"]:
                print(stage["name"], stage["duration_ms"], "ms")
                for event in stage["events"]:
                    kind = event["type"]
                    events.setdefault(kind, []).append(event["payload"])
                    if kind.startswith(("analysis_", "tool_", "draft_", "urdu_")):
                        print(" ", kind, event["payload"])
            report = (await client.get("/api/monitoring/llm")).raise_for_status().json()
            print("Inference:", json.dumps(report, ensure_ascii=True))
            assert (await client.get("/api/alerts")).raise_for_status().json() == []
            queue = (await client.get("/api/review/queue")).raise_for_status().json()
            if len(queue) != 1:
                held = await client.get("/api/review/queue", params={"status": "held"})
                print("Review queue:", queue, "held:", held.raise_for_status().json())
            (pending,) = queue
            assert pending["status"] == "pending_review"
            assert pending["district_id"] == "lahore"
            assert pending["hazard"] == "heavy_rain"
            path = f"/api/review/alerts/{pending['id']}"
            draft = (await client.get(path)).raise_for_status().json()
            print("Draft:", json.dumps(draft, ensure_ascii=False))
            assert draft["evidence"]
            if available:
                assert draft["generated_by"] == "model"
                assert all(
                    draft[f"{key}_ur"] for key in ("headline", "body", "instructions")
                )
                assert any(event["ok"] for event in events.get("tool_result", []))
                for kind in ("draft_checked", "urdu_checked"):
                    assert any(event["passed"] for event in events.get(kind, [])), kind
                assert {call["node"] for call in report["recent"]} >= {
                    "analyse",
                    "draft",
                    "write_urdu",
                }
                assert report["p95_latency_ms"] is not None
            else:
                assert draft["generated_by"] == "rules"
                assert draft["headline_ur"] is None
                for kind in ("analysis_skipped", "urdu_skipped"):
                    assert events[kind][0]["reason"] == "model unavailable"
                assert report["calls"] == 0
            approved = await client.post(
                f"{path}/transitions", json={"action": "approve"}
            )
            assert approved.raise_for_status().json()["status"] == "active"
            (published,) = (await client.get("/api/alerts")).raise_for_status().json()
            assert published["id"] == pending["id"]
            return dict(draft)


async def main(quality_runs: int | None) -> int:
    print("=== Provider unavailable (unused local port) ===", flush=True)
    await smoke("http://127.0.0.1:1/v1", available=False)
    drafts = []
    for run in range(quality_runs or 1):
        print(f"=== Live Qwen {run + 1} ===", flush=True)
        drafts.append(await smoke("http://127.0.0.1:1234/v1", available=True))
    print("Workflow smoke checks passed.")
    if quality_runs is None:
        return 0
    report = quality_report(drafts)
    print("Quality evaluation:", json.dumps(report))
    return int(
        not all(
            report[key]
            for key in (
                "severity_stable",
                "severity_matches_fixture",
                "urdu_hazard_preserved",
            )
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quality-runs", type=int, help="Score two or more live runs.")
    args = parser.parse_args()
    if args.quality_runs is not None and args.quality_runs < 2:
        parser.error("--quality-runs must be at least 2")
    raise SystemExit(asyncio.run(main(args.quality_runs)))
