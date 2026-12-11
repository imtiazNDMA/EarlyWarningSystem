# Hazard capabilities

Current implementation of the hazards listed in the [architecture brief, §6C](../planning/ARCHITECTURE_BRIEF.md#c-hazard-intelligence-layer). A forecast input, a researched source, or a fixture does not itself establish an alerting capability.

- **Direct forecast variable:** screening compares a provider-supplied forecast field to a threshold.
- **Derived indicator:** screening uses a calculation or proxy for the hazard. It does not establish that the event or its impacts will occur.
- **Susceptibility:** a spatial assessment of where a hazard is more likely given local conditions; it does not predict occurrence or timing. None is implemented.
- **Unsupported:** no operational assessment for this hazard or impact, even if some relevant inputs are available.

## Capability matrix

| Hazard | Current classification | Source or gap |
| --- | --- | --- |
| Extreme rainfall | Direct forecast variable | Open-Meteo Forecast daily `precipitation_sum` (`precipitation_mm`) drives `heavy_rain`. The rule screens a daily precipitation total, not short-duration rainfall intensity, rain-only accumulation, or runoff. |
| Urban flooding potential | Unsupported | Rainfall alone is insufficient. Needs local rainfall intensity, terrain, impervious cover and drainage capacity, plus a validated urban runoff or susceptibility method. |
| Riverine flooding potential | Unsupported | [Open-Meteo Flood/GloFAS](../sources.md) and [PMD Flood Forecasting Division data](../ffd-ingestion-plan.md) have been researched but are not inputs to operational screening. Needs mapped river reaches or gauges, relevant stage/discharge data, and locally validated thresholds or a hydrologic model. Discharge is not inundation. |
| Flash flooding potential | Unsupported | Needs sub-daily catchment-scale rainfall, terrain and drainage, and antecedent wetness or flow, plus validated flash-flood guidance or runoff modelling. The on-demand hourly point forecast is not a catchment assessment. |
| Heatwaves | Derived indicator | The `heatwave` rule screens Open-Meteo Forecast daily `temperature_2m_max` (`temperature_max_c`) against absolute thresholds, with some province overrides. A single hot day can trigger it; there is no independent minimum-duration, climatological anomaly, or heat-stress criterion. |
| Cold waves | Unsupported | Open-Meteo Forecast daily `temperature_2m_min` is available, but no cold-wave rule exists. Needs locally validated thresholds and duration criteria, with climatology if using anomalies. |
| Thunderstorms | Unsupported | Open-Meteo forecast weather codes are available, but no thunderstorm screening or validation is implemented. A dedicated assessment would need validated convective guidance and appropriate observations, such as lightning or radar, for evaluation. |
| Extreme winds | Direct forecast variable | Open-Meteo Forecast daily `wind_gusts_10m_max` (`wind_gusts_max_kmh`) drives `strong_wind`. It is a maximum gust forecast, not a sustained-wind or damage assessment. |
| Snowfall | Direct forecast variable | Open-Meteo Forecast daily `snowfall_sum` (`snowfall_cm`) drives `heavy_snow`. It does not assess snow on the ground or road conditions. |
| Drought | Unsupported | Needs historical precipitation and a climatological baseline, with soil moisture, evapotranspiration or streamflow as appropriate to the drought type, plus a validated index and timescale. The short-range forecast does not provide that assessment. |
| Landslide susceptibility | Unsupported | No susceptibility layer or landslide forecast. Needs terrain and slope, geology/soils, land cover and a landslide inventory for calibration and validation; forecasting would also need validated triggers such as rainfall and antecedent wetness. |
| Agricultural weather risks | Unsupported | Weather inputs exist; crop locations, types, growth stages or calendars, and locally validated crop-specific risk criteria are missing. |
| Flood inundation | Unsupported | Needs a validated hydraulic model or authoritative inundation product, with data such as terrain, river or drainage geometry, and stage or flow. No flood extent or depth is estimated. |
| Population impact | Unsupported | Needs suitable licensed population/exposure layers, a validated hazard footprint and an exposure calculation; impact estimation also needs vulnerability or impact relationships. District boundaries and point forecasts do not provide those inputs. |

The cycle also screens **poor air quality** (outside §6C), a **derived indicator** based on daily mean PM2.5 calculated from hourly Open-Meteo Air Quality forecasts. It is not an observed concentration or a health impact estimate.

## Operational and drafting limits

- The [screening rules](../../backend/src/ews/screening/data/thresholds.yaml) define the five supported hazard keys. Thresholds are provisional, not official warning criteria. Point forecasts representing districts do not establish hazard coverage throughout a district.
- English drafting and Urdu translation are limited to the assessed hazard. The rule-based fallback gives precautions without predicting another hazard. Model wording is checked before review; the verifier catches common unsupported wording in both languages but does not prove that every paraphrased claim is supported.
- Update the matrix and drafting checks when a new assessment is implemented and validated. Source research or the availability of a forecast field alone does not change the classification.
