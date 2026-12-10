# ECMWF rainfall pilot: IFS and AIFS Single

This pilot supports [#118](https://github.com/imtiazNDMA/EarlyWarningSystem/issues/118)
and provides the raw artifacts and point comparison for the next slices,
[#119](https://github.com/imtiazNDMA/EarlyWarningSystem/issues/119) and
[#123](https://github.com/imtiazNDMA/EarlyWarningSystem/issues/123).

## Run it

From `backend/`, choose a recent UTC initialization with both +24 h indexes
available and pass an existing directory outside Git for forecast artifacts:

```sh
uv run python -m ews.sources.ecmwf --run 2026120718 --output /path/to/archive
```

Replace the example initialization as it ages out of Open Data. Use
`--source google` to select the Google mirror explicitly. Each field and its
index come from the same source. The command downloads two global messages
via byte ranges, validates the index and GRIB2 framing, and writes the original
messages and a manifest with SHA-256 checksums. It only publishes the pair when
both messages pass those checks. Repeating the same run reuses the saved bundle.

From `backend/` on Linux or WSL, decode the saved pair with earthkit:

```sh
uv run evals/ecmwf_point.py /path/to/archive/2026120718z-tp24-0p25/manifest.json
```

The decoder checks the saved checksums and the GRIB parameter, grid, reference
time, valid time and accumulation window. It returns the nearest model grid
point to the Islamabad district registry location and its 24-hour precipitation
total in millimetres. It does not interpolate or estimate district-wide rainfall.

## District meteograms

From `backend/` on Linux or WSL, publish each model for a recent UTC initialization
and use an existing archive directory:

```sh
for model in ifs aifs-single; do
  PYTHONPATH=src uv run evals/ecmwf_meteogram.py --run 2026120718 \
    --model "$model" --source google --output /path/to/meteograms
done
```

Set `EWS_ECMWF_METEOGRAM_DIRECTORY` in the API process to the archive directory.
For containers, mount it read-only and use the container path. Select a district
and choose **ECMWF IFS** or **ECMWF AIFS Single** under **Forecast source**.
The publisher defaults to all registry districts and +144 h; `--district islamabad`
and `--hours 30` give a smaller preview. Refresh by publishing a newer run.

The charts show temperature, cloud cover, wind speed and interval precipitation
from the nearest 0.25° grid point. IFS is sampled every three hours and AIFS Single
every six hours. The daily high, low and maximum wind are sampled extrema. For
estimated daily precipitation, intervals crossing midnight are split in
proportion to their overlap with each Pakistan calendar day; a day without
24 hours of precipitation coverage shows no total.

## Live validation · 8 December 2026

Both messages used the 7 December 18:00 UTC initialization, valid to 8 December
18:00 UTC. The `oper/fc` indexes list surface `tp` at step `24` on the `0p25`
grid. GRIB2 confirms the `regular_ll` grid, `stepType=accum`, `stepUnits=1`
(hours), `startStep=0`, and `endStep=24` for both models.

| Product | GRIB units | Indexed bytes | Islamabad nearest-point result |
| --- | --- | ---: | ---: |
| IFS deterministic | m | 387,416 | 0 mm |
| AIFS Single | kg m⁻² of water | 358,876 | 0 mm |

Both nearest grid points were 33.75°N, 73.00°E, approximately 14.7 km from
the registry location. The sample contains zero precipitation at that point;
it does not evaluate forecast accuracy or agreement in wet conditions.

- The ECMWF origin and Google mirror produced identical SHA-256 checksums for
  both messages. The combined **746,292 bytes** exclude indexes and HTTP overhead.
- The successful mirror fetch took about **3.6 s** wall time and **41 MiB** peak
  RSS under Ubuntu on WSL. Point decoding and extraction took about **1.6 s**
  wall time and **279 MiB** peak RSS. These are single-run measurements.
- For the newer 8 December 00:00 UTC initialization, both hosts had the +24 h AIFS
  Single index, while both returned 404 for the corresponding IFS index at the
  time of the check. The presence of one model does not make a paired run ready.

Data: © 2026 European Centre for Medium-Range Weather Forecasts (ECMWF).
Source: [ECMWF Open Data](https://data.ecmwf.int/forecasts/), licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). ECMWF does not accept
any liability whatsoever for any error or omission in the data, their
availability, or for any loss or damage arising from their use. The reported
values are nearest-grid-point extractions expressed in millimetres.
