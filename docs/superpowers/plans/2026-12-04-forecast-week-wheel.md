# Forecast Week Wheel Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the district sidebar's temperature and rainfall charts with an animated, interactive week wheel synced to the map's day strip.

**Architecture:** A pure module maps WMO weather codes to conditions and a district's signals to per-day hazard marks. A `WeatherIcon` component draws animated condition glyphs. A `WeekWheel` SVG component renders segments, centre and roving-focus keyboard selection. `ForecastView` composes wheel, readout and table, and takes the selected day from `App`'s existing `day` state.

**Tech Stack:** React 19, TypeScript, Tailwind 4 (`src/index.css`), Vitest + Testing Library. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-04-forecast-week-wheel-design.md`

## Global Constraints

- Yellow, orange and red appear only as severity (`LEVEL_COLOURS`); icons and segment shades use ink, panel, line, wash, signal and blue-greys.
- Every animation stops under `@media (prefers-reduced-motion: reduce)`.
- The first day's label reads exactly `Today`; other days use the short weekday (`Sat`).
- Poor air quality (`poor_air_quality`) never produces a wheel hazard mark.
- Do not hand-write API types; use `DailyForecast`, `Forecast`, `Signal` from `src/api/client.ts`.
- Run from `frontend/`: `npm test`, `npm run lint`, `npm run typecheck`, `npm run build`.

## Review Focus

- `weather_code` null or an unlisted code (e.g. 4) → neutral cloud, label `Conditions not given` / `Cloudy`; never throws. (Task 1)
- A forecast with fewer than seven days (stale or short) → the wheel draws that many segments. (Task 3)
- The map's selected day is not among the forecast dates (forecast fetched yesterday) → the wheel shows the first day, nothing crashes. (Task 4)
- Null temperatures or precipitation → `–` in the centre, readout and table. (Task 4)
- A signal whose `days_over` date is outside the forecast → ignored. (Task 1)

---

### Task 1: Conditions and hazard days

**Files:**
- Create: `frontend/src/features/forecast/weather.ts`
- Test: `frontend/src/features/forecast/weather.test.ts`

**Interfaces:**
- Produces:
  - `type ConditionKind = 'clear' | 'partly' | 'cloudy' | 'fog' | 'rain' | 'snow' | 'thunder'`
  - `condition(code: number | null): { kind: ConditionKind; label: string }`
  - `type HazardDay = { level: Level; hazards: string[] }` (hazards most severe first, then `ICON_HAZARDS` order, then name)
  - `hazardDays(signals: Signal[], districtId: string): Map<string, HazardDay>` keyed by ISO date

WMO mapping (label in brackets): 0 clear (Clear); 1 partly (Mainly clear); 2 partly (Partly cloudy); 3 cloudy (Overcast); 45, 48 fog (Fog); 51–57 rain (Drizzle); 61–67, 80–82 rain (Rain; 65, 82 → Heavy rain); 71–77, 85, 86 snow (Snow; 75, 86 → Heavy snow); 95–99 thunder (Thunderstorm); null → cloudy (Conditions not given); any other → cloudy (Cloudy).

- [ ] **Step 1: Write the failing tests**

```ts
it.each([
  [0, 'clear', 'Clear'], [2, 'partly', 'Partly cloudy'], [3, 'cloudy', 'Overcast'],
  [45, 'fog', 'Fog'], [53, 'rain', 'Drizzle'], [65, 'rain', 'Heavy rain'],
  [75, 'snow', 'Heavy snow'], [85, 'snow', 'Snow'], [96, 'thunder', 'Thunderstorm'],
  [null, 'cloudy', 'Conditions not given'], [4, 'cloudy', 'Cloudy'],
])('code %s is %s', (code, kind, label) => {
  expect(condition(code)).toEqual({ kind, label })
})

