# Motorway fog, smog and visibility hazard module: assessment and plan

Date: 2026-12-07. Status: **proposal, awaiting approval. Nothing is implemented.**

Evidence labels used below: **[M]** measured or read in this repository or data today; **[W]** checked on the web today; **[K]** background knowledge, not re-checked, confirm before relying on it; **[P]** my proposal.

---

## 1. Executive summary

**Build it, but as a different product from the one the brief implies.** A motorway "hazard intelligence" layer is feasible this season. Reliable metre-level visibility forecasts per road segment are not.

Five findings drive the plan:

1. **Raw model visibility is weak over Pakistan [M].** Against six airports, Dec 2025 to mid-Feb 2026, GFS (as served by Open-Meteo) never forecast visibility below 1,500 m while observed hours below 200 m numbered 826. ECMWF IFS detected 22% of hours below 1,000 m. "Same as this time yesterday" beat both.
2. **Statistical post-processing helps [M].** A logistic regression on model fields plus yesterday's observation had Brier skill of 0.39 to 0.53 over the training base rate (< 1,000 m), in two different train/test splits.
3. **The motorway geometry is good; the reference attributes are missing [M].** The network is routable in both directions. It has no interchange points, no chainage, no motorway codes on 60% of its length.
4. **There is no official closure feed [W].** NHMP publishes a JavaScript travel advisory page with no documented API or terms, and no numeric closure threshold that I could find.
5. **The existing system is daily and district-shaped [M].** Fog needs hourly, road-section-shaped processing. The review, evidence, verification, Urdu, auth and audit parts are reusable. Screening, forecast storage and the alert lifecycle are not, as they stand.

**Recommended MVP:** official-closure register (entered by a person), live airport observations, hourly **probability of low visibility** per interchange-to-interchange section, and reviewed English/Urdu advisories. No new agents, no PostGIS, no GeoServer, no ML closure prediction.

**Act this week, before approval of anything else:** the fog season is running now. Closure announcements not recorded today cannot be recovered. Even a manual spreadsheet starts the dataset that closure modelling needs.

### Assumptions I am challenging

| Assumption in the brief | What the evidence says |
|---|---|
| We can forecast visibility per segment | We can forecast the *likelihood* of low-visibility conditions over roughly 10 km, calibrated at a few airports |
| Smog and fog are parallel visibility hazards | Closure-level visibility (< 200 m) is mainly water droplets. Smog degrades to kilometres and makes fog worse (§7) |
| PostGIS/GeoServer are part of the platform | Compose runs plain `postgres:16`. A stray `early-warnings-postgis` container exists with empty tables and is not in `docker-compose.yml` [M]. Neither is needed for the MVP |
| A multi-agent design | ADR 0002 already rejects agent sprawl. Nothing here needs a new reasoning agent |
| Closure risk can be predicted | No labelled closure history exists. Not feasible yet |
| Open-Meteo free tier is enough | Its free terms are non-commercial and do not address government operational use [W]; see §22 |

---

## 2. Existing system assessment [M]

| Area | Today | Reuse for motorways |
|---|---|---|
| Backend | FastAPI modular monolith, SQLAlchemy, Alembic (ADR 0001) | New `ews.motorways` module, same deployable |
| Database | PostgreSQL 16, no PostGIS | As is |
| GIS | Packaged district GeoJSON built by `ews.districts.build`; MapLibre with OpenFreeMap base map | Same build-script pattern for the road network |
| Weather | `sources/open_meteo.py`: daily (and on-demand hourly) at one point per district; no visibility, humidity or dew point | New hourly request; reuse `transport.send`, `ApiRequestLog`, `SourceError` |
| Air quality | Daily mean PM2.5 only | Add hourly PM2.5, PM10, AOD |
| ECMWF IFS/AIFS | Research and blueprint documents only (`docs/ecmwf-*.md`), untracked; not integrated | Not a dependency of this module |
| Screening | Daily thresholds in `thresholds.yaml` | Pattern reusable; code is typed to daily records |
| Cycle | LangGraph, every 180 min, one run at a time (partial unique index on `runs`) | **Too slow and would block.** Needs its own hourly job |
| Alerts | `district_id` required, `onset`/`expires` are dates, lifecycle compares dates | **Does not fit road sections or hourly windows** |
| Agent | Analyst with tools; drafter; Urdu writer; deterministic verifier | Drafter, Urdu writer, verifier reusable with new vocabulary |
| Review/auth | Roles, sessions, append-only reviews and audit | Reuse directly |
| Monitoring | `run_events`, `api_requests`, monitoring page; ADR 0005 for Prometheus/Grafana | Reuse |

### Integration points that need care

- `source_snapshots.district_id` is a required foreign key. Grid-cell and station payloads need a nullable district plus a location key, or their own table.
- `runs` allows one running row in total. Add a `kind` column and make the index per kind; then filter `list_runs` and `latest_successful_run` by kind.
- `drafting/glossary.py` maps سموگ to `poor_air_quality`, and the verifier rejects any other hazard's words. A low-visibility advisory that mentions smog as a cause would be held. The vocabulary needs a `low_visibility` hazard with an allowed "cause".
- ADR 0003 requires human approval. Fog forms at night, so either someone reviews at night or advisories arrive late (§18).
- `data/` (a 2.4 GB `.dbf` among other files) is untracked and **not** git-ignored. Ignore it before any `git add -A`.

---

## 3. Motorway dataset assessment [M]

### Inventory

