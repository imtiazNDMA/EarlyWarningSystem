# Pakistan rainfall verification reference

Research for [#124](https://github.com/imtiazNDMA/EarlyWarningSystem/issues/124), consumed by
[#128](https://github.com/imtiazNDMA/EarlyWarningSystem/issues/128). Checked 15 December 2026
against provider documentation and unauthenticated calls to provider servers. No account was
created and no licence was accepted. Anything not confirmed is listed under
[Unverified](#unverified).

## Recommendation

1. **Cases: April 2024, July-August 2024 and 1 July-15 September 2025.** Station reports, a
   gauge-adjusted satellite product and archived ECMWF forecasts all overlap there.
2. **District reference: IMERG V07 Final, built from the half-hourly files**, averaged over the
   district polygon for the same window as the forecast, with the half-hourly quality index carried
   into the report.
3. **Point check: GHCNh station reports** (the hourly successor to ISD, not GHCN-Daily), reported
   beside IMERG, never merged with it and never presented as district truth.
4. **Window: 00:00-00:00 UTC** (05:00 to 05:00 Pakistan time), summed from the two 12-hour station
   totals ending 12:00 and 00:00 UTC. Both IFS and AIFS steps can reproduce it.
5. **Report October 2025 onward as a coverage gap** for district verification: IMERG V07 Final ends
   on 30 September 2025. This includes all of monsoon 2026 and the project's own forecast archive.
6. Do not use CHIRPS daily values or ERA5 as the reference.

IMERG Final needs a (free) NASA Earthdata account, which a person has to create. The station check
needs no account and can start now.

## Candidate references

| Reference | Licence | Access | Quality information | Coverage and resolution | Overlap with forecasts from 2024-02 | Verdict |
|---|---|---|---|---|---|---|
| IMERG V07 Final | NASA: "freely available", acknowledge the source ([policy](https://gpm.nasa.gov/data/policy)) | Earthdata Login (download URL redirects to `urs.earthdata.nasa.gov`, checked) | Quality index in half-hourly and monthly files; random error ([technical documentation](https://gpm.nasa.gov/sites/default/files/2023-07/IMERG_TechnicalDocumentation_final_230713.pdf)) | 0.1 degrees, half-hourly, 1998 to **30 September 2025** ([CMR](https://cmr.earthdata.nasa.gov/search/collections.json?short_name=GPM_3IMERGDF)) | 2024-02 to 2025-09 | **Use** |
| IMERG V07 Late | As above | As above | Daily file has `randomError` and sample counts, no quality index ([CMR](https://cmr.earthdata.nasa.gov/search/collections.umm_json?short_name=GPM_3IMERGDL&version=07)) | 0.1 degrees; about 14 h latency ([GPM](https://gpm.nasa.gov/resources/documents/imerg-v07-technical-documentation)); granules to 13 December 2026 | Whole period | Provisional only: no monthly gauge adjustment; V08 pending |
| GHCNh | No licence text; NOAA disclaims warranty; citation [DOI 10.25921/jp3d-3v19](https://doi.org/10.25921/jp3d-3v19) ([metadata](https://www.ncei.noaa.gov/metadata/geoportal/rest/metadata/item/gov.noaa.ncdc:C01688/html)) | Open, no account ([by-year files](https://www.ncei.noaa.gov/oa/global-historical-climatology-network/index.html#hourly/)) | Per-value quality, measurement, report-type and source codes ([documentation](https://www.ncei.noaa.gov/oa/global-historical-climatology-network/hourly/doc/ghcnh_DOCUMENTATION.pdf)) | 3-, 6-, 12- and 24-hour totals; 20-25 stations with precipitation in the cases | 2024 to September 2025 good; changes in 2026 (below) | **Use as point check** |
| GHCN-Daily | Cite Menne et al. 2012 and DOI ([readme](https://noaa-ghcn-pds.s3.amazonaws.com/readme.txt)) | Open | Measurement, quality and source flags | 35 Pakistan stations with precipitation, 26 reporting since 2025 | Collapses after August 2025 | Do not use |
| PMD daily rainfall sheets | None published (unverified) | Public PDFs, e.g. [18-04-2024](https://nwfc.pmd.gov.pk/new/assets/rainfall/18-04-2024.pdf); server did not answer from here | Unverified | Unverified | April 2024 sheets are indexed by search | Ask PMD |
| PMD station data on request | Paid, on letterhead, advance payment ([CDPC](https://cdpc.pmd.gov.pk/cost.htm), [price sheet](https://www.pmd.gov.pk/rmc/RMCK/images/dataCharges.pdf)) | Manual request | Unverified | The national network; 43 gauges used in [a 2024 study](https://www.mdpi.com/2072-4292/16/24/4803) | Could close the 2025-09 onward gap | Human decision |
| FFD current-weather JSON | None published ([widget page](https://ffd.pmd.gov.pk/weather-widget)) | Keyless | Unverified | Current observations only, no history endpoint | None retrospectively | Not usable for replay; see [pmd-data-feasibility](pmd-data-feasibility.md) |
| CHIRPS v3 | CC BY 4.0, rights also waived ([CHC](https://www.chc.ucsb.edu/data/chirps3)) | Open | Preliminary and final; no per-cell quality flag found | 0.05 degrees; base resolution is pentad and month | Whole period | Pentad totals only, see below |
| GPCC First Guess Daily | CC BY 4.0 for DWD open data ([DWD](https://www.dwd.de/EN/service/legal_notice/legal_notice_node.html)) | Open | Station count, standard deviation, kriging error per cell ([DWD](https://opendata.dwd.de/climate_environment/GPCC/html/gpcc_firstguess_daily_doi_download.html)) | 1.0 degree, daily, from 2009 | Whole period | Too coarse for a district |
| MSWEP | CC BY-NC 4.0 ([Uni Hamburg ICDC](https://www.cen.uni-hamburg.de/en/icdc/data/atmosphere/mswep-precipitation-amount.html)) | Application form | Unverified | Unverified | Unverified | Not pursued: needs an application, blends reanalysis |

Why not the others:

- **CHIRPS daily** is a pentad total split across days using IMERG Late (`sat`) or ERA5 (`rnl`).
  The provider says daily extremes are redistributed pentad amounts, not station daily values, and
  recommends pentad or monthly totals
  ([readme](https://data.chc.ucsb.edu/products/CHIRPS/v3.0/daily/final/readme.txt)). `rnl` also
  borrows its daily timing from an ECMWF model, so it is not independent of IFS.
- **ERA5 and ERA5-Land** are model reanalyses, not observations, and share the IFS model family.

### What IMERG is, and is not

- It is a satellite estimate. The Final run is adjusted to monthly gauge analyses (GPCC), so it is
  **not independent of the gauge network** at monthly scale. Say so in any report that shows both.
- Over Pakistan, V07B Final against 43 PMD gauges, **monthly** 2003-2020, gave correlation
  0.88-0.91 in Khyber Pakhtunkhwa, Punjab, Sindh and Balochistan; about 0.65 above 3000 m; in
  Gilgit-Baltistan 0.62 with +77 % bias
  ([Remote Sensing 16, 4803](https://www.mdpi.com/2072-4292/16/24/4803)). That study computes no
  daily scores, detection or false-alarm rates, so it does **not** establish skill for daily
  events.
- Half-hourly quality index guidance: 0-0.4 questionable, 0.4-0.6 fair, 0.6-1 good. The index is
  lowered over frozen ground
  ([technical documentation](https://gpm.nasa.gov/sites/default/files/2023-07/IMERG_TechnicalDocumentation_final_230713.pdf)).
- V08 Final was planned for summer, then "fall of 2026"
  ([April](https://gpm.nasa.gov/data/news/imerg-v08-transition-schedule),
  [August](https://gpm.nasa.gov/data/news/update-imerg-v08-transition-schedule-aug-2026)) and had
  no collection in NASA's catalogue on 15 December 2026. Pin the version in every report.

### What the station record is

Measured from the GHCNh by-year files for the 101 `PK` station identifiers on 15 December 2026.
Shares are of stations that have the named report type in the window.

| Window | 00-00 UTC days from 12-hour pairs | 24-hour total ending 03:00 UTC |
|---|---|---|
| 12-21 April 2024 | 20 stations, 191 station-days | 20 stations, 182 of 200 (91 %) |
| July-August 2024 | 20 stations, 1,108 of 1,240 (89 %) | 20 stations, 1,151 of 1,240 (93 %) |
| 1 July-15 September 2025 | 25 stations, 1,451 of 1,925 (75 %); 19 stations at 80 % or better | 25 stations, 1,528 of 1,925 (79 %) |
| April-July 2026 | None: 12-hour totals stop on 26 March 2026 | 22 stations; about 2,400 station-days |
| August 2026 | None | None |
| September 2026 onward | None | 22 stations, partial (272 station-days in September, about 110-140 a month after) |

- Up to 26 March 2026 the totals come from GHCNh sources 220 and 223 as SYNOP (`FM12`) reports,
  with quality code `1` (good) available. From April 2026 only source 412 remains, as BUFR (`FM94_1`)
  24-hour totals with **no quality code**.
- A measurement code `T` marks trace rain. A missing report is **unknown, not dry**; never fill
  with zero.
- The 24-hour total ending 03:00 UTC (08:00 Pakistan time) has the better coverage in 2024. It
  suits an IFS-only sensitivity run, because 03:00 is an IFS step but not an AIFS six-hourly step.
- GHCN-Daily is a poorer copy of the same reporting. Its Pakistan values are `S`/`2` (summary of
  day from SYNOP), which its
  [readme](https://noaa-ghcn-pds.s3.amazonaws.com/readme.txt) says to "use with caution" for
  precipitation; it states no observation window; and it had only 44 % of station-days in
  monsoon 2025 and 9 % in 2026.

### Timestamp check

**A total's timestamp is the end of its window.** Match a 12- or 24-hour total stamped T to the
hours up to T.

- WMO defines the SYNOP precipitation period as "ending at the time of the report" (tR, code table
  4019; [NOAA copy](https://www.nodc.noaa.gov/archive/arc0021/0002199/1.1/data/0-data/HTML/WMO-CODE/WMO4019.HTM),
  seen through search, not compared with the current Manual on Codes). The GHCNh documentation does
  not say either way.
- The by-year files agree. A total should not be smaller than the sum of the 3-hour totals inside
  its window. Where that sum is above zero:

| Total | Fits if the window ends at T | Fits if it starts at T |
|---|---|---|
| 12-hour | 1,812 of 2,196 (83 %) | 493 of 2,192 (22 %) |
| 24-hour | 1,423 of 1,773 (80 %) | 405 of 1,770 (23 %) |

**Open quality problem:** even with the right window, about one in six 12-hour totals and one in five
24-hour totals are smaller than their 3-hour parts, and quality codes were not filtered in this test.
#128 should flag such station-days as inconsistent and report how many it drops.

## Archived operational forecasts

| Archive | Coverage | Licence | Note |
|---|---|---|---|
| ECMWF Open Data on [AWS](https://registry.opendata.aws/ecmwf-forecasts/) | 18 January 2023 (0.4 degrees); IFS 0.25 degrees from 1 February 2024 (bucket listing) | CC BY 4.0 and ECMWF terms | ECMWF's own server keeps only about 12 runs ([ECMWF](https://www.ecmwf.int/en/forecasts/datasets/open-data)) |
| Project pilot archive | From 7 December 2026 ([pilot](ecmwf-rainfall-pilot.md)) | Same | No overlap with any qualified reference yet |
| Open-Meteo [Previous Runs](https://open-meteo.com/en/docs/previous-runs-api) | Most models from January 2024 | CC BY 4.0, non-commercial free tier ([terms](https://open-meteo.com/en/terms)) | Fixed lead offsets of 1-7 days, not whole runs |
| Open-Meteo [Historical Forecast](https://open-meteo.com/en/docs/historical-forecast-api) | IFS 0.25 degrees from 3 February 2024 | As above | Stitches the first hours of each run: **not** usable to verify lead time |

Checked on the AWS mirror: the +24 h IFS 0.25 degree index exists for 00 and 12 UTC on
10-21 April 2024 and 12-31 August 2025, and for 00 UTC on every day of July-August 2024. An AIFS
index exists for the same dates. The 2024 `aifs` stream predates the operational `aifs-single`
product, so report it as a different model version. Only index presence was checked, not field
contents, and only the 24 h step. The rest of monsoon 2025 was not checked.

A Pakistan calendar day starts at 19:00 UTC, which forecast steps cannot reproduce; hence the UTC
window.

## Terrain and station limitations

- 20-25 reporting stations for 155 districts: most districts have no gauge, and one gauge does not
  describe a district's area rainfall.
- The north is where both references are weakest. Stations sit in valleys, on plains and at
  airports; satellite error is highest above 3000 m
  ([study](https://www.mdpi.com/2072-4292/16/24/4803)); gauges undercatch in the mountainous Indus
  basin, so the true amount is itself uncertain
  ([HESS 24, 427](https://hess.copernicus.org/articles/24/427/2020/)).
- Cloudbursts fall between stations. Buner's flash flood was on 15 August 2025
  ([OCHA assessment](https://reliefweb.int/report/pakistan/pakistan-rapid-needs-assessment-rna-report-buner-16-18-august-2025)),
  and no GHCNh station there is in the record; the largest 00-00 UTC totals from 20 stations were
  72 mm (Kakul) on 14 August and 33 mm (Balakot) on 15 August. A 0.1 degree satellite estimate and
  a 0.25 degree forecast (about 25 km) both smooth such cells. Score district or regional heavy
  rain and label cloudburst and flash-flood performance as not assessed.
- Snow and frozen ground degrade gauges and satellite; flag high-altitude districts.

## Case set and coverage gaps

| Case | Window | Why | Examples from stations (00-00 UTC) |
|---|---|---|---|
| A. April 2024 rains | 12-21 April 2024, dry days included | 191 station-days; IMERG Final and IFS available | 15 April: Drosh 59, Kakul 54 mm |
| B. Monsoon 2024 | 1 July-31 August 2024 | 89 % complete, wet and dry days, so false alarms can be counted | Lahore 130 mm (1 August), Balakot 113 mm (3 August) |
| C. Monsoon 2025 | 1 July-15 September 2025 | 75 % complete; operational AIFS Single; includes mid-August flash floods | See the Buner note above |

Score whole windows, not only storm days: misses and false alarms need the quiet days. Suggested
use: tune matching and thresholds on A and B, keep C held out.

Documented gaps:

- **October 2025 to March 2026:** stations only (12-hour pairs, much less complete), no IMERG Final.
- **April-July 2026:** stations only, 24-hour totals ending 03:00 UTC without quality codes; label
  any result provisional. IMERG Late gives a second provisional view.
- **August 2026:** no usable station record. September 2026 onward is partial.
- **Project's own snapshots and ECMWF archive:** no qualified district reference yet, so #128 has
  to fetch historical fields from the AWS mirror into its own read-only store. It must not write
  them into live snapshots.
- **Cloudbursts, flash floods and high terrain:** not verifiable with these references.

For #128: these windows hold few independent heavy events. Report sample counts beside every score
and do not treat neighbouring districts on the same day as independent.

## Blocked on a human decision

1. **Create a NASA Earthdata account** and authorise GES DISC, for IMERG. Needs a person to accept
   the terms. Decide where the credential lives.
2. **Ask PMD** for daily station rainfall (cost, redistribution rights, whether results may be
   published) or for permission to use the daily sheets. This is the most promising route to a
   good gauge reference for 2026.
3. **Accept the scope**: verification ending September 2025, or wait for IMERG V08 Final.
4. **Confirm reuse terms** for GHCNh Pakistan values before publishing station-level numbers
   (they originate from national SYNOP exchange; see below).

## Unverified

- Licence or reuse conditions of the Pakistan values inside GHCNh. WMO's
  [Unified Data Policy](https://wmo.int/wmo-unified-data-policy-resolution-res1) makes core data
  free and unrestricted, but it was not confirmed that these precipitation values are core data.
- PMD daily sheets: station count, window, units, completeness, licence (server unreachable).
- PMD prices are current; the two published schedules differ.
- Which organisations GHCNh sources 220, 223 and 412 are; whether the August 2026 hole and the
  2026 source change will be backfilled.
- Why some station totals are smaller than the 3-hour totals inside them (see Timestamp check).
- IMERG daily-event skill over Pakistan, and IMERG's estimate for the case events (no data was
  downloaded: login required).
- GSMaP terms and access (JAXA guide page was unavailable); MSWEP latest terms (provider page
  unreachable).
- Contents of the archived ECMWF fields, and model cycle changes across 2024-2025.
