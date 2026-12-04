# Hourly Cloud Ceiling and Calmer Sidebar Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show the selected day's hourly forecast as an animated cloud ceiling, and make the district sidebar larger and less text-heavy.

**Architecture:** The backend gains an on-demand hourly fetch with its own snapshot source (`open-meteo-hourly`) behind `GET /api/districts/{id}/forecast/hourly`, sharing the daily endpoint's fresh/stale snapshot logic. The frontend adds pure hourly helpers, a `CloudCeiling` SVG component and an `HourlySection` that loads data. The panel is restyled: 384 px wide, a two-tile alerts/air strip, four day tiles and a short footer.

**Tech Stack:** FastAPI, SQLAlchemy async, pytest + `httpx.MockTransport`; React 19, TypeScript, TanStack Query, Tailwind 4, Vitest + Testing Library.

**Spec:** `docs/superpowers/specs/2026-12-04-hourly-cloud-ceiling-sidebar-design.md` (mockup: `.superpowers/brainstorm/1275-1796358566/content/sidebar-cloud-ceiling.html`)

## Global Constraints

- Hourly data is display-only: cycles, screening, analyst and alerts are not touched.
- Hourly variables, exactly ten: `temperature_2m`, `precipitation`, `snowfall`, `precipitation_probability`, `weather_code`, `cloud_cover`, `wind_speed_10m`, `wind_direction_10m`, `wind_gusts_10m`, `is_day`; timezone `Asia/Karachi`.
- Every request goes through `ews.sources.transport.send` with a `RequestShape`; payloads are stored as `source_snapshots` before use.
- An `https://open-meteo.com/` link sits beside forecast values and beside the air-quality value; Copernicus credit stays with air quality.
- Rain and snow are never summed: figures use `precipitation` (mm); snow depth (cm) is a separate line only when snowfall > 0.
- Yellow, orange, red only for severity; animations stop under `prefers-reduced-motion`.
- API types are generated: after route/schema changes run `uv run python -m ews.api.openapi` then `npm run generate:api`.
- Gates: backend `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`; frontend `npm test`, `npm run lint`, `npm run typecheck`, `npm run build`.

## Review Focus

- Hourly payload has fewer than 24 hours for a day (forecast starts mid-day or last day is cut) → the chart draws the hours it has; nothing indexes past the end. (Task 3, Task 4)
- Hourly values are `null` (temperature, cloud cover, precipitation) → no `NaN` in SVG paths; the line breaks or skips, readout shows `–`. (Task 3, Task 4)
- Hourly fetch fails but daily succeeds → one "Hourly forecast unavailable" line, the wheel and tiles still render. (Task 6)
- The selected day isn't in the hourly data (stale snapshot from yesterday) → "No hourly forecast for this day", no crash. (Task 6)
- A district with active alerts → the alert list shows at full width with its severity colours, not squeezed into a tile. (Task 5)

---

### Task 1: Hourly source parsing and fetch

**Files:**
- Modify: `backend/src/ews/sources/open_meteo.py`
- Test: `backend/tests/test_open_meteo.py`

**Interfaces:**
- Produces:
  - `HOURLY_SOURCE = "open-meteo-hourly"`
  - `HOURLY_VARIABLES: dict[str, str]` API name → field: `temperature_2m→temperature_c`, `precipitation→precipitation_mm`, `snowfall→snowfall_cm`, `precipitation_probability→precipitation_probability_pct`, `weather_code→weather_code`, `cloud_cover→cloud_cover_pct`, `wind_speed_10m→wind_speed_kmh`, `wind_direction_10m→wind_direction_deg`, `wind_gusts_10m→wind_gusts_kmh`, `is_day→is_day`
  - `class HourlyForecast(BaseModel)`: `time: dt.datetime` (naive local time as sent), the ten fields above as `float | None` except `weather_code: int | None` and `is_day: bool | None`
  - `parse_hourly(payload: dict[str, Any]) -> list[HourlyForecast]` raising `SourceError(HOURLY_SOURCE, …)` like `parse_daily`
  - `OpenMeteoForecastClient.fetch_hourly(location: Location, days: int) -> dict[str, Any]` returning the raw payload after `parse_hourly` succeeds; logs `RequestShape(1, 10, days)` under `HOURLY_SOURCE`