| Dataset | Content | Verdict |
|---|---|---|
| `data/motorways.geojson` | 4,028 ways, CRS84/WGS 84. Identical IDs and lengths to every `motorway` and `motorway_link` in the OSM dump | **Use** |
| `data/hotosm_pak_roads_osm_shp/` | 1.28 M OSM road lines, snapshot 2026-12-02, ODbL | Source of truth for rebuilds |
| `data/PAK_rds/` | 2,512 lines, only Primary/Secondary/Unknown classes, no motorway class, no names | Discard |

Provenance: OpenStreetMap through the HOT export (`oex` 0.4.36). Licence ODbL: attribution required, and a publicly used derived database carries share-alike. The `.qmd` metadata is empty. Positional accuracy is **not measured**.

### Attributes and quality

| Check | Result |
|---|---|
| Geometry | 4,028 MultiLineString, each single-part. 0 invalid, 0 empty, 0 self-intersecting |
| Duplicates | 0 duplicate IDs, 0 identical geometries. Partial overlaps not checked |
| Length | 4,624 km mainline carriageway + 699 km ramps (both directions counted) |
| Fragmentation | Median way 330 m; 497 under 50 m; longest 48 km |
| Names | 1,407 ways unnamed; about 3,180 km carry no M-code. Variants such as "M-2", "M2 Motorway", "M2 Moterway To Lahore", "Toll Plaza M-2" |
| `lanes` / `surface` missing | 979 / 1,533 ways |
| Direction | `oneway=yes` on 5,323 of 5,328 km |
| Admin | Province, district, tehsil on every way: Punjab, KP, Sindh; 40 districts |
| Absent | `ref` tag, interchange/junction nodes, toll plaza points, chainage, operator |

### Coverage by name (carriageway km, includes ramps)

| OSM name group | km | Likely code [K] |
|---|---|---|
| Multan–Sukkur | 787 | M-5 |
| M2 | 781 | M-2 |
| M4 | 596 | M-4 |
| Hakla–D.I. Khan | 585 | M-14 |
| M3 | 464 | M-3 |
| M1 | 303 | M-1 |
| Karachi–Hyderabad | 272 | M-9 |
| Hazara | 194 | M-15 |
| Lahore–Sialkot | 180 | M-11 |
| Swat | 161 | M-16 |
| Ring roads, bypasses, expressways | about 440 | not national motorways |
| Unnamed (mostly ramps) | 567 | to be assigned |

Not in the extract: Ratodero–Gwadar (M-8) is tagged `trunk` (250 km), as are 66 km of Hazara. Sambrial–Kharian is under construction. I found no M-10 by name.

**Sufficient for operations?** As geometry, yes after curation. As a reference for naming closures, no: it lacks every interchange.

---

## 4. Network and topology analysis [M]

- Joining ways only at their endpoints gives 1,049 pieces. This is an artefact: 1,279 endpoints meet another way mid-line.
- Joining at shared vertices gives **4 connected components**: north–central (4,843 km), Karachi–Hyderabad (454 km, correctly separate since M-6 is not built) and two of 15 km.
- Directed routing succeeded both ways for Peshawar–Islamabad (126 km), Islamabad–Lahore (309), Lahore–Abdul Hakeem (214), Lahore–Multan (286), Multan–Sukkur (378), Lahore–Sialkot (76), Karachi–Hyderabad (114). Distances are between 12 km city circles, not official lengths.
- Of 42 mainline starts/ends, 10 have no ramp attached. Their positions look like real termini; confirm visually.

| Capability | Status |
|---|---|
| Route reconstruction, connectivity, direction | Ready |
| Interchange segmentation | Needs an interchange gazetteer |
| Linear referencing and chainage | Derivable along the line; official kilometre posts need NHA |
| Closure extent | Ready once interchanges exist |
| Alternative routes | **Not feasible** from this extract (no connecting roads). The full OSM dump could support it later, with unverified road condition |

---

## 5. Segmentation

| Approach | Meteorological fit | Operational fit | Cost | Verdict |
|---|---|---|---|---|
| A. Fixed distance (0.5–10 km) | False precision below about 10 km (9,248 pieces at 500 m, 276 forecast cells) | Poor: nobody closes "km 134.5–135" | High | No |
| B. Interchange to interchange | Sections vary from a few to tens of km | **Matches how NHMP announces closures** | Low | Yes, as the unit |
| C. Weather grid | Honest | Boundaries mean nothing on the road | Low | As the sampling layer |
| D. Dynamic hazard zones | Good for display | Unstable identity, hard to verify or supersede | Medium | Display only, by merging adjacent sections |
| E. Hybrid | Best | Best | Medium | **Recommended** |

**Recommendation [P]:** the stored unit is the **directional interchange section** (estimated 250–350 records). Weather stays on **forecast cells** (276 at 0.1°, 108 at 0.25°, 66 at 0.4°). A static table holds the length of each section inside each cell. Hazard per section is computed from its cells. Chainage along each route locates things; it is not a unit of hazard values. Advisories merge adjacent sections of equal level into one "from X to Y".

---

## 6–7. Scientific assessment

### Fog

| Type | Mechanism | Relevance to the corridors [K] |
|---|---|---|
| Radiation | Night cooling under clear sky, light wind, moist surface, inversion | **Dominant** on the Punjab and upper Sindh plains, Dec–Jan |
| Advection-radiation | Moisture brought in after a western disturbance, then cooled | Important; gives multi-day episodes |
| Frontal | Rain moistening cool air | Occasional |
| Valley | Cold-air pooling | Potohar, Hazara and Swat sections |
| Evaporation | Cold air over warm water or irrigated fields | Local: river crossings, canals |

