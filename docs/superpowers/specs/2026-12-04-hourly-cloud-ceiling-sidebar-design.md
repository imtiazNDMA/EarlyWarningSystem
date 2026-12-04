# Hourly Cloud Ceiling and a Calmer District Sidebar

Approved mockup: `.superpowers/brainstorm/1275-1796358566/content/sidebar-cloud-ceiling.html`
(the "Proposed" panel). The hourly direction was chosen from 21 options as H9, the cloud ceiling.

## Intent

The district sidebar should be easy to read at a glance by duty staff, and it should
show how a chosen day unfolds hour by hour. Today it is narrow, small-type and
text-heavy, and it only shows daily values. The week wheel (#112) picks the day; the
cloud ceiling shows that day's 24 hours.

## Goals

- An hour-by-hour chart for the selected day: a cloud ceiling whose depth follows cloud
  cover, rain and snow hanging from it, a temperature line with labels, night shading
  and a row of wind arrows with speeds.
- A sidebar that is larger and calmer: 384 px wide on desktop, 15 px body text,
  18–30 px figures, and only the text a reader needs.
- Selecting a day (wheel or map day strip) switches both the wheel and the hourly chart.

## Non-goals

- No change to monitoring cycles, screening, the analyst or alerts. Hourly data is for
  display only.
- No new hazards, thresholds or severity logic in the frontend.
- No mobile redesign: on narrow screens the panel already spans the width; it only
  inherits the new type sizes.

## Anti-goals

- Doubling the Open-Meteo quota every monitoring cycle for a display feature.
- Losing information a forecaster relies on: hazard marks, the stale-forecast warning,
  the accessible table, the required data links.
- Colour that competes with alert severity: yellow, orange and red stay reserved.

## Constraints

- Open-Meteo CC BY 4.0: a link to `https://open-meteo.com/` must sit next to wherever
  its data is shown (`docs/sources.md:124`). Copernicus (CAMS) credit stays with air
  quality.
- Every source request goes through `ews.sources.transport.send` and is logged with its
  weighted-call estimate. Raw payloads are stored as `source_snapshots` before use.
- API types are generated (`npm run generate:api`); never hand-written.
- Charts are hand-written SVG with a table of the same values; animation stops under
  `prefers-reduced-motion`.
- Forecast days are counted in Pakistan time (`Asia/Karachi`).

## Approaches considered (backend)

1. **Add hourly variables to the existing forecast request.** One snapshot serves both,
   but every monitoring cycle fetches hourly data for every district. With 9 daily plus
   10 hourly variables a location costs about 1.9 weighted calls instead of 1, on every
   cycle, for data the cycle never reads.
2. **A separate on-demand hourly fetch (chosen, the builder's call recorded here).** A new
   endpoint fetches hourly data for one district when a person opens it, stores it as its
   own snapshot (`source = "open-meteo-hourly"`) and reuses it while it is fresh, exactly
   as the daily endpoint does with `current_forecast_snapshot`. Ten hourly variables keep
   a request at 1 weighted call. Cost follows how often districts are viewed, not the
   cycle count, and cycles are untouched.
3. **Derive hourly from daily values.** Rejected: it would invent data.

## Design

### Backend

- `ews.sources.open_meteo` gains `HOURLY_VARIABLES` (API name → field) and
  `HourlyForecast` (one hour, missing values `None`), `parse_hourly(payload)`, and a
  `fetch_hourly(location, days)` on the client (or a sibling client) using `send` with
  `RequestShape(1, len(HOURLY_VARIABLES), days)` and the same `Asia/Karachi` timezone.
  Variables: `temperature_2m`, `precipitation`, `snowfall`, `precipitation_probability`,
  `weather_code`, `cloud_cover`, `wind_speed_10m`, `wind_direction_10m`,
  `wind_gusts_10m`, `is_day`.
- `ews.forecasts.service` reuses its snapshot logic for the hourly source: latest
  snapshot if younger than `forecast_max_age_seconds`, else fetch and store; on a
  `SourceError` fall back to the latest stored snapshot marked stale; 502 when nothing is
  stored.
- `GET /api/districts/{district_id}/forecast/hourly` returns `HourlyForecastOut`
  (`district_id`, `source`, `fetched_at`, `stale`, `hours: list[HourlyForecast]`), each
  hour carrying its local ISO time. 404 for an unknown district, as the daily route.
- Regenerate `openapi.json` and the frontend schema.

### Frontend

**Panel**
- `App.tsx`: the panel container goes from `md:w-80` to `md:w-96`.
- `DistrictPanel`: province and name stay at the top; the "Forecast point" block goes,
  and the coordinates move to the name's `title` tooltip.
- A two-tile strip under the name:
  - Alerts: "● None" in signal teal when the district has no active alerts. When it has
    any, the tile is replaced by the existing alert list at full width, unchanged in its
    severity colours.
  - Air · PM2.5: the value with a small "µg/m³". The "Forecast for <date>" line and the
    long caption go; "—" when no value.
- The "Active alerts" heading and "No active alerts for this district." sentence go
  (the tile says it).

**Week**
- A "This week" label, then the wheel at the new width with larger labels: day names
  about 12.5 px, segment temperatures 12 px, centre temperature 28 px.
- The day readout becomes four tiles: high / low, precipitation, chance, gusts km/h.
  The precipitation tile shows `precipitation_mm` (water equivalent, snow included) as
  its figure; on a day with snowfall a second small line gives the snow depth, e.g.
  "1.8 cm snow". Rain and snow are never added together. The condition name is already
  in the wheel's centre and accessible name.
- Hazard chips for the day stay, under the tiles, as today.

**Hour by hour**
- A heading "<Day> <date>, hour by hour", then a one-line hour readout: icon, time,
  temperature, condition, chance and amount. The amount is snow depth in cm for an hour
  with snowfall, else precipitation in mm, and is left out for a dry hour. It shows the
  hovered hour, else the current hour on today, else 12:00.
- The cloud ceiling SVG (about 344 × 250 in a 384 px panel):
  - A ceiling with a scalloped edge whose depth follows `cloud_cover`.
  - Rain curtains (deep blue gradient) and snow curtains (light blue with outlined
    flakes) hanging from it, their length following `precipitation` (mm, one scale for
    both), a curtain being snow when that hour has snowfall; falling-streak and
    falling-flake animation.
  - A 3 px temperature line with 13 px labels every three hours.
  - Night hours (from `is_day`) shaded with small moon marks.
  - The hour axis (00, 06, 12, 18) below the ground line, then wind arrows pointing
    downwind with speeds every three hours.
  - Hovering or moving a finger shows a guide line and a dot on the temperature, and
    updates the hour readout. Arrow keys move the hour when the chart has focus.
- While hourly data loads, a quiet skeleton of the chart's height shows. If it fails,
  one line ("Hourly forecast unavailable") shows and the rest of the panel stays.
- A stale hourly forecast shows the same warning style as the daily one.

**Data credits** (licence; each set of figures carries its own link, so a credit is
never off-screen from its data or missing when the other section fails)
- The air-quality tile strip keeps one small line under it: links to Open-Meteo.com and
  Copernicus (the existing `AirQualityAttribution`, shortened). Shown only with a value.
- The forecast section's footer carries the Open-Meteo.com link.

**Footer**
- One line: "Show as a table" on the left; on the right, the Open-Meteo.com link.
  "Open-Meteo forecast, fetched …" moves into the table and the stale notice.
- The table keeps the daily rows. Hourly values for the selected day get their own
  table in the same disclosure.

**Selection**
- The hourly chart always shows the selected day: the wheel's selection, which is App's
  shared `day` state. Clicking a day on the wheel or the map strip switches both.

## Left to the builder

- Component names and file layout under `features/forecast/`.
- Exact sizes, within the figures above, and skeleton styling.
- Whether the hourly client is a method or a sibling class.
- Test split, following the repository's patterns: backend parse, service and route
  tests with `httpx.MockTransport`; frontend pure helpers and components; a browser
  smoke test for the panel and animation.

## Tracking

Implements #113 (hourly meteogram) and extends #112's panel.