it('marks each day of a district signal with its highest level', () => {
  const days = hazardDays([
    signal({ district_id: 'skardu', hazard: 'heavy_snow', level: 'moderate', days_over: ['2026-12-05'] }),
    signal({ district_id: 'skardu', hazard: 'strong_wind', level: 'severe', days_over: ['2026-12-05', '2026-12-09'] }),
    signal({ district_id: 'skardu', hazard: 'poor_air_quality', level: 'extreme', days_over: ['2026-12-06'] }),
    signal({ district_id: 'gilgit', hazard: 'heavy_rain', level: 'extreme', days_over: ['2026-12-05'] }),
  ], 'skardu')
  expect(days.get('2026-12-05')).toEqual({ level: 'severe', hazards: ['strong_wind', 'heavy_snow'] })
  expect(days.get('2026-12-09')).toEqual({ level: 'severe', hazards: ['strong_wind'] })
  expect(days.has('2026-12-06')).toBe(false)
})
```

(`signal()` is a local factory filling the other `Signal` fields.) Outside-forecast dates are simply keys nobody reads; Task 4's test covers that they're ignored.

- [ ] **Step 2: Run `npx vitest run src/features/forecast/weather.test.ts`** → FAIL (module not found)
- [ ] **Step 3: Implement `condition` and `hazardDays` in `weather.ts`** (reuse `LEVELS`, `ICON_HAZARDS`)
- [ ] **Step 4: Run the test** → PASS
- [ ] **Step 5: Commit** `feat: map weather codes to conditions and signals to hazard days`

### Task 2: Animated weather icons

**Files:**
- Create: `frontend/src/features/forecast/WeatherIcon.tsx`
- Modify: `frontend/src/index.css` (append `.wx` rules beside the `.hz-*` rules)
- Test: `frontend/src/features/forecast/weather.test.ts` (add a `describe('WeatherIcon')`)

**Interfaces:**
- Consumes: `ConditionKind` (Task 1)
- Produces: `WeatherIcon({ kind, size, x?, y? }: { kind: ConditionKind; size: number; x?: number; y?: number })` → an `<svg>` (nestable inside another SVG via x/y) with `aria-hidden="true"`, class `wx wx-<kind>`, viewBox `0 0 36 36`.

Glyphs as in the approved mockup (`.superpowers/brainstorm/.../week-wheel-refined.html`, `icon()`): sun with rotating rays; sun behind a drifting cloud; drifting cloud; three sliding fog lines; cloud with falling drops; cloud with falling flakes; cloud with a flashing bolt. Classes: `wx-rays`, `wx-drift`, `wx-drop`, `wx-flake`, `wx-fog`, `wx-bolt`; drops, flakes and fog lines stagger with `--i`.

- [ ] **Step 1: Failing test:** for each of the seven kinds, `render(<svg><WeatherIcon kind={kind} size={30} /></svg>)` yields one `svg.wx.wx-${kind}` with `aria-hidden="true"`; `rain` has 3 `.wx-drop`, `snow` 3 `.wx-flake`, `thunder` 1 `.wx-bolt`, `clear` 1 `.wx-rays`.
- [ ] **Step 2: Run** → FAIL
- [ ] **Step 3: Implement the component and the CSS**, including `@media (prefers-reduced-motion: reduce) { .wx * { animation: none !important; } }`
- [ ] **Step 4: Run** → PASS
- [ ] **Step 5: Commit** `feat: animated weather condition icons`

### Task 3: The week wheel

**Files:**
- Create: `frontend/src/features/forecast/WeekWheel.tsx`
- Test: `frontend/src/features/forecast/WeekWheel.test.tsx`

**Interfaces:**
- Consumes: `condition`, `HazardDay` (Task 1); `WeatherIcon` (Task 2); `LEVEL_COLOURS`, `hazardLabel`
- Produces: `WeekWheel(props: { days: DailyForecast[]; selected: number; onSelect: (index: number) => void; onPreview: (index: number | null) => void; hazards: Map<string, HazardDay> })`

Behaviour:
- An SVG `role="radiogroup"` `aria-label="Forecast day"`, viewBox wide enough that outer labels never clip (mockup used `-16 0 272 240` with ring radii 60–96).
- `days.length` segments clockwise from 12 o'clock, each a `role="radio"` with `aria-checked`, `tabIndex` 0 only on the selected one, and `aria-label` `"<Weekday> <d Month>, <condition label>, high <n>°"` (append `, <Level> <hazard labels>` when marked). Segment fill by kind from a fixed blue-grey scale (mockup `wheelFill`).
- Each segment shows `WeatherIcon` and the high; its day label sits outside the ring (`Today` for index 0). A marked day gets a rim dot in `LEVEL_COLOURS[level]`.
- The centre shows the previewed-or-selected day: large icon, high, `low · weekday`.
- The selected segment is translated 5 px outward and outlined in ink.
- Pointer enter on a segment → `onPreview(i)`; pointer leave of the group → `onPreview(null)`; click → `onSelect(i)`. Arrow Right/Down → `onSelect((selected+1) % n)` and focus moves to it; Left/Up the reverse; Home/End → first/last.
- Centre and labels are `pointer-events: none`.

- [ ] **Step 1: Failing tests:**
  - renders 7 radios for 7 days; the first is named `/^Fri 4 Dec/`, and the text `Today` appears, `Tdy` doesn't
  - renders 3 radios for a 3-day forecast
  - `selected={1}` → that radio has `aria-checked="true"` and `tabIndex=0`, the others `-1`
  - clicking the 3rd radio calls `onSelect(2)`; hovering it calls `onPreview(2)`; leaving the group calls `onPreview(null)`
  - focus the selected radio, press `{ArrowRight}` → `onSelect(2)`; `{ArrowLeft}` from 0 → `onSelect(6)`; `{End}` → `onSelect(6)`
  - a hazard map entry for day 2 → its radio's name ends with `Severe strong wind, heavy snow` and a rim dot has fill `#E8730C`