Controls: saturation (T minus dew point near 0), weak wind (a little mixing helps, strong wind lifts fog to low stratus), clear sky above, soil moisture, inversion depth. Dissipation follows solar heating, usually late morning, or a wind or cloud change. Local patches of a few hundred metres, the most dangerous for drivers, are below any available model's resolution.

Measured at airports, Nov–Feb, three winters [M] (days with at least one report below 200 m): Sialkot 134, Faisalabad 81, Multan 77, Lahore 72, Islamabad 26, Peshawar 18. Report completeness differs between stations, so compare roughly. PMD research also names Sialkot, Lahore, Bahawalnagar and Faisalabad as frequent dense-fog sites [W].

### Smog and aerosol

PM2.5 dominates light extinction; PM10 (dust) matters less per unit mass; NO2 absorbs slightly; SO2 and NH3 matter by forming particles; CO and O3 do not reduce visibility meaningfully. AOD is a column total: it cannot say how much is at road level. Stagnation, shallow boundary layer, crop-residue burning, brick kilns, traffic and transboundary transport accumulate aerosol. Hygroscopic particles swell with humidity, and they act as condensation nuclei, giving more numerous, smaller droplets and lower visibility for the same water content.

### Horizontal visibility

- Meteorological Optical Range: `MOR = -ln(0.05)/σ ≈ 3.0/σ` (σ = extinction, km⁻¹). Koschmieder (2% contrast): `V = 3.912/σ`.
- Fog droplets: Kunkel (1984), `σ = 144.7·LWC^0.88`; Gultepe et al. (2006), `Vis(km) = 1.002/(LWC·Nd)^0.6473`.
- Aerosol: `σ ≈ Σ αᵢ·fᵢ(RH)·Mᵢ + σ_Rayleigh` (IMPROVE, Pitchford et al. 2007).
- Extinctions add; visibilities do not. Average σ, never metres.

Order of magnitude: PM2.5 of 150 µg/m³ at about 4 m²/g gives σ ≈ 0.6 km⁻¹, MOR ≈ 5 km. Tripling for humid growth gives about 1.7 km. **PM2.5 alone does not explain a 50 m closure**; condensed water does.

| Condition | Discriminator |
|---|---|
| Fog (FG) | MOR < 1 km, near saturation |
| Mist (BR) | 1–5 km, humid |
| Haze/smoke (HZ, FU) | Reduced visibility, RH well below saturation, high PM |
| Precipitation | Reported rain/dust weather codes |
| Mixed | Saturated and high PM: report as "fog with smog", do not apportion |