- [ ] **Step 1: Failing tests** in a new `class TestFetchHourly` using the file's `client_answering`/`answer` helpers:
  - `test_asks_for_the_ten_hourly_variables`: request params `hourly` equals the comma-joined ten names, `timezone == "Asia/Karachi"`, `forecast_days == "7"`, no `daily` param
  - `test_parses_hours`: a payload with `hourly.time = ["2026-12-04T00:00", "2026-12-04T01:00"]` and each variable a two-item list → `parse_hourly` gives 2 hours, `hours[1].time == dt.datetime(2026, 12, 4, 1)`, `hours[0].is_day is False` for `is_day: [0, 1]`
  - `test_missing_variable_is_a_source_error`: drop `cloud_cover` → `SourceError` whose message names `cloud_cover`
  - `test_null_values_stay_none`: `temperature_2m: [None, 1.5]` → `hours[0].temperature_c is None`
- [ ] **Step 2: Run** `uv run pytest tests/test_open_meteo.py -k Hourly` → FAIL (`ImportError`)
- [ ] **Step 3: Implement** the interfaces above, sharing the JSON/shape handling with `_fetch`
- [ ] **Step 4: Run** the same → PASS; `uv run ruff check . && uv run mypy` clean
- [ ] **Step 5: Commit** `feat: fetch and parse Open-Meteo hourly forecasts`

### Task 2: Hourly endpoint

**Files:**
- Modify: `backend/src/ews/forecasts/service.py`, `backend/src/ews/api/routers/forecasts.py`, `backend/tests/conftest.py` (add `RECORDED_HOURLY`; `Upstream.handle` answers a request with an `hourly` param with it when `payload_for` is None)
- Generated: `backend/openapi.json` (or wherever `ews.api.openapi` writes), `frontend/src/api/schema.d.ts`; add `export type HourlyForecast` and `HourlyForecastResponse` aliases in `frontend/src/api/client.ts`
- Test: `backend/tests/test_forecasts.py`

**Interfaces:**
- Consumes: Task 1
- Produces:
  - `current_hourly_snapshot(session, client, district, max_age: dt.timedelta, days: int) -> tuple[SourceSnapshot, bool]` in `ews.forecasts.service`, with `current_forecast_snapshot` and it both calling one private `_current_snapshot(session, district, source, max_age, fetch: Callable[[], Awaitable[dict[str, Any]]])`
  - `class HourlyForecastOut(BaseModel)`: `district_id`, `source`, `fetched_at`, `stale`, `hours: list[HourlyForecast]`
  - `GET /api/districts/{district_id}/forecast/hourly` → `HourlyForecastOut`; 404 unknown district; 502 when the source fails and nothing is stored. Uses `settings.forecast_max_age_seconds` and `settings.forecast_days`.

`RECORDED_HOURLY`: 48 hours from `2026-10-08T00:00`, plausible values, `is_day` 1 for 07–17.

- [ ] **Step 1: Failing tests** in `class TestDistrictHourlyForecast`:
  - `test_fetches_and_returns_hours`: 200, `source == "open-meteo-hourly"`, `stale is False`, `len(hours) == 48`, `hours[0]["time"] == "2026-10-08T00:00:00"`
  - `test_stored_as_its_own_snapshot`: one `SourceSnapshot` with `source == "open-meteo-hourly"`; the daily snapshot is not created
  - `test_recent_snapshot_is_reused`: two calls → `upstream.calls == 1`
  - `test_stale_when_source_fails`: store an old hourly snapshot, set `upstream.failing = True` → 200, `stale is True`
  - `test_502_when_failing_and_nothing_stored` and `test_404_for_unknown_district`
  - the existing daily `TestDistrictForecast` tests still pass unchanged
