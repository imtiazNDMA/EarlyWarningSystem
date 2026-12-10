# /// script
# requires-python = ">=3.12"
# dependencies = [
#   "earthkit-data>=1.2", "earthkit-geo>=1.1", "earthkit-meteo>=1.2",
#   "earthkit-utils>=1.0", "findlibs>=0.1.4", "httpx", "pydantic-settings",
#   "sqlalchemy[asyncio]"
# ]
# ///
"""Publish native-resolution ECMWF district meteograms (Linux/WSL)."""

import argparse
import datetime as dt
import hashlib
import json
import math
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from earthkit.data import from_source
from earthkit.geo.distance import GeoKDTree
from earthkit.meteo import wind
from earthkit.utils.units import convert_array

from ews.districts.registry import packaged_districts
from ews.forecasts.meteogram import PKT, Meteogram, daily_snapshots
from ews.sources.ecmwf import MAX_INDEX, MODELS, SOURCES, _read_bounded, fetch_message
from ews.sources.open_meteo import HourlyForecast

PARAMS = ("2t", "10u", "10v", "tcc", "tp")


def forecast_step(http, base, run, model, lead, raw, districts):
    stem = (
        f"{base}/{run:%Y%m%d/%Hz}/{model}/0p25/oper/{run:%Y%m%d%H}0000-{lead}h-oper-fc"
    )
    with http.stream("GET", f"{stem}.index") as response:
        response.raise_for_status()
        index = [
            json.loads(line)
            for line in _read_bounded(response, MAX_INDEX).splitlines()
            if line
        ]
    valid = run + dt.timedelta(hours=lead)
    fields = {}
    for param in PARAMS:
        if lead == 0 and param == "tp":
            continue
        (record,) = [
            row
            for row in index
            if row.get("param") == param
            and row.get("levtype") == "sfc"
            and row.get("date") == run.strftime("%Y%m%d")
            and row.get("time") == run.strftime("%H00")
            and row.get("type") == "fc"
            and row.get("stream") == "oper"
            and row.get("class") == MODELS[model]
            and row.get("model", "ifs") == model
            and row.get("step") in (str(lead), f"0-{lead}")
        ]
        data = fetch_message(http, f"{stem}.grib2", record)
        sha = hashlib.sha256(data).hexdigest()
        with TemporaryDirectory(dir=raw) as tmp:
            stage = Path(tmp) / "field.grib2"
            stage.write_bytes(data)
            path = raw / f"{sha}.grib2"
            if not path.exists():
                stage.replace(path)
        fields[param] = from_source("file", str(path)).to_fieldlist()[0]
    return extract_step(fields, run, valid, lead, model, districts)


def extract_step(fields, run, valid, lead, model, districts):
    typical = fields["2t"]
    units = {
        "2t": {"K"},
        "10u": {"m s**-1"},
        "10v": {"m s**-1"},
        "tcc": {"(0 - 1)", "~", "1", "%", "(%)"},
        "tp": {"m" if model == "ifs" else "kg m**-2"},
    }
    for param, field in fields.items():
        if (
            field.metadata("dataDate") != int(run.strftime("%Y%m%d"))
            or field.metadata("dataTime") != run.hour * 100
            or field.metadata("validityDate") != int(valid.strftime("%Y%m%d"))
            or field.metadata("validityTime") != valid.hour * 100
            or field.metadata("md5GridSection") != typical.metadata("md5GridSection")
            or field.metadata("units") not in units[param]
        ):
            raise ValueError(f"{model} +{lead} h: incompatible {param} metadata")
        if param == "tp" and tuple(
            field.metadata(key)
            for key in ("stepType", "stepUnits", "startStep", "endStep")
        ) != ("accum", 1, 0, lead):
            raise ValueError(f"{model} +{lead} h: unexpected accumulation window")
    lat, lon = typical.geography.latlons()
    lat, lon = lat.ravel(), lon.ravel()
    tree = GeoKDTree(lat, lon)
    indices = [
        int(tree.nearest_point((d["lat"], d["lon"]))[0].item()) for d in districts
    ]
    values = {
        param: field.to_numpy(flatten=True)[indices] for param, field in fields.items()
    }
    values["2t"] = convert_array(values["2t"], "degC", "K")
    if fields["tcc"].metadata("units") not in {"%", "(%)"}:
        values["tcc"] = values["tcc"] * 100
    if lead and model == "ifs":
        values["tp"] = values["tp"] * 1000
    speeds = wind.speed(values["10u"], values["10v"]) * 3.6
    return valid.astimezone(PKT).replace(tzinfo=None), [
        (
            (float(lat[i]), (float(lon[i]) + 180) % 360 - 180),
            finite(values["2t"][pos]),
            finite(values["tcc"][pos]),
            finite(speeds[pos]),
            finite(values["tp"][pos]) if lead else 0.0,
        )
        for pos, i in enumerate(indices)
    ]