References [K]: WMO-No. 8 (CIMO Guide); Gultepe et al. (2007), *Pure Appl. Geophys.* 164, fog review; Kunkel (1984), *J. Climate Appl. Meteor.* 23; Gultepe et al. (2006), *J. Appl. Meteor. Climatol.* 45; Pitchford et al. (2007), *J. Air Waste Manag. Assoc.* 57. Regional: [WiFEX](https://impacts.ucar.edu/en/publications/wifex-walk-into-the-warm-fog-over-indo-gangetic-plain-region/) and [Parde et al. 2022](https://doaj.org/article/767ab88d32f94081875aabfd3741860f) (4 km WRF ensemble over Delhi: hit rate 0.95, false alarm 0.43, CSI 0.55 [W]) show what a dedicated high-resolution system can do; [aerosols and Pakistan fog (PMD)](https://www.pmd.gov.pk/rnd/rnd_files/vol8_Issue16/3_Impact%20of%20Aerosols%20on%20Winter%20Fog%20of%20Pakistan.pdf); [Lahore aerosol study](https://doi.org/10.3390/atmos7050067).

---

## 8. Data availability matrix

| Source | Variables | Space / time | Horizon, update | History | Licence / limits | Integration | Use |
|---|---|---|---|---|---|---|---|
| ECMWF IFS via Open-Meteo | Visibility, T, Td, RH, wind, low cloud, BLH, radiation | ~9 km, hourly | ~10+ days, 4/day [K] | Visibility archive effectively from 2025; only 9–16 Jan 2025 returned for winter 2024–25 [M] | CC BY 4.0; free tier non-commercial, 10k/day [W] | Low | **Primary predictors** |
| UKMO via Open-Meteo | Visibility | ~10 km [K] | days | Winter 2025–26 present [M] | as above | Low | Second opinion (similar skill) |
| GFS via Open-Meteo | Visibility and surface set | 13–25 km | 16 days | yes | as above | Low | **Not for fog visibility** |
| ICON via Open-Meteo | No visibility in archive [M] | | | | | | Predictors only |
| IFS/AIFS open data | Surface and pressure levels; visibility **unverified**, assume none from AIFS | 0.25°/0.1° | see feasibility doc | short rolling | CC BY 4.0 | High (GRIB) | Later |
| CAMS global (direct or via Open-Meteo) | PM2.5, PM10, AOD, gases | 0.4° (~40 km), hourly/3-hourly | 5 days, 00/12 UTC [W] | yes | Copernicus licence | Low | Smog level, forecast only |
| Airport METAR (aviationweather.gov) | Visibility, weather code, T, Td, wind | points; 30 min | observations | recent days | public; polite rate limit | Low | **Live truth** |
| IEM ASOS archive | same | points | n/a | multi-year; 208k rows for six airports Oct 2023–Mar 2026 [M] | free academic service; check reuse terms | Low | **Training and verification** |
| PMD observations / SYNOP | Visibility at more sites | points, 3-hourly | | request | institutional | Medium | Request |
| EPA Punjab/Pakistan, OpenAQ | PM | points | observations | patchy | varies | Medium | Unverified coverage |
| Meteosat-9 IODC (45.5°E) | Night/day fog-low-cloud imagery | ~3–5 km, 15 min | observations | long | EUMETSAT terms unverified; service listed to 2027 [W] | High | Phase G |
| MODIS / VIIRS / Sentinel-5P | AOD, NO2, fires (FIRMS) | 375 m–7 km, 1–2/day | observations | long | open | Medium | Context only |
| Copernicus DEM GLO-30, ESA WorldCover, OSM water | Terrain, land cover, water | 10–30 m | static | | open | Low | Susceptibility |
| NHMP advisory page, social media, helpline 130 | Closures, fog status | road section | irregular | none published | no API or terms found [W] | Manual | **Official status** |
| Roadside visibility sensors | | | | | | | None known. Institutional question |

Satellites detect fog or low cloud *from above*; they cannot measure visibility at road level, and night detection cannot see under higher cloud.

**Airports as proxies:** useful for the synoptic episode, not for a road patch. On the night to 6 December, Multan reported 300 m and Faisalabad 400 m while news reports had M-3/M-4 closures between them, but Lahore reported 1,500 m [M/W]. Treat an airport as evidence for sections within about 25–30 km [P], and say so.

---

## 9. Weather-to-motorway attribution

**Method [P]:** densify each section every 1 km, assign the native forecast cell (nearest, no interpolation), and keep length per cell.

Per section and valid hour: `P_low = max over cells P(vis < threshold)`; `fraction_affected = Σ length where P ≥ cut / section length`; also minimum raw model visibility, PM2.5 range, cells missing.

| Option | Decision |
|---|---|
| Nearest cell, multi-point along line, length weighting | Use |
| Bilinear interpolation | No: visibility is strongly non-linear and it invents gradients |
| Centroid only, buffers | No |
| Kriging station observations | No: six to eight stations cannot support it |
| Terrain downscaling | Only after verification shows value |

Rules: all times stored in UTC, shown in PKT; every value carries model, fetch time and lead time (Open-Meteo states no run time, as the `Alert` model already notes); missing is "no data", never "clear"; older than the freshness limit is shown as stale; model disagreement lowers confidence and is displayed.

---

## 9b. Susceptibility mapping

Static, seasonal, and clearly separate from forecasts. Version 1: rule-based score from airport fog frequency, elevation and depressions, distance to rivers and canals, irrigated land, urban/industrial proximity. Label it "expert-weighted, unvalidated". Version 2: satellite fog-frequency climatology (several winters of Meteosat), which is the only way to observe the whole network. Version 3: statistical model, only with closure or sensor labels. No ML now.

---

## 10. Visibility forecasting strategy

| Approach | Validity here | Data needed | Complexity | Verdict |
|---|---|---|---|---|
| A. Raw model visibility | Poor [M] | none | Low | Show as a diagnostic only |
| B. Physics (LWC + aerosol extinction) | Sound, but model LWC at the surface is the weak part and is not in these APIs | native fields | High | Research |
| C. Rules (RH ≥ 97%, wind ≤ 7 km/h) | Modest: CSI 0.26 at < 1,000 m, 0.33 at < 200 m [M] | basic | Low | **Fallback** |
| D. Calibrated statistics (logistic regression) | Best tested | observations + forecasts | Low | **Baseline** |
| E. Ensembles / multi-model | Promising | ensemble fields | Medium | Phase G |

### Measured results [M]

Six airports (OPLA, OPFA, OPMT, OPST, OPIS, OPPS), 1 Dec 2025 – 15 Feb 2026, 11,072 station-hours. POD = events caught, FAR = share of warnings that were wrong, CSI = combined (1 is perfect).

| Forecast, visibility < 1,000 m | POD | FAR | CSI |
|---|---|---|---|
| GFS | 0.00 | n/a | 0.00 |
| ECMWF IFS | 0.22 | 0.19 | 0.21 |
| UKMO | 0.16 | 0.07 | 0.16 |
| UKMO, one day ahead | 0.10 | 0.12 | 0.10 |
| Persistence (24 h earlier) | 0.71 | 0.29 | 0.55 |
| RH and wind rule | 0.27 | 0.19 | 0.26 |

| Held-out test (train 1 Dec–7 Jan, test 9 Jan–15 Feb) | < 1,000 m CSI / Brier skill | < 200 m CSI / Brier skill |
|---|---|---|
| Persistence | 0.54 / – | 0.46 / – |
| Hour-and-station climatology | 0.27 / 0.09 | 0.16 / 0.07 |
| Logistic regression, observation only | 0.52 / 0.52 | 0.44 / 0.41 |
| Logistic regression, model only | 0.38 / 0.28 | 0.35 / 0.32 |
| Logistic regression, both | 0.47 / 0.53 | 0.47 / 0.47 |

A second split, trained on the only week available from January 2025 and tested on all of 2025–26, gave 0.39 Brier skill (< 1,000 m) and 0.24 (< 200 m) for the combined model.

**Limits of this test:** one winter; the archive stitches short-lead forecasts, which flatters model skill beyond a few hours; airports, not roads; stations are inside the model (no leave-station-out, so skill away from airports is **unknown**). The value of the result is the ranking, not the exact numbers.

**Strategy [P]:**
1. **0–6 h nowcast:** latest observation + model trend.
2. **6–48 h:** calibrated probability of < 1,000 m and < 200 m from model fields and the latest observation.
3. **48–72 h:** "conditions favourable / not favourable" only.
4. Present probability bands, never a forecast number of metres.
5. Fit coefficients offline, commit them as a small YAML file beside the thresholds; inference is a few lines of arithmetic. No ML runtime in the app.

---

## Hazard and risk classification

Provisional [P]; not official. Bounds follow common fog intensity bands [K]; NHMP thresholds are unknown.

| Level | Visibility | Maps to existing severity | Colour |
|---|---|---|---|
| Normal | ≥ 1,000 m | none | neutral |
| Reduced | 500–1,000 m | advisory, not an alert | muted |
| Moderate hazard | 200–500 m | moderate | yellow |
| Severe | 50–200 m | severe | orange |
| Critical | < 50 m | extreme | red |

Forecasts can support "< 1,000 m" and "< 200 m" today. The 500 m and 50 m boundaries apply to **observations only** until there is skill to show for them.

| Per-section output | Feasible |
|---|---|
| Current visibility | Only near airports; elsewhere "not observed" |
| Forecast minimum visibility | Band with probability |
| Fog probability, hazard level, onset, duration, clearing | Yes, with hour-level uncertainty of about ±2–3 h [K] |
| Smog severity | PM2.5 band from CAMS, forecast only |
| Confidence | From lead time, model agreement, distance to observation, data age |
| Affected length | Yes, at section resolution |
| Traffic exposure, vulnerability, accidents | No data. **Call the output a hazard assessment, not risk** |

---

## 11. Official closure intelligence

**Status values:** `closed`, `restricted` (e.g. heavy vehicles), `reopened`, `open` (only when explicitly stated), `unknown`. "Forecast elevated likelihood" is **not** a status; it lives in the hazard data.

**Capture, in order [P]:**
1. **Now:** a signed-in person enters motorway, from interchange, to interchange, direction, status, reason, announced and effective times, source link, and pastes the original text. Picking from a list removes geocoding and extraction errors.
2. **Later:** paste text, deterministic parser pre-fills the form, person confirms.
3. **Only with NHMP's written agreement:** automatic collection. An LLM may propose fields, validated against the gazetteer, still confirmed by a person.

Rules: append-only events; a closure not re-confirmed within a set window becomes `unknown`, never `open`; no announcement means `unknown`; duplicates are matched on section, direction, status and time window; a name matching no interchange is stored unmapped and flagged. NHMP's page keeps resolved notices about 2 hours [W], so any later collector must poll often.

**Gazetteer:** each interchange with canonical name, Urdu name, aliases, motorway and position on the line. NHMP-style names seen this week: Swabi, Faizpur, Rajana, Darkhana, Samundri, Pindi Bhattian, Kot Momin, Shamkot, Shorkot, Khanewal, Sher Shah, Zahir Pir, Sambrial. Seed from OSM `motorway_junction` points (needs a points extract) and ramp joins, then check by hand. NHA confirmation is the quality bar.

---

## 12. Closure prediction and reopening windows

**Closure probability: not feasible now.** There is no closure history, and closure is a police decision depending on more than weather.

Minimum before trying: two full winters of section-level start and end times, with complete recording (so "no record" really means open), roughly 200+ closure episodes across corridors [P], and the weather at each.

Meanwhile: "low-visibility likelihood" and "typical clearing window" (first hour the calibrated probability stays below the cut for 2 hours), worded **"conditions expected to improve"**, never "road will reopen". Later: logistic or gradient-boosted classifier for onset; survival analysis for duration.

---

## 13–14. Architecture and data flow

```mermaid
flowchart LR
  subgraph Offline
    OSM[OSM extract] --> B[ews.motorways.build]
    G[Interchange gazetteer] --> B
    B --> R[(Section and cell registry files)]
  end
  subgraph Hourly job in existing worker
    M[METAR] --> I[Ingest and snapshot]
    F[Open-Meteo IFS] --> I
    A[CAMS PM] --> I
    I --> H[Deterministic probability and section roll-up]
    R --> H
    H --> L[Advisory lifecycle with hysteresis]
    L --> D[Drafter, verifier, Urdu]
  end
  U[Person records closure] --> S[(Road status events)]
  D --> Q[Review queue]
  Q --> API[FastAPI]
  H --> API
  S --> API
  API --> UI[Motorways page, MapLibre]
```

```mermaid
sequenceDiagram
  participant W as Worker
  participant P as Sources
  participant DB as PostgreSQL
  participant R as Reviewer
  participant UI as Dashboard
  W->>P: fetch observations (30 min), forecasts (3 h)
  W->>DB: raw snapshots
  W->>DB: section assessments
  W->>DB: draft advisory when level changes and persists
  R->>DB: approve or reject
  UI->>DB: assessments, approved advisories, official status
```

---

## 15. Conceptual data model

```mermaid
erDiagram
  MOTORWAY ||--o{ INTERCHANGE : has
  MOTORWAY ||--o{ SECTION : has
  SECTION }o--o{ FORECAST_CELL : "length in cell"
  FORECAST_CELL ||--o{ SNAPSHOT : receives
  STATION ||--o{ SNAPSHOT : reports
  MOTORWAY_RUN ||--o{ SECTION_ASSESSMENT : produces
  SECTION ||--o{ SECTION_ASSESSMENT : has
  SECTION ||--o{ ROAD_STATUS_EVENT : "covered by"
  ADVISORY }o--o{ SECTION : covers
  ADVISORY ||--o{ ADVISORY_REVIEW : receives
  SECTION_ASSESSMENT }o--o{ ADVISORY : "evidence for"
```

- **Static, in committed files:** motorways, interchanges, sections, geometry, section-to-cell lengths, susceptibility. Versioned with a `network_version` stored on every dynamic row, so history survives a rebuild.
- **Dynamic, in PostgreSQL:** snapshots; one assessment row per section per run holding the hourly series as JSONB (about 300 × 24 = 7,200 rows a day); status events and reviews append-only.
- **Verification:** observed against forecast per station and lead time, computed from snapshots.
- No partitioning, TimescaleDB, raster storage or PostGIS at this volume. B-tree on (section, issued_at). Retention [P]: assessments one season online; keep anything cited by an advisory or used for training.
- **Add PostGIS when** arbitrary spatial queries or satellite polygons arrive; **add GeoServer when** outside GIS clients need OGC services. Neither is a current need.

---

## 16. Agentic AI assessment

| Proposed agent | Needed? | Instead |
|---|---|---|
| Meteorological | No | Calibrated deterministic model |
| Air quality | No | Thresholds |
| Geospatial | No | Build script and lookups |
| Motorway status | No (later: extraction helper) | Form, then parser |
| Forecast assessment | No | Arithmetic: agreement, onset, clearing |
| Alert generation | **Exists** | Drafter + Urdu writer, templates as fallback |
| Quality assurance | **Exists** | Deterministic verifier, extended |

No new model role, so no new ADR under ADR 0002 until extraction is added. LM Studio (with the existing Groq fallback) only words approved facts. The existing analyst is not used for sections: hundreds of sections per run would exhaust its time budget and it has nothing to add to a probability.

---

## 17. Dashboard specification

```
┌ Motorways ─ data as of 05:30 PKT ─ [METAR ok] [Forecast ok] [Closures: last entry 04:55] ┐
│ Monitored 2,300 km │ Low-vis likely 640 km │ Officially closed 310 km │ No data 40 km    │
├───────────────┬──────────────────────────────────────────┬──────────────────────────────┤
│ Motorway list │  MAP: sections coloured by hazard level  │ Section: M-4 Shorkot→Khanewal│
│ M-1 M-2 M-3 … │  closure = black dashed casing + icon    │ OFFICIAL: Closed (source,    │
│ Layers        │  unknown/no data = grey dotted           │ verified 04:55)              │
│  hazard       │  airports = points with latest vis       │ FORECAST: severe likely      │
│  PM2.5        │                                          │ 05:00–09:00, confidence low  │
│  susceptible  │  ◄ now ───●──────────── +48 h ► ▶        │ hourly chart + table         │
├───────────────┴──────────────────────────────────────────┤ evidence and sources         │
│ Route profile: distance × time grid, interchange labels  │ closure history              │
└───────────────────────────────────────────────────────────┴──────────────────────────────┘
```
(Figures are placeholders.)

- Observed, forecast and official are three visibly different encodings, each with its time. Yellow/orange/red stay reserved for severity; closure never uses them.
- Both directions drawn offset at high zoom, merged to worst-case at low zoom.
- Feature state keyed by section ID, as districts are today. Charts are hand-written SVG with a table.
- MVP layers: network, hazard level, official status, airport observations. Next: probability, PM2.5, susceptibility. Later: satellite fog, uncertainty.
- Summary cards: monitored, likely affected, officially closed, deteriorating (probability rising), upcoming window, no data or stale.

---

## 18. Early warning framework

| Type | Trigger | Review |
|---|---|---|
| Observed low visibility | Airport report < 500 m, nearby sections | Yes |
| Forecast fog / smog-with-fog | Probability above calibrated cut for ≥ 2 consecutive hours | Yes |
| Severe visibility | < 200 m probability above its cut | Yes |
| Conditions improving | Probability below a lower cut for ≥ 2 h | Yes |
| Official closure / reopening | Recorded status event | Shown immediately as the recorded fact, with source; not an AI alert |
| Potential closure advisory | **Not in MVP** | |

Fields: ID, hazard, motorway, from/to, direction, geometry reference, issued, onset, expires, duration, severity, urgency, certainty, probability band, evidence, sources, actions, official status with verification time. These map to CAP 1.2 (`event`, `severity`, `urgency`, `certainty`, `onset`, `expires`, `area/areaDesc`, `parameter`); CAP export is already tracked (#42). No dissemination (ADR 0004).

**Lifecycle:** reuse the issue / keep / supersede / cancel / expire rules with datetimes, adding hysteresis (raise after 2 hours, lower after 2 quiet hours, ignore window shifts under 2 hours) to stop hourly churn. One live advisory per motorway, direction and contiguous stretch.

**Night review (needs your decision):** either (a) a night rota, (b) one evening approval of the night's forecast advisory per corridor, or (c) unreviewed "automated conditions" shown separately from alerts. I recommend (b) plus (c) clearly labelled as automated; (c) needs an ADR because it bends ADR 0003.

---

## 19. Validation

| Area | Measures |
|---|---|
| Visibility category | POD, FAR, CSI, frequency bias, per threshold, station, lead |
| Probability | Brier score and skill against persistence **and** climatology, reliability diagrams, precision-recall |
| Continuous | MAE/RMSE/bias on extinction or log visibility, not raw metres |
| Timing | Onset and clearing error in hours |
| Closure (later) | Detected, false, missed, onset error, section accuracy |
| Geospatial | Interchange position check, section continuity, gazetteer match rate, closure-extent review |

Split by time, hold out whole winters when available and leave one station out. Report rare-event counts with every score. Every release must beat persistence on Brier skill, or ship persistence. Closure records are a weak second truth for road conditions.

---

## 20. Monitoring and degraded operation

Reuse `api_requests` and `run_events`: calls, latency, failures, snapshot age, missing variables, cells without data, sections assessed, job duration, model disagreement, draft-to-approval time, LLM tokens and latency, verifier holds, hours since last closure entry.

| Failure | Behaviour, always stated on screen |
|---|---|
| Forecast source down | Keep last result with age; after the limit, "unavailable" |
| Delayed run | Show age |
| Visibility variable missing | Rule baseline from RH and wind, labelled |
| METAR missing | Model-only calibration, lower confidence |
| Satellite missing | Layer off with notice |
| Closure source silent | Statuses decay to `unknown` |
| Database down | Existing health check; no cached status shown as current |
| LLM down | Existing rule wording, English only if Urdu unavailable |

---

## 21. Roadmap

Effort is a rough single-developer estimate. **Critical path: 0 → A → B → C → E-lite → F.** D runs in parallel after A. G and H depend on a season of data.

### Phase 0: start collecting (now, 1–3 days). Mandatory
- **Objective:** lose no more of this season. **Tasks:** git-ignore `data/`; a manual closure log with fixed columns; archive METARs; request data from NHMP, NHA, PMD; clarify Open-Meteo terms; find what else uses this IP's quota.
- **Acceptance / done:** a dated closure log exists and is filled daily; letters sent. **Risk:** nobody owns the log.

### Phase A: GIS foundation (1.5–2.5 weeks). Mandatory
- **Objective and scope:** curated, directional, sectioned network for the chosen motorways.
- **Data:** `motorways.geojson`, OSM points, gazetteer. **Files:** new `ews/motorways/build.py` modelled on `districts/build.py`; `backend/data/source/`.
- **Changes:** committed registry files and a mismatch report; no database.
- **Tasks:** motorway code mapping, exclude urban roads, node and split at interchanges, direction labels, chainage, section-cell lengths.
- **Dependencies:** your corridor list. **Science:** none. **Risks:** interchange naming; ODbL obligations.
- **Complexity:** medium (hand curation dominates). **Tests:** connectivity, no gaps per route and direction, lengths within 3% of official, every NHMP name resolves.
- **Done:** build reproduces byte-identical files; map checked in a browser.

### Phase B: data integration (1.5–2 weeks). Mandatory
- **Objective:** hourly forecasts per cell, METARs, PM, stored as evidence.
- **Files:** `sources/` (new clients), `sources/models.py`, `cycles/worker.py`, `runs.kind` migration.
- **Dependencies:** A; licence answer. **Science:** UTC alignment, lead time. **Risks:** quota. 276 cells at 4 fetches a day is about 1,100 weighted calls, on top of the district load.
- **Complexity:** medium. **Tests:** `httpx.MockTransport` fixtures, partial and failed fetches, district cycle unaffected.
- **Done:** a week unattended with every gap visible.

### Phase C: baseline hazard (2 weeks). Mandatory
- **Objective:** calibrated probabilities and section levels. **Data:** IEM history + archived forecasts.
- **Tasks:** offline fit script and report; coefficients file; pure scoring and roll-up; confidence; rule fallback.
- **Science:** held-out evaluation as §19; refit as the archive grows. **Risks:** little history; airport bias; skill on rural motorway unknown.
- **Complexity:** medium. **Tests:** pure-function tests; stale and missing inputs.
- **Acceptance:** published verification table beating persistence and climatology on Brier skill. **Done:** reviewed by a PMD or in-house meteorologist.

### Phase D: closure register (1–1.5 weeks). Mandatory
- **Scope:** manual entry, append-only events, expiry to `unknown`, history.
- **Files:** model, migration, router with `require_role`, entry in `REQUIRED_ROLE`, form.
- **Dependencies:** A. **Science:** none; no inference of status. **Risks:** entry lag, operator workload.
- **Complexity:** low–medium. **Tests:** status transitions, decay, unknown names, roles.
- **Acceptance:** an announcement is recorded in under a minute and drawn on the right stretch.

### Phase E: dashboard (2–3 weeks). Mandatory subset first
- **Scope:** map, summary, section panel, time slider, freshness. Later: route profile grid, animation, extra layers.
- **Files:** `frontend/src/features/motorways/`, generated API types. **Dependencies:** C, D.
- **Risks:** observed/forecast/official confusion. **Complexity:** medium.
- **Tests:** component and helper tests, browser smoke test, keyboard and table alternative.
- **Acceptance:** an operator answers the nine questions in the brief, or sees "unknown", without explanation.

### Phase F: advisories (1.5–2.5 weeks). Mandatory
- **Scope:** lifecycle with hysteresis, bilingual drafting, review.
- **Files:** patterns from `alerts/`, `drafting/`, `glossary.py`, `review.py`. **[P]** separate `road_advisories` tables rather than overloading district alerts, sharing review and wording code.
- **Dependencies:** C, night-review decision. **Science:** wording of probability in Urdu needs a human check.
- **Risks:** alert fatigue. **Complexity:** medium. **Tests:** churn scenarios, verifier rejects unsupported figures and any "will close/reopen" claim.
- **Done:** a replayed fog week produces a sensible, small queue.

### Phase G: advanced forecasting (research, after one or more seasons). Optional
- Satellite fog detection and climatology; susceptibility v2; ensembles; gradient boosting; closure and duration models if §12 minimums are met.
- **Data:** Meteosat, several winters, closure log, ideally road sensors. **Risks:** IODC service end; sparse truth. **Complexity:** high.
- **Acceptance:** each addition beats the Phase C baseline on held-out data, or is not shipped.

### Phase H: production readiness (2–3 weeks, plus one season shadow). Mandatory before operational reliance
- Verification dashboard, Prometheus metrics (ADR 0005), recovery drills, runbook, licence sign-off, operator training.
- **Acceptance:** one season in shadow mode with scores and failure log reviewed by operators; ownership and on-call named.

---

## 22. Risk register

| Risk | Likelihood / impact | Mitigation |
|---|---|---|
| Users read forecast as official closure | Medium / severe | Separate encodings, wording rules in verifier |
| Missed dense fog taken as "safe" | High / severe | Never show "safe"; "no signal" plus observation age |
| Local fog patches invisible to all inputs | High / severe | State it; push for road sensors |
| Open-Meteo terms or quota | High / high | On 2026-12-07 this machine's address got "Daily API request limit exceeded" from the forecast endpoint [M]; the app logged only a few hundred weighted calls that day, so something else probably shares the address. This threatens the **current** district system too. Buy a plan or self-host; confirm terms |
| No closure feed | Certain / high | Manual register; MoU |
| Closure entry stops | Medium / high | Decay to `unknown`, visible last-entry age |
| Night review gap | High / high | §18 decision |
| Skill poor away from airports | Unknown / high | Shadow season; compare with closure log |
| Alert fatigue | Medium / medium | Hysteresis, corridor-level merging |
| Meteosat IODC ends | Medium / medium | Not on critical path |
| ODbL share-alike | Low / medium | Legal check; keep attribution |
| LLM wording errors | Low / high | Existing verifier and review |

---

## 23. Data gaps and questions

**Feasibility sorting**

| Class | Items |
|---|---|
| Available now | Network geometry, model fields, CAMS PM, airport observations and history, review/Urdu/audit machinery |
| Implementable now | Sections (with hand gazetteer), closure register, calibrated airport-based probability, map, advisories |
| Needs data | Interchange reference, chainage, closure history, traffic, accidents |
| Needs research | Satellite fog, surface LWC physics, skill between airports |
| Needs historical calibration | Section susceptibility, closure and duration models, thresholds |
| Needs institutions | NHMP feed and closure criteria, NHA reference data, PMD observations, road sensors |
| Not feasible now | Sub-kilometre visibility forecasts, predicted reopening decisions, quantified risk, reliable alternative routing |

**Questions for you**
1. Who is the user at 03:00, and who approves advisories then? (§18)
2. Can NDMA approach NHMP for a data feed and closure criteria, and PMD for observations?
3. Which roads are in scope? My default: M-1, M-2, M-3, M-4, M-5, M-11 first (fog plain), then M-9, M-14, M-15, M-16. Exclude ring roads and urban expressways.
4. May the product show unreviewed automated conditions, labelled as such?
5. Is a paid weather plan or self-hosting acceptable?
6. Separate advisory tables (my recommendation) or generalise district alerts?

**Not verified:** NHMP closure criteria; visibility in ECMWF open data; EUMETSAT and IEM reuse terms; EPA station coverage; motorway code mapping and official lengths; positional accuracy; GFS result against raw NOAA fields (only Open-Meteo's served values were tested).

---

## 24. Recommended MVP

Phases 0, A, B, C, D, a minimal E and F, for **M-1 to M-5 and M-11**:
- section map with three separate things: observed (airports), forecast likelihood (48 h), official status (manual);
- reviewed bilingual advisories;
- visible freshness and degraded states;
- a verification log from day one.

About 10–13 developer-weeks. It will not be ready for the core of this fog season, so Phase 0 matters most; treat the first live period as shadow mode.

## 25. Production-grade target

```mermaid
flowchart TB
  subgraph Sources
    N[NWP and ensembles]
    C[CAMS]
    O[METAR, PMD, road sensors]
    S[Meteosat]
    H[NHMP feed]
  end
  N & C & O & S --> ING[Ingest workers]
  H --> CL[Closure register with human confirmation]
  ING --> EV[(Snapshots and artifacts)]
  EV --> SCI[Calibrated models and nowcast]
  SCI --> ASM[(Section assessments)]
  CL --> DB[(Status events)]
  ASM --> ADV[Lifecycle, drafting, verifier]
  ADV --> REV[Reviewer]
  REV & ASM & DB --> API[FastAPI and optional OGC or CAP export]
  API --> UI[Dashboard]
  ASM & EV --> VER[Verification and monitoring]
  VER --> SCI
```

Same modular monolith and database. Add PostGIS, object storage for imagery, GeoServer or extra processes only when a measured need appears.

---

## Sources checked today

[NHMP travel advisory](https://nhmp.gov.pk/travel-advisory) · [NHMP press releases](https://nhmp.gov.pk/Press_Releases) · [Closures reported 5 Dec](https://www.nation.com.pk/05-Dec-2026/dense-fog-smog-disrupt-travel-multiple-motorways-closed) · [Closures reported 6 Dec](https://www.24newshd.tv/06-Dec-2026/dense-fog-closes-sections-m-3-m-4-m-5-motorway-punjab) · [Open-Meteo terms](https://open-meteo.com/en/terms) · [Open-Meteo ECMWF API](https://open-meteo.com/en/docs/ecmwf-api) · [CAMS global forecasts](https://ads.atmosphere.copernicus.eu/datasets/cams-global-atmospheric-composition-forecasts) · [Aviation Weather data API](https://aviationweather.gov/data/api/) · [IEM ASOS archive](https://mesonet.agron.iastate.edu/request/download.phtml) · [Meteosat-9 IODC](https://space.oscar.wmo.int/satellites/view/meteosat_9_iodc)