- [ ] **Step 2: Run** `uv run pytest tests/test_forecasts.py` → new tests FAIL (404 route)
- [ ] **Step 3: Implement** the service refactor and route
- [ ] **Step 4: Run** full backend gates → pass; `uv run python -m ews.api.openapi`; in `frontend/` `npm run generate:api`; add the client aliases; `npm run typecheck` clean
- [ ] **Step 5: Commit** `feat: hourly forecast endpoint with its own snapshots`

### Task 3: Hourly helpers and query

**Files:**
- Create: `frontend/src/features/forecast/hourly.ts`, `frontend/src/features/forecast/hourly.test.ts`
- Modify: `frontend/src/features/forecast/ForecastSection.tsx` (export a `useHourlyForecast(districtId)` hook beside `useForecast`, same options, key `['districts', id, 'forecast', 'hourly']`)

**Interfaces:**
- Consumes: `HourlyForecast` alias (Task 2), `condition` from `weather.ts`
- Produces:
  - `hoursOn(hours: HourlyForecast[], day: string) -> HourlyForecast[]` (hours whose `time` starts with the ISO date, in order)
  - `startHour(hours: HourlyForecast[], day: string, now: Date) -> number` → index into `hoursOn(...)`: the current Pakistan-time hour when `day` is today, else the 12:00 hour, else 0
  - `hourAmount(hour: HourlyForecast) -> string | null`: `"0.7 cm"` when `snowfall_cm > 0`, else `"0.2 mm"` when `precipitation_mm > 0`, else `null`
  - `snowLine(snowfallCm: number | null) -> string | null`: `"1.8 cm snow"` when > 0, else `null`

- [ ] **Step 1: Failing tests**: `hoursOn` picks only `2026-12-05` hours from a 48-hour list; `startHour` with `now = 2026-12-04T09:30:00Z` (14:30 PKT) and day `2026-12-04` → index of 14:00; day `2026-12-05` → index of 12:00; a day with 6 hours (00–05) → 0; `hourAmount` snow/rain/dry/null cases; `snowLine(0)`, `snowLine(null)` → null, `snowLine(1.8)` → `"1.8 cm snow"`
- [ ] **Step 2: Run** `npx vitest run src/features/forecast/hourly.test.ts` → FAIL
- [ ] **Step 3: Implement** (Pakistan hour via `Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Karachi', hour: '2-digit', hourCycle: 'h23' })`)
- [ ] **Step 4: Run** → PASS
- [ ] **Step 5: Commit** `feat: hourly forecast helpers and query`

### Task 4: Cloud ceiling chart

**Files:**
- Create: `frontend/src/features/forecast/CloudCeiling.tsx`, `CloudCeiling.test.tsx`
- Modify: `frontend/src/index.css` (`.cc-drop`, `.cc-flake` animations reusing `hz-fall`/`hz-drift`; reduced-motion rule)

**Interfaces:**
- Consumes: Task 3 helpers, `WeatherIcon`, `condition`, `degrees`
- Produces: `CloudCeiling({ hours, selected, onSelect }: { hours: HourlyForecast[]; selected: number; onSelect: (index: number) => void })`

Drawing, from the approved mockup (viewBox `0 0 344 250`, ground at y 186):
- ceiling path with scalloped edge at depth `10 + cloud_cover/100 * 46` (null → 0)
- per hour with `precipitation_mm > 0`: a curtain of length `34 + precipitation_mm * 120` (capped at the ground) using the rain gradient, or the snow gradient with outlined flakes when `snowfall_cm > 0`
- night shading for hours with `is_day === false`, temperature line 3 px with 13 px labels every third hour (skip null points; split the path at them), hour labels `00:00 06:00 12:00 18:00` under the ground, wind arrows rotated `wind_direction_deg + 180` with speeds every third hour
- a focusable `<svg role="img" tabIndex={0} aria-label="Hourly forecast chart">`; pointer move sets the hour; ArrowLeft/ArrowRight move by one, Home/End jump
- above the chart, the hour line (`data-testid="hour-readout"`): `WeatherIcon`, `HH:00`, degrees, condition label, chance `%`, and `hourAmount` when not null

