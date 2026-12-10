"""Retrieve a matched deterministic ECMWF rainfall sample for the pilot."""

import argparse
import datetime as dt
import hashlib
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import httpx

SOURCES = {
    "ecmwf": "https://data.ecmwf.int/forecasts",
    "google": "https://storage.googleapis.com/ecmwf-open-data",
}
MODELS = {"ifs": "od", "aifs-single": "ai"}
MAX_INDEX = 2 * 1024 * 1024
MAX_MESSAGE = 8 * 1024 * 1024


def _read_bounded(response: httpx.Response, limit: int) -> bytes:
    data = bytearray()
    for chunk in response.iter_bytes(chunk_size=65536):
        if len(data) + len(chunk) > limit:
            raise ValueError("ECMWF response exceeds the size limit")
        data.extend(chunk)
    return bytes(data)


def _rain_record(index: bytes, run: dt.datetime, model: str) -> dict[str, Any]:
    records = [json.loads(line) for line in index.splitlines() if line.strip()]
    matches = [
        row
        for row in records
        if isinstance(row, dict)
        and row.get("date") == run.strftime("%Y%m%d")
        and row.get("time") == run.strftime("%H00")
        and row.get("class") == MODELS[model]
        and row.get("model", "ifs") == model
        and row.get("stream") == "oper"
        and row.get("type") == "fc"
        and row.get("levtype") == "sfc"
        and row.get("param") == "tp"
        and row.get("step") in ("24", "0-24")
    ]
    if len(matches) != 1:
        raise ValueError(f"{model}: expected one +24h surface precipitation record")
    fields: dict[str, Any] = matches[0]
    return fields


def _fetch(
    http: httpx.Client, base: str, run: dt.datetime, model: str
) -> tuple[bytes, dict[str, Any]]:
    stem = f"{base}/{run:%Y%m%d/%Hz}/{model}/0p25/oper/{run:%Y%m%d%H}0000-24h-oper-fc"
    index_url, object_url = f"{stem}.index", f"{stem}.grib2"
    with http.stream("GET", index_url) as response:
        response.raise_for_status()
        fields = _rain_record(_read_bounded(response, MAX_INDEX), run, model)
    data = fetch_message(http, object_url, fields)
    return data, {
        "model": model,
        "file": f"{model}.grib2",
        "index_url": index_url,
        "object_url": object_url,
        "index_record": fields,
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def fetch_message(http: httpx.Client, object_url: str, fields: dict[str, Any]) -> bytes:
    """Fetch and check the exact GRIB2 message named by an object's index."""
    offset, length = fields.get("_offset"), fields.get("_length")
    if type(offset) is not int or type(length) is not int:
        raise ValueError("Invalid ECMWF index byte range")
    if offset < 0 or not 20 <= length <= MAX_MESSAGE:
        raise ValueError("ECMWF index byte range exceeds limits")
    end = offset + length - 1
    with http.stream(
        "GET",
        object_url,
        headers={"Range": f"bytes={offset}-{end}", "Accept-Encoding": "identity"},
    ) as response:
        response.raise_for_status()
        content_range = response.headers.get("Content-Range", "")
        match = re.fullmatch(rf"bytes {offset}-{end}/([0-9]+)", content_range)
        if response.status_code != 206 or match is None or int(match[1]) <= end:
            raise ValueError("Unexpected ECMWF Content-Range or HTTP status")
        data = _read_bounded(response, length)
    if not (
        len(data) == length
        and data.startswith(b"GRIB")
        and data[7] == 2
        and int.from_bytes(data[8:16], "big") == length
        and data.endswith(b"7777")
    ):
        raise ValueError("Invalid ECMWF GRIB2 message framing")
    return data


def ingest(http: httpx.Client, base: str, run: dt.datetime, root: Path) -> Path:
    """Publish the pair atomically so a partial download cannot look complete."""
    if (
        run.utcoffset() != dt.timedelta(0)
        or run.hour not in (0, 6, 12, 18)
        or any((run.minute, run.second, run.microsecond))
    ):
        raise ValueError("Expected a UTC initialization at 00, 06, 12 or 18 hours")
    destination = root / f"{run:%Y%m%d%H}z-tp24-0p25"
    manifest = destination / "manifest.json"
    if destination.exists():
        manifest.stat()
        return manifest
    with TemporaryDirectory(dir=root) as temporary:
        staging = Path(temporary) / "bundle"
        staging.mkdir()
        fields = []
        for model in MODELS:
            data, field = _fetch(http, base, run, model)
            (staging / field["file"]).write_bytes(data)
            fields.append(field)
        (staging / manifest.name).write_text(
            json.dumps(
                {
                    "initialization_utc": run.isoformat(),
                    "lead_hours": 24,
                    "grid_degrees": 0.25,
                    "retrieved_at_utc": dt.datetime.now(dt.UTC).isoformat(),
                    "validation": "index and GRIB2 framing only",
                    "attribution": f"© {run.year} European Centre for Medium-Range "
                    "Weather Forecasts (ECMWF). Source: https://www.ecmwf.int. "
                    "ECMWF accepts no liability for errors, omissions, availability, "
                    "or loss or damage from use.",
                    "license": "https://creativecommons.org/licenses/by/4.0/",
                    "fields": fields,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        staging.rename(destination)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, help="UTC initialization: YYYYMMDDHH")
    parser.add_argument("--output", required=True, type=Path, help="Existing directory")
    parser.add_argument("--source", choices=SOURCES, default="ecmwf")
    args = parser.parse_args()
    try:
        if not re.fullmatch(r"[0-9]{10}", args.run):
            raise ValueError("Expected --run in YYYYMMDDHH format")
        run = dt.datetime.strptime(args.run, "%Y%m%d%H").replace(tzinfo=dt.UTC)
        with httpx.Client(timeout=30) as http:
            print(ingest(http, SOURCES[args.source], run, args.output))
    except (httpx.HTTPError, ValueError, OSError) as error:
        parser.exit(1, f"ECMWF pilot: {error}\n")


if __name__ == "__main__":
    main()
