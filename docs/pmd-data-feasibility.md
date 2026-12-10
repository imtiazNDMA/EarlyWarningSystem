# PMD data feasibility

Checked 8 December 2026. The Pakistan Meteorological Department (PMD) Flood
Forecasting Division (FFD) has a documented, keyless city-weather JSON feed.
It is a practical starting point for adding local observations and a short
forecast to the district panel. The checked feed does not replace a multi-day
district forecast, and the credentials-only PMD Monitor catalogue remains unverified.

| Dataset | What was verified | Early Warning System use |
| --- | --- | --- |
| [City roster](https://ffd.pmd.gov.pk/weather/cities) | JSON with 101 city entries at the time of the check: slug, name, province and coordinates. Documented by the [widget builder](https://ffd.pmd.gov.pk/weather-widget). | Map district IDs to reviewed city/station references; do not assume that every district has a corresponding observing station. |
| [Current city weather](https://ffd.pmd.gov.pk/weather/current?city=islamabad) | JSON with observation time, station, observation source, temperature, humidity, visibility, rainfall fields and other nullable measurements. | Add an **Observed at station** card and retain original timestamps, provenance and trace rainfall flags. Compare with point forecasts only at compatible locations, times and accumulation windows. |
| [12-hour city forecast](https://ffd.pmd.gov.pk/weather/current?city=islamabad) | Same JSON response includes model, run cycle and 12 interpolated hourly entries. Islamabad was labelled NOAA GFS; every `rain_mm` field was null. | Optional short-range temperature/conditions view. Keep missing rainfall unknown and preserve model provenance and initialization; an hourly timestamp is not proof of native hourly output or a fresh run. |
| [Station meteograms](https://ffd.pmd.gov.pk/meteograms) | 10-day chart images with model and run labels. The page lists GFS, IFS and ICON. No supported numeric export found. | Link to the charts; request a documented numeric feed for in-app daily snapshots and longer hourly meteograms. |
| [Flood Watch](https://ffd.pmd.gov.pk/data/flood-watch), [river status](https://ffd.pmd.gov.pk/river-state), [flood limits](https://ffd.pmd.gov.pk/flood-limits) | Public displays for SYNOP, FAWS and WAPDA rainfall, river discharge, water levels and gauge-specific flood thresholds. No supported telemetry API verified. | Add a gauge-first flood evidence view once a supported feed is available. Retain station and measurement type (e.g. inflow versus outflow), time, units and threshold revision. |
| [Flood bulletins](https://ffd.pmd.gov.pk/bulletin/bulletin), [advisories](https://ffd.pmd.gov.pk/bulletin/advisory) | Public official FFD publications. | Link to them or ingest a supported feed as attributed official notices, distinct from model guidance and app-generated alerts. |
| [Radar](https://ffd.pmd.gov.pk/radar), [weather model viewer](https://ffd.pmd.gov.pk/weather-model) | Public visualization products; no supported raw feed verified. | Defer for the district-chart workflow. |

The Islamabad sample had a METAR observation timestamped 8 December at 13:00
PKT, while the GFS forecast cycle was 5 December at 18:00 UTC. Observation and
forecast freshness must be assessed separately. The public page documents JSON
access but did not establish polling limits, redistribution terms or an uptime
guarantee. Confirm those with [FFD](https://ffd.pmd.gov.pk/contact-us) before
production polling.

Start with an Islamabad/Lahore read-only pilot: retain raw replies before
normalizing, display the station and forecast cycle separately, and keep the
existing forecast source for longer lead times. For the private Monitor, obtain
PMD's trusted CA or verified HTTPS hostname and supported read-only feed details,
or ask for a sanitized sample export. The Monitor presented an untrusted
self-signed certificate; no credentials were transmitted.