def finite(value):
    return float(value) if math.isfinite(value) else None


def publish(base, run, model, horizon, root, districts):
    cadence = 3 if model == "ifs" else 6
    output = root / model
    raw = root / "raw"
    output.mkdir(exist_ok=True)
    raw.mkdir(exist_ok=True)
    with httpx.Client(timeout=30) as http, ThreadPoolExecutor(max_workers=4) as pool:
        futures = [
            pool.submit(forecast_step, http, base, run, model, lead, raw, districts)
            for lead in range(0, horizon + 1, cadence)
        ]
        steps = [future.result() for future in futures]
    for pos, district in enumerate(districts):
        grid = steps[0][1][pos][0]
        previous = None
        hours = []
        for time, samples in steps:
            point, temperature, clouds, speed, cumulative = samples[pos]
            if point != grid:
                raise ValueError(f"{model}: forecast grid moved for {district['id']}")
            delta = (
                cumulative - previous
                if cumulative is not None and previous is not None
                else None
            )
            previous = cumulative
            hours.append(
                HourlyForecast(
                    time=time,
                    temperature_c=temperature,
                    cloud_cover_pct=clouds,
                    wind_speed_kmh=speed,
                    precipitation_mm=max(0.0, delta)
                    if delta is not None and delta >= -0.001
                    else None,
                    snowfall_cm=None,
                    precipitation_probability_pct=None,
                    weather_code=None,
                    wind_direction_deg=None,
                    wind_gusts_kmh=None,
                    is_day=None,
                )
            )
        report = Meteogram(
            district_id=district["id"],
            source=model,
            initialization=run,
            fetched_at=dt.datetime.now(dt.UTC),
            gridpoint=grid,
            cadence_hours=cadence,
            days=daily_snapshots(hours, cadence),
            hours=hours,
        )
        with TemporaryDirectory(dir=output) as staging:
            temp = Path(staging) / "report.json"
            temp.write_text(report.model_dump_json(), encoding="utf-8")
            temp.replace(output / f"{district['id']}.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, help="UTC initialization YYYYMMDDHH")
    parser.add_argument("--source", choices=SOURCES, default="ecmwf")
    parser.add_argument("--model", choices=MODELS, required=True)
    parser.add_argument(
        "--hours", type=int, default=144, help="Forecast horizon (6–144 h)"
    )
    parser.add_argument(
        "--district", action="append", help="District ID; default is all"
    )
    parser.add_argument(
        "--output", type=Path, required=True, help="Existing archive directory"
    )
    args = parser.parse_args()
    if len(args.run) != 10 or not args.run.isascii() or not args.run.isdigit():
        parser.error("Use YYYYMMDDHH for --run")
    run = dt.datetime.strptime(args.run, "%Y%m%d%H").replace(tzinfo=dt.UTC)
    if run.hour % 6 or not 6 <= args.hours <= 144 or args.hours % 6:
        parser.error("Use a synoptic run and a multiple of 6 hours between 6 and 144")
    districts = [
        d for d in packaged_districts() if not args.district or d["id"] in args.district
    ]
    if not districts or (
        args.district and {d["id"] for d in districts} != set(args.district)
    ):
        parser.error("Unknown district ID")
    publish(SOURCES[args.source], run, args.model, args.hours, args.output, districts)
    print(f"Published {args.model} for {len(districts)} districts.")
