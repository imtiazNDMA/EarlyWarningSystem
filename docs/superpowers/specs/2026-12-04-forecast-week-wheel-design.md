# Forecast week wheel: design

Status: approved 2026-12-04 (option K of the mockup rounds in `.superpowers/brainstorm/`).

## Intent

The district sidebar's forecast is two small charts (temperature range, rainfall). It
should look professional, show the weather conditions with animation, and be more
interactive. Readers are duty forecasters and reviewers first, the public second.

## Approaches considered

1. **Redesign on the daily data already stored** (frontend only). Chosen, as option K.
2. **True hourly meteogram**: needs hourly Open-Meteo variables, more quota (#79) and an
   API change. Deferred to a follow-up issue until the Open-Meteo plan (#73) is decided.
3. Both in sequence: 1 now, 2 as the follow-up. This is the path taken.

Sixteen visual directions were mocked; the owner picked **K, the week wheel**.

## Design

- **The wheel** replaces the temperature and rainfall charts in `ForecastView`. Seven ring
  segments, one per forecast day, clockwise from the top, each shaded by its condition and
  showing an animated condition icon and the day's high. Day names sit outside the ring;
  the first reads "Today". The centre shows the chosen day: a large animated icon, high,
  low and weekday.
- **Conditions** come from the WMO `weather_code` already in each day: clear, mainly
  clear/partly cloudy, overcast, fog, drizzle/rain, snow, thunderstorm. Unknown or null
  codes fall back to a neutral cloud with no label claim.
- **Icons** are ink outlines on the panel colour like the map's hazard icons; no yellow,
  orange or red, which stay reserved for severity. Animation is CSS and stops under
  `prefers-reduced-motion`.
- **Hazard marks**: a dot on the rim of each day that has a hazard signal for the district
  (from `GET /api/signals`, `days_over`), coloured by the highest level. Poor air quality
  is excluded, as on the map. The readout names the hazards. No thresholds are copied to
  the frontend.
- **Readout card** under the wheel: date, condition, high/low, rain mm, snow cm, rain
  chance, gusts km/h, and hazard chips.
- **Interaction**: hover previews a day in the centre and readout; leaving restores the
  selected day. Click, tap, or arrow keys (the wheel is one focusable group with
  `aria-activedescendant`-style labelling) select a day. The selected segment lifts out
  and is outlined.
- **Map sync**: the selected day is the app's existing `day` state, shared with the map's
  day strip, so choosing either moves both. A forecast date outside the strip leaves the
  strip as it is.
- **Table view** stays, gaining condition, snow, chance and gusts columns.
- Stale-forecast notice and attribution stay.

## Non-goals

Hourly data; changing the backend; restyling air quality or alerts sections.

## Left to the builder

Exact geometry and type sizes within the 288 px panel; segment shade values in the
existing palette; file split (a pure `weather.ts` for code → condition and a wheel
component are suggested).

## Testing

Unit tests for the code → condition mapping, the hazard-day helper, and the component:
segments and labels render, "Today" first, keyboard and click select and call back,
hover preview resets, readout values, table columns. A browser smoke test checks the
look, the animation and the map sync.