- [ ] **Step 1: Failing tests**:
  - renders one curtain per wet hour: a 24-hour fixture with 5 rain and 3 snow hours → 5 `[data-curtain="rain"]`, 3 `[data-curtain="snow"]`
  - readout for `selected={14}` contains `14:00`, `4°`, `Drizzle`, `85%`, `0.2 mm`; a snow hour shows `0.7 cm`; a dry hour shows no `mm`
  - `{ArrowRight}` on the focused chart calls `onSelect(15)`; `{End}` → `onSelect(23)`
  - `pointerMove` at the chart's far right calls `onSelect(23)` (stub `getBoundingClientRect`)
  - a fixture with `temperature_c: null` at hour 3 and `cloud_cover_pct: null` everywhere renders with no `NaN` in any `d` attribute
  - a 6-hour fixture renders 6 hour columns without throwing
- [ ] **Step 2: Run** → FAIL
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run** → PASS; lint and typecheck clean
- [ ] **Step 5: Commit** `feat: cloud ceiling chart for the hourly forecast`

### Task 5: Panel header and summary tiles

**Files:**
- Modify: `frontend/src/App.tsx` (both `md:w-80` → `md:w-96`; pass alerts and air quality to the new summary instead of `AirQualityView` + "Active alerts" block), `frontend/src/features/districts/DistrictPanel.tsx` (drop "Forecast point" block; `title={formatDegreesMinutes(lat, lon)}` on the `h2`; larger name `text-3xl`), `frontend/src/features/air-quality/AirQualityAttribution.tsx` (short form: links "Open-Meteo.com" and "Copernicus", keep hrefs)
- Create: `frontend/src/features/districts/DistrictSummary.tsx`, `DistrictSummary.test.tsx`
- Delete or slim: `AirQualityView.tsx` and its test move into `DistrictSummary` (keep its "no value" case)
- Modify tests: `AirQualityView.test.tsx` → `DistrictSummary.test.tsx`; `alerts.test.tsx` only if `AlertList`'s empty text changes (it doesn't; the summary doesn't render `AlertList` when empty)

**Interfaces:**
- Produces: `DistrictSummary({ alerts, airQuality, onOpenRun }: { alerts: Alert[] | undefined; airQuality: AirQuality | undefined; onOpenRun?: OpenRun })`
  - `alerts` undefined (loading) → alerts tile shows `…`
  - `alerts` empty → tile "Alerts" / "● None"
  - `alerts` non-empty → `AlertList` at full width above the air tile
  - air tile: "Air · PM2.5", value `toFixed(1)` with small `µg/m³`, or `—`; `AirQualityAttribution` below the strip only when a value exists

- [ ] **Step 1: Failing tests** in `DistrictSummary.test.tsx`: no alerts → text `None` and no `article`/alert cards; one alert → its card is rendered and `None` is absent; PM2.5 `5.71` → `5.7`; null value → `—` and no Open-Meteo link; value present → link named `Open-Meteo.com` with `href="https://open-meteo.com/"` and a `Copernicus` link. In `DistrictPanel` test (create if absent): name has `title` `35°23′N 75°42′E` for Skardu's coordinates; no text `Forecast point`.
- [ ] **Step 2: Run** → FAIL
- [ ] **Step 3: Implement**; type sizes per spec (body `text-[15px]`, tile values `text-xl font-extrabold`)
- [ ] **Step 4: Run** `npm test && npm run lint && npm run typecheck` → pass
- [ ] **Step 5: Commit** `feat: calmer district header with alert and air-quality tiles`

