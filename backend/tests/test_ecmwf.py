"""The network contract for the paired ECMWF pilot artifacts."""

import datetime as dt
import hashlib
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from ews.api.app import create_app
from ews.core.settings import Settings
from ews.sources.ecmwf import ingest

RUN = dt.datetime(2026, 12, 7, 18, tzinfo=dt.UTC)
BASE = "https://ecmwf.test"
GRIB = b"GRIB\x00\x00\x00\x02" + (20).to_bytes(8, "big") + b"7777"


def reply(request: httpx.Request) -> httpx.Response:
    model = request.url.path.split("/")[3]
    if request.url.path.endswith(".index"):
        return httpx.Response(
            200,
            content=json.dumps(
                {
                    "date": "20261207",
                    "time": "1800",
                    "class": "ai" if model == "aifs-single" else "od",
                    "model": model,
                    "stream": "oper",
                    "type": "fc",
                    "levtype": "sfc",
                    "param": "tp",
                    "step": "24",
                    "_offset": 40,
                    "_length": len(GRIB),
                }
            ),
        )
    assert request.headers["Range"] == "bytes=40-59"
    return httpx.Response(
        206, headers={"Content-Range": "bytes 40-59/200"}, content=GRIB
    )


def test_stores_matched_fields_and_skips_download_on_repeat(tmp_path: Path) -> None:
    with httpx.Client(transport=httpx.MockTransport(reply)) as http:
        manifest = ingest(http, BASE, RUN, tmp_path)
    saved = json.loads(manifest.read_text(encoding="utf-8"))
    assert saved["initialization_utc"] == RUN.isoformat()
    assert [field["model"] for field in saved["fields"]] == ["ifs", "aifs-single"]
    for field in saved["fields"]:
        data = manifest.with_name(field["file"]).read_bytes()
        assert data == GRIB
        assert field["sha256"] == hashlib.sha256(GRIB).hexdigest()
    # A closed client cannot make another request.
    assert ingest(http, BASE, RUN, tmp_path) == manifest


@pytest.mark.parametrize("failure", ["missing", "ignored-range", "truncated"])
def test_incomplete_pair_is_never_published(tmp_path: Path, failure: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "aifs-single" in request.url.path and request.url.path.endswith(".grib2"):
            if failure == "missing":
                return httpx.Response(404)
            if failure == "ignored-range":
                return httpx.Response(200, content=GRIB)
            return httpx.Response(
                206, headers={"Content-Range": "bytes 40-59/200"}, content=GRIB[:-1]
            )
        return reply(request)

    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as http,
        pytest.raises((ValueError, httpx.HTTPStatusError)),
    ):
        ingest(http, BASE, RUN, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_api_serves_only_a_stored_matched_window(tmp_path: Path) -> None:
    path = tmp_path / "point.json"
    url = "/api/districts/islamabad/forecast/ecmwf"
    # Do not start the app lifespan: this endpoint needs neither DB nor network.
    client = TestClient(create_app(Settings(ecmwf_islamabad_report=path)))
    assert client.get(url).json() is None
    field = {
        "initialization_utc": RUN.isoformat(),
        "valid_end_utc": (RUN + dt.timedelta(hours=24)).isoformat(),
        "gridpoint": [33.75, 73.0],
        "distance_km": 14.7,
        "sha256": "a" * 64,
    }
    forecasts = [
        {**field, "model": "ifs", "native_units": "m", "precipitation_mm": 0},
        {
            **field,
            "model": "aifs-single",
            "native_units": "kg m**-2",
            "precipitation_mm": 12.5,
        },
    ]
    report = {
        "district": "Islamabad",
        "requested_point": [33.665, 73.121],
        "method": "Nearest grid point",
        "attribution": "ECMWF Open Data",
        "license": "https://creativecommons.org/licenses/by/4.0/",
        "forecasts": forecasts,
    }
    path.write_text(json.dumps(report), encoding="utf-8")
    response = client.get(url)
    assert response.status_code == 200
    assert [r["precipitation_mm"] for r in response.json()["forecasts"]] == [0, 12.5]
    forecasts[1]["valid_end_utc"] = (RUN + dt.timedelta(hours=18)).isoformat()
    path.write_text(json.dumps(report), encoding="utf-8")
    assert client.get(url).json() is None
