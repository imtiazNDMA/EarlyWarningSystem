# /// script
# requires-python = ">=3.12"
# dependencies = [
#   "earthkit-data>=1.2", "earthkit-geo>=1.1", "earthkit-utils>=1.0", "findlibs>=0.1.4"
# ]
# ///
"""Inspect a stored +24 h pair at the Islamabad registry point (Linux/WSL)."""

import argparse
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from earthkit.data import from_source
from earthkit.geo.distance import GeoKDTree, haversine_distance
from earthkit.utils.units import convert_array


def point_report(manifest_path: Path) -> dict[str, object]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    registry = (
        Path(__file__).resolve().parents[1] / "src/ews/districts/data/districts.json"
    )
    district = next(
        row
        for row in json.loads(registry.read_text(encoding="utf-8"))
        if row["id"] == "islamabad"
    )
    target = (district["lat"], district["lon"])
    start = dt.datetime.fromisoformat(manifest["initialization_utc"])
    end = start + dt.timedelta(hours=24)
    results = []
    for record in manifest["fields"]:
        model = record["model"]
        if model not in ("ifs", "aifs-single"):
            raise ValueError(f"Unexpected model: {model}")
        path = manifest_path.with_name(f"{model}.grib2")
        if hashlib.sha256(path.read_bytes()).hexdigest() != record["sha256"]:
            raise ValueError(f"{model}: checksum mismatch")
        (field,) = from_source("file", str(path)).to_fieldlist()
        expected = {
            "shortName": "tp",
            "stepType": "accum",
            "stepUnits": 1,
            "startStep": 0,
            "endStep": 24,
            "gridType": "regular_ll",
            "iDirectionIncrementInDegrees": 0.25,
            "jDirectionIncrementInDegrees": 0.25,
            "dataDate": int(start.strftime("%Y%m%d")),
            "dataTime": start.hour * 100,
            "validityDate": int(end.strftime("%Y%m%d")),
            "validityTime": end.hour * 100,
        }
        for key, value in expected.items():
            if field.metadata(key) != value:
                raise ValueError(f"{model}: incompatible GRIB metadata for {key}")
        units = field.metadata("units")
        if units != {"ifs": "m", "aifs-single": "kg m**-2"}[model]:
            raise ValueError(f"{model}: unexpected precipitation units {units}")
        lat, lon = field.geography.latlons()
        lat, lon = lat.ravel(), lon.ravel()
        indices, _ = GeoKDTree(lat, lon).nearest_point(target)
        index = int(indices.item())
        gridpoint = (float(lat[index]), float(lon[index]))
        value = field.to_numpy(flatten=True)[index : index + 1]
        # A kg/m² of liquid-water equivalent corresponds to 1 mm of depth.
        mm = float((convert_array(value, "mm", "m") if units == "m" else value)[0])
        if not math.isfinite(mm) or mm < 0:
            raise ValueError(f"{model}: missing or invalid precipitation at Islamabad")
        results.append(
            {
                "model": model,
                "initialization_utc": start.isoformat(),
                "valid_end_utc": end.isoformat(),
                "native_units": units,
                "gridpoint": gridpoint,
                "distance_km": float(haversine_distance(target, gridpoint)) / 1000,
                "precipitation_mm": mm,
                "sha256": record["sha256"],
            }
        )
    if {point["model"] for point in results} != {"ifs", "aifs-single"} or len(
        results
    ) != 2:
        raise ValueError("Expected exactly one result per model")
    return {
        "district": "Islamabad",
        "requested_point": target,
        "method": "nearest grid point; 0–24 h accumulation converted to mm",
        "attribution": manifest["attribution"],
        "license": manifest["license"],
        "forecasts": results,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--output", type=Path, help="Atomically publish a JSON report")
    args = parser.parse_args()
    report = json.dumps(point_report(args.manifest), indent=2) + "\n"
    if args.output is None:
        print(report, end="")
    else:
        with TemporaryDirectory(dir=args.output.parent) as staging:
            path = Path(staging) / args.output.name
            path.write_text(report, encoding="utf-8")
            path.replace(args.output)
