import { lazy, Suspense, useCallback, useMemo, useState } from 'react'

import type { Alert, District } from './api/client'
import { AirQualityLegend } from './features/air-quality/AirQualityLegend'
import { useAirQuality } from './features/air-quality/queries'
import { AlertFeed } from './features/alerts/AlertFeed'
import { AlertLegend } from './features/alerts/AlertLegend'
import {
  airQualityAlerts,
  alertsByDistrict,
  highestAlertLevel,
  summariseAlerts,
  weatherAlerts,
} from './features/alerts/alerts'
import { useActiveAlerts, useAlertHistory } from './features/alerts/queries'
import { AccountMenu } from './features/auth/AccountMenu'
import { DistrictMap, type MapFocus } from './features/districts/DistrictMap'
import { DistrictPanel } from './features/districts/DistrictPanel'
import { DistrictSummary } from './features/districts/DistrictSummary'
import { DistrictPicker } from './features/districts/DistrictPicker'
import { useDistrictBoundaries, useDistricts } from './features/districts/queries'
import { ForecastSection } from './features/forecast/ForecastSection'
import { DayStrip } from './features/hazards/DayStrip'
import { forecastDays, hazardMarks } from './features/hazards/hazards'
import { ReviewPage } from './features/review/ReviewPage'
import { RunsPanel } from './features/runs/RunsPanel'
import { useCurrentSignals } from './features/signals/queries'
import type { Level } from './features/signals/signals'
import { usePage } from './lib/route'

/** The highest alert level and a tooltip line per map feature, for alerts grouped by district. */
function mapMarks(districts: District[], alerts: Map<string, Alert[]>) {
  const levels = new Map<string, Level>()
  const summaries = new Map<string, string>()
  for (const district of districts) {
    const group = alerts.get(district.id)
    if (!group || district.feature_id === null) continue
    const level = highestAlertLevel(group)
    const summary = summariseAlerts(group)
    if (level) levels.set(district.feature_id, level)
    if (summary) summaries.set(district.feature_id, summary)
  }
  return { levels, summaries }
}

function alertCount(alerts: Map<string, Alert[]>): number {
  let count = 0
  for (const group of alerts.values()) count += group.length
  return count
}

/** Days the cycle forecasts, today included (EWS_FORECAST_DAYS). */
const FORECAST_DAYS = 7
const NO_HAZARDS: ReturnType<typeof hazardMarks> = []