- [ ] **Step 2: Run** → FAIL
- [ ] **Step 3: Implement `WeekWheel`**, segment geometry as in the mockup's `renderK` (`arc`, `mid`)
- [ ] **Step 4: Run** → PASS
- [ ] **Step 5: Commit** `feat: week wheel for the district forecast`

### Task 4: Forecast view and map sync

**Files:**
- Modify: `frontend/src/features/forecast/ForecastView.tsx` (remove `TemperatureChart`, `RainChart`, `DayColumns`, `GridLine`, `roundedTopBar` and their constants)
- Modify: `frontend/src/features/forecast/ForecastSection.tsx` (pass the new props through)
- Modify: `frontend/src/App.tsx:296-297`
- Test: `frontend/src/features/forecast/ForecastView.test.tsx` (rewrite chart-specific tests)

**Interfaces:**
- Consumes: Tasks 1–3
- Produces:
  - `ForecastView({ forecast, selectedDay, onSelectDay, signals }: { forecast: Forecast; selectedDay?: string; onSelectDay?: (day: string) => void; signals?: Signal[] })`
  - `ForecastSection({ districtId, selectedDay, onSelectDay, signals })` with the same three optional props

Behaviour:
- `selected` index = index of `selectedDay` in `forecast.days`, else 0. Clicking a segment calls `onSelectDay(days[i].date)`. Preview state is local and shows in centre and readout. When `onSelectDay` is absent the view keeps its own selection (so the component still works standalone).
- Readout card (`data-testid="forecast-readout"`): date label, condition label, `high° / low°`, `Rain x.x mm`, `Snow x.x cm`, `n% chance`, `Gusts n km/h`, and one chip per hazard (`<Level> <hazard>` on `LEVEL_COLOURS` background).
- Table adds columns Conditions, Snow cm, Chance %, Gusts km/h.
- Stale notice and attribution unchanged.
- `App` passes `selectedDay={day}`, `onSelectDay={setDay}` and the selected district's signals (`signals.data?.signals.filter(s => s.district_id === selectedDistrict.id)`). The map strip ignores a date it doesn't list.

- [ ] **Step 1: Failing tests** (keep the stale-notice, no-days and attribution tests; replace chart ones):
  - readout shows the first day until a segment is hovered; hover the Sat segment → readout `Sat 5 Dec`; leaving restores the first day
  - `selectedDay="2026-12-05"` → Sat is checked; clicking Mon calls `onSelectDay('2026-12-07')`
  - `selectedDay="2026-11-30"` (not in the forecast) → first day checked, no error
  - a day with null temperatures and precipitation shows `–` in readout and table
  - a `heavy_snow` moderate signal on `2026-12-05` → readout for Sat contains `Moderate heavy snow`; a signal dated `2026-12-20` changes nothing
  - the table has headers `Conditions`, `Snow cm`, `Chance %`, `Gusts km/h`
  - without `onSelectDay`, clicking a segment still changes the checked radio
- [ ] **Step 2: Run** → FAIL
- [ ] **Step 3: Implement**, then wire `ForecastSection` and `App`
- [ ] **Step 4: Run `npm test && npm run lint && npm run typecheck && npm run build`** → all pass
- [ ] **Step 5: Commit** `feat: forecast panel shows the week wheel, synced with the map's day`

### Task 5: Browser check and ship

- [ ] **Step 1:** Rebuild `web` (`docker compose up -d --build web`); in the browser pick Skardu: the wheel shows seven segments with `Today` first and animated icons; clicking a segment moves the map's day strip and its hazard icons; choosing a day on the strip selects it on the wheel; the readout and table match `/api/districts/skardu/forecast`; with reduced motion emulated, icons are still.
- [ ] **Step 2:** Add `.superpowers/` to `.gitignore`.
- [ ] **Step 3:** Open GitHub issues: one for this feature (labels `enhancement`, `frontend`), one follow-up for the hourly meteogram (blocked by #73, notes the quota cost from #79).
- [ ] **Step 4:** Commit the spec and plan with the work, push `feature/forecast-week-wheel`, open a PR that `Closes #<feature issue>`, wait for CI, merge, tick the issue's criteria and confirm it closed.
