import type { Alert, AirQuality } from '../../api/client'
import { AirQualityAttribution } from '../air-quality/AirQualityAttribution'
import { AlertList, type OpenRun } from '../alerts/AlertList'
import { hazardLabel } from '../signals/signals'

type Props = {
  /** Active alerts for the district; undefined while they load. */
  alerts: Alert[] | undefined
  /** The alerts could not be loaded. */
  alertsFailed?: boolean
  airQuality: AirQuality | undefined
  onOpenRun?: OpenRun
  /** Hazards the last cycle had insufficient data for; null while that loads. */
  insufficient?: string[] | null
}

const TILE = 'rounded-md border border-line/30 bg-wash/60 px-3 py-2'

/** The district at a glance: its alerts and today's air quality. */
export function DistrictSummary({ alerts, alertsFailed = false, airQuality, onOpenRun, insufficient = [] }: Props) {
  const pm25 = airQuality?.pm2_5_mean_ug_m3 ?? null
  const hasAlerts = alerts !== undefined && alerts.length > 0

  return (
    <section className="mb-4 border-b border-line/30 pb-4">
      {/* Alerts keep their full cards; squeezing them into a tile would hide severity */}
      {hasAlerts && (
        <div className="mb-3">
          <AlertList alerts={alerts} onOpenRun={onOpenRun} />
        </div>
      )}
      {insufficient !== null && insufficient.length > 0 && (
        <p role="status" className="mb-3 border-l-2 border-ink pl-2 text-sm text-ink">
          Insufficient data to assess{' '}
          {insufficient.map((hazard) => hazardLabel(hazard).toLowerCase()).join(', ')}. This does not
          mean there is no hazard.
        </p>
      )}
      <div className={`grid gap-2 ${hasAlerts ? 'grid-cols-1' : 'grid-cols-2'}`}>
        {!hasAlerts && (
          <div data-testid="alerts-tile" className={TILE}>
            <p className="type-label text-ink/60">Alerts</p>
            <p className="mt-0.5 text-xl font-extrabold text-signal">
              {alertsFailed
                ? 'Unavailable'
                : alerts === undefined || insufficient === null
                  ? '…'
                  : insufficient.length > 0
                    ? 'Insufficient data'
                    : '● None'}
            </p>
          </div>
        )}
        <div data-testid="air-tile" className={TILE}>
          <p className="type-label text-ink/60">Air · PM2.5</p>
          <p className="mt-0.5 text-xl font-extrabold text-ink">
            {pm25 === null ? '—' : pm25.toFixed(1)}
            {pm25 !== null && <span className="ml-1 text-xs font-semibold text-ink/60">µg/m³</span>}
          </p>
        </div>
      </div>
      {pm25 !== null && <AirQualityAttribution />}
    </section>
  )
}