function MapPage() {
  const boundaries = useDistrictBoundaries()
  const districts = useDistricts()
  const activeAlerts = useActiveAlerts()
  const alertHistory = useAlertHistory()
  const airQuality = useAirQuality()
  const signals = useCurrentSignals()
  // Fixed at load; a page left open past midnight keeps yesterday's strip
  const [days] = useState(() => forecastDays(new Date(), FORECAST_DAYS))
  const [day, setDay] = useState(days[0])

  const [selectedFeatureId, setSelectedFeatureId] = useState<string | null>(null)
  const [mapLayer, setMapLayer] = useState<'alerts' | 'pm2_5'>('alerts')
  const [focus, setFocus] = useState<MapFocus | null>(null)
  // The runs panel shares the district panel's place; null follows the newest run
  const [runsOpen, setRunsOpen] = useState(false)
  const [selectedRunId, setSelectedRunId] = useState<number | null>(null)

  const selectedBoundary = useMemo(
    () =>
      boundaries.data?.features.find(
        (feature) => feature.properties.feature_id === selectedFeatureId,
      )?.properties ?? null,
    [boundaries.data, selectedFeatureId],
  )
  const selectedDistrict = districts.data?.find(
    (district) => district.feature_id === selectedFeatureId,
  )

  const byDistrict = useMemo(() => alertsByDistrict(activeAlerts.data ?? []), [activeAlerts.data])
  // Each map layer marks its own kind of alert: weather as fill, air quality as outline
  const weather = useMemo(
    () => alertsByDistrict(weatherAlerts(activeAlerts.data ?? [])),
    [activeAlerts.data],
  )
  const air = useMemo(
    () => alertsByDistrict(airQualityAlerts(activeAlerts.data ?? [])),
    [activeAlerts.data],
  )
  const weatherMarks = useMemo(
    () => mapMarks(districts.data ?? [], weather),
    [districts.data, weather],
  )
  const airMarks = useMemo(() => mapMarks(districts.data ?? [], air), [districts.data, air])
  const airQualityByDistrict = useMemo(
    () => new Map((airQuality.data ?? []).map((value) => [value.district_id, value])),
    [airQuality.data],
  )
  const pm25ByFeature = useMemo(() => {
    const values = new Map<string, number | null>()
    for (const district of districts.data ?? []) {
      const value = airQualityByDistrict.get(district.id)
      if (value && district.feature_id) values.set(district.feature_id, value.pm2_5_mean_ug_m3)
    }
    return values
  }, [airQualityByDistrict, districts.data])

  const hazards = useMemo(
    () => hazardMarks(signals.data?.signals ?? [], districts.data ?? [], day),
    [signals.data, districts.data, day],
  )

  const selectFeature = useCallback((featureId: string | null) => {
    setSelectedFeatureId(featureId)
    if (featureId !== null) setRunsOpen(false)
  }, [])
  const selectFromList = useCallback(
    (district: District) => {
      selectFeature(district.feature_id)
      setFocus({ lon: district.lon, lat: district.lat })
    },
    [selectFeature],
  )
  const openRun = useCallback((runId: number) => {
    setSelectedRunId(runId)
    setRunsOpen(true)
  }, [])

  return (
    <main className="relative h-dvh w-full overflow-hidden bg-wash">
      {boundaries.data && (
        <DistrictMap
          boundaries={boundaries.data}
          selectedFeatureId={selectedFeatureId}
          focus={focus}
          onSelect={selectFeature}
          levels={weatherMarks.levels}
          airLevels={airMarks.levels}
          summaries={mapLayer === 'alerts' ? weatherMarks.summaries : airMarks.summaries}
          layer={mapLayer}
          pm25={pm25ByFeature}
          hazards={mapLayer === 'alerts' ? hazards : NO_HAZARDS}
        />
      )}

      <div className="pointer-events-none absolute top-3 bottom-16 left-0 z-10 flex w-full max-w-[32rem] flex-col gap-4 md:bottom-9">
        <header className="plate pointer-events-auto mx-4 min-h-0 overflow-y-auto overscroll-contain">
          <p className="type-label text-signal">Pakistan</p>
          <h1 className="type-display mt-2 text-3xl leading-tight text-ink">
            Early Warning System
          </h1>
          <div
            className="mt-5 grid grid-cols-2 gap-2 rounded-sm border border-line/40 p-1.5"
            role="group"
            aria-label="Map layer"
          >
            {(['alerts', 'pm2_5'] as const).map((value) => (
              <button
                key={value}
                type="button"
                aria-pressed={mapLayer === value}
                onClick={() => setMapLayer(value)}
                className={`min-h-12 min-w-0 rounded-[3px] px-3 py-2 text-base leading-tight font-semibold [overflow-wrap:anywhere] ${mapLayer === value ? 'bg-ink text-panel' : 'text-ink hover:bg-wash'}`}
              >
                {value === 'alerts' ? 'Weather alerts' : 'Air quality'}
              </button>
            ))}
          </div>
          {mapLayer === 'alerts' && (
            <div className="mt-4">
              <DayStrip days={days} selected={day} onSelect={setDay} />
            </div>
          )}
          {districts.data && (
            <div className="mt-4">
              <DistrictPicker
                districts={districts.data}
                selectedFeatureId={selectedFeatureId}
                onSelect={selectFromList}
              />
            </div>
          )}
          {mapLayer === 'alerts' && activeAlerts.data && (
            <div className="mt-4">
              <AlertLegend alertCount={alertCount(weather)} districtCount={weather.size} />
            </div>
          )}
          {mapLayer === 'pm2_5' && (
            <div className="mt-4">
              <AirQualityLegend alertCount={alertCount(air)} districtCount={air.size} />
            </div>
          )}
          {mapLayer === 'pm2_5' && airQuality.isError && (
            <div className="mt-4 border-t border-line/30 pt-3" role="alert">
              <p className="text-sm text-ink/70">Air-quality data could not be loaded.</p>
              <button
                type="button"
                onClick={() => airQuality.refetch()}
                className="mt-2 rounded-sm bg-signal px-3 py-1.5 text-xs font-semibold text-white hover:bg-ink"
              >
                Load air quality again
              </button>
            </div>
          )}
          <button
            type="button"
            aria-pressed={runsOpen}
            onClick={() => setRunsOpen((open) => !open)}
            className="mt-4 min-h-12 w-full rounded-sm border border-line/40 px-4 py-2.5 text-base font-semibold text-ink hover:bg-wash"
          >
            Monitoring runs
          </button>
          <AccountMenu />
          {districts.isError && (
            <p className="mt-4 text-sm text-ink/70">
              The district list could not be loaded. You can still select districts on the map.
            </p>
          )}
        </header>

        {alertHistory.data && districts.data && (
          <div className="pointer-events-auto mt-auto hidden shrink-0 self-start md:block">
            <AlertFeed
              title={mapLayer === 'alerts' ? 'Weather alert history' : 'Air-quality alert history'}
              alerts={(mapLayer === 'alerts' ? weatherAlerts : airQualityAlerts)(alertHistory.data)}
              districts={districts.data}
              onSelect={selectFromList}
            />
          </div>
        )}
      </div>

      {(activeAlerts.isError || alertHistory.isError) && (
        <div
          className="plate absolute bottom-9 left-3 z-10 w-[min(20rem,calc(100%-1.5rem))]"
          role="alert"
        >
          <p className="text-sm text-ink">Alert information could not be loaded.</p>
          <button
            type="button"
            onClick={() => {
              activeAlerts.refetch()
              alertHistory.refetch()
            }}
            className="mt-2 rounded-sm bg-signal px-3 py-1.5 text-sm font-semibold text-white hover:bg-ink"
          >
            Load alerts again
          </button>
        </div>
      )}

      {boundaries.isPending && (
        <p className="absolute inset-0 grid place-items-center text-sm text-ink/70" role="status">
          Loading district boundaries…
        </p>
      )}

      {boundaries.isError && (
        <div className="absolute inset-0 grid place-items-center p-6" role="alert">
          <div className="plate max-w-sm">
            <h2 className="type-display text-lg text-ink">
              District boundaries could not be loaded
            </h2>
            <p className="mt-2 text-sm text-ink/70">
              Check that the API is running, then load them again.
            </p>
            <button
              type="button"
              onClick={() => boundaries.refetch()}
              className="mt-4 rounded-sm bg-signal px-3 py-1.5 text-sm font-semibold text-white hover:bg-ink"
            >
              Load boundaries again
            </button>
          </div>
        </div>
      )}

      {runsOpen && (
        <div className="absolute inset-x-3 bottom-9 z-10 md:inset-x-auto md:bottom-auto md:right-3 md:top-3 md:w-96">
          <RunsPanel
            districts={districts.data ?? []}
            selectedRunId={selectedRunId}
            onSelect={setSelectedRunId}
            onClose={() => setRunsOpen(false)}
          />
        </div>
      )}

      {boundaries.data && !runsOpen && (
        <div className="absolute inset-x-3 bottom-9 z-10 md:inset-x-auto md:bottom-auto md:right-3 md:top-3 md:w-96">
          <DistrictPanel
            boundary={selectedBoundary}
            district={selectedDistrict}
            onClose={() => setSelectedFeatureId(null)}
          >
            {selectedDistrict && (
              <>
                <DistrictSummary
                  alerts={activeAlerts.data && (byDistrict.get(selectedDistrict.id) ?? [])}
                  alertsFailed={activeAlerts.isError}
                  airQuality={airQualityByDistrict.get(selectedDistrict.id)}
                  onOpenRun={openRun}
                />
                {/* Keyed so the hovered day resets when another district is chosen */}
                <ForecastSection
                  key={selectedDistrict.id}
                  districtId={selectedDistrict.id}
                  selectedDay={day}
                  // A stale forecast can offer a day the strip doesn't list; ignore it
                  onSelectDay={(date) => days.includes(date) && setDay(date)}
                  signals={signals.data?.signals}
                />
              </>
            )}
          </DistrictPanel>
        </div>
      )}
    </main>
  )
}

// Staff only, so it loads apart from the map's bundle
const MonitoringPage = lazy(() =>
  import('./features/monitoring/MonitoringPage').then((m) => ({ default: m.MonitoringPage })),
)

/** The public map, the reviewers' queue at #/review, or staff monitoring at /monitoring. */
export default function App() {
  const page = usePage()
  if (page === 'monitoring')
    return (
      <Suspense fallback={null}>
        <MonitoringPage />
      </Suspense>
    )
  return page === 'review' ? <ReviewPage /> : <MapPage />
}