### Task 6: Day tiles, hourly section and footer

**Files:**
- Modify: `frontend/src/features/forecast/ForecastView.tsx` (readout → four tiles; hazard chips kept under them; footer), `WeekWheel.tsx` (labels 12.5 px, segment temps 12 px, centre 28 px, viewBox widened as needed), `ForecastSection.tsx` (render `HourlySection` below `ForecastView`)
- Create: `frontend/src/features/forecast/HourlySection.tsx`, `HourlySection.test.tsx`
- Modify tests: `ForecastView.test.tsx`, `WeekWheel.test.tsx` for changed text

**Interfaces:**
- Consumes: Tasks 3–4, `useHourlyForecast`
- Produces: `HourlySection({ districtId, day }: { districtId: string; day: string })`: heading `"<Sat> <5 Dec>, hour by hour"` (via `dayLabel`), then `CloudCeiling` for `hoursOn(data.hours, day)` with local selected-hour state reset by `startHour` when `day` changes; pending → skeleton `role="status"` "Loading hourly forecast…" (visually a bar of the chart's height); error → "Hourly forecast unavailable"; no hours for the day → "No hourly forecast for this day"; `stale` → the daily stale notice style.

`ForecastView` day tiles (`data-testid="forecast-readout"` stays on their container):
- `4° / 0°` labelled "High / low"; `precipitation_mm` `toFixed(1)` labelled "mm", plus `snowLine(snowfall_cm)` when not null; `n%` "Chance"; gusts number "Gusts km/h"; null → `–`
- footer row: "Show as a table" disclosure on the left, `Open-Meteo.com` link on the right; the "Open-Meteo forecast, fetched …" line moves inside the disclosure

`ForecastSection` passes `selectedDay ?? forecast.days[0].date` to `HourlySection`.

- [ ] **Step 1: Failing tests**:
  - `ForecastView`: readout contains `High / low`, `Chance`, `Gusts km/h`; a day with `snowfall_cm: 1.8` shows `1.8 cm snow`, a day with `0` doesn't; rain and snow are not summed (`precipitation_mm: 2.2, snowfall_cm: 1.8` → `2.2`, never `4.0`); the Open-Meteo link is present outside the disclosure; existing hazard-chip, stale and table tests still pass
  - `HourlySection` (mock `api.GET` as other query tests do, or wrap a `QueryClient` with seeded data): heading for `2026-12-05` reads `Sat 5 Dec, hour by hour`; error → `Hourly forecast unavailable` while nothing throws; a day absent from the hours → `No hourly forecast for this day`; changing `day` prop resets the readout to that day's start hour; its own "Show hours as a table" disclosure holds one row per hour of the day with columns Time, Conditions, °C, mm, Snow cm, Chance %, Wind km/h, Gusts km/h (the spec put it in the daily disclosure; it lives here because only this section holds the hourly data)
- [ ] **Step 2: Run** → FAIL
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run** all frontend gates → pass
- [ ] **Step 5: Commit** `feat: hour-by-hour cloud ceiling under the week wheel`

### Task 7: Browser check and ship

- [ ] **Step 1:** `docker compose up -d --build api web`; open Skardu: panel 384 px; tiles show None and PM2.5 with credit links; wheel labels larger; day tiles; cloud ceiling for today with curtains in wet hours; hovering and arrow keys update the hour line; clicking Sat on the wheel and on the map strip switches the chart; reduced motion stops curtain animation; `api_requests` shows `open-meteo-hourly` rows with weighted calls `1.0`.
- [ ] **Step 2:** Comment on #113 that it's implemented on-demand; open the PR "Hourly cloud ceiling and calmer district sidebar" with `Closes #113`, wait for CI, merge, tick #113's criteria, confirm closed.
