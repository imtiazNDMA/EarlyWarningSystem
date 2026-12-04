import { type ReactNode, useMemo, useState } from 'react'

import type { Forecast, Signal } from '../../api/client'
import { hazardLabel, LEVEL_COLOURS, LEVEL_LABELS } from '../signals/signals'
import { snowLine } from './hourly'
import { condition, dayLabel, degrees, hazardDays } from './weather'
import { WeekWheel } from './WeekWheel'

const FETCHED = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric',
  month: 'short',
  hour: '2-digit',
  minute: '2-digit',
})

function amount(value: number | null): string {
  return value === null ? '–' : value.toFixed(1)
}

function whole(value: number | null): string {
  return value === null ? '–' : `${Math.round(value)}`
}

type Props = {
  forecast: Forecast
  /** The day chosen on the map (ISO date); without it the view keeps its own. */
  selectedDay?: string
  onSelectDay?: (day: string) => void
  /** The district's hazard signals, to mark the days over a threshold. */
  signals?: Signal[]
  /** Shown under the day's figures, above the footer: the hour-by-hour chart. */
  children?: ReactNode
}

function Tile({ value, label, extra }: { value: string; label: string; extra?: string | null }) {
  return (
    <div className="min-w-0 rounded-md border border-line/30 bg-white px-3 py-2.5 [overflow-wrap:anywhere]">
      <p className="text-2xl font-bold leading-tight text-ink tabular-nums">{value}</p>
      <p className="mt-1 text-sm leading-snug text-ink/75">{label}</p>
      {extra && <p className="mt-1 text-sm leading-snug font-semibold text-signal">{extra}</p>}
    </div>
  )
}

export function ForecastView({
  forecast,
  selectedDay,
  onSelectDay,
  signals = [],
  children,
}: Props) {
  const { days } = forecast
  const [ownDay, setOwnDay] = useState<string | undefined>()
  const [preview, setPreview] = useState<number | null>(null)
  const hazards = useMemo(
    () => hazardDays(signals, forecast.district_id),
    [signals, forecast.district_id],
  )

  const chosen = selectedDay ?? ownDay
  // A day outside this forecast, such as yesterday's, falls back to the first
  const selected = Math.max(
    days.findIndex((d) => d.date === chosen),
    0,
  )
  const day = days[preview ?? selected] ?? days[0]

  if (!day) {
    return <p className="text-sm text-ink/70">The forecast source returned no days.</p>
  }

  const fetched = FETCHED.format(new Date(forecast.fetched_at))
  const hazard = hazards.get(day.date)

  function select(index: number) {
    const date = days[index].date
    setOwnDay(date)
    onSelectDay?.(date)
  }

  return (
    <div>
      {forecast.stale && (
        <p role="status" className="mb-3 border-l-2 border-ink pl-2 text-sm text-ink">
          The forecast source cannot be reached. This forecast was fetched on {fetched}.
        </p>
      )}

      <h3 className="type-display mb-2 text-lg leading-tight text-ink">This week</h3>
      <WeekWheel
        days={days}
        selected={selected}
        onSelect={select}
        onPreview={setPreview}
        hazards={hazards}
      />

      <div data-testid="forecast-readout" className="mt-2 grid grid-cols-2 gap-2">
        <Tile
          value={`${degrees(day.temperature_max_c)} / ${degrees(day.temperature_min_c)}`}
          label="High / low"
        />
        <Tile value={amount(day.precipitation_mm)} label="mm of rain" extra={snowLine(day.snowfall_cm)} />
        <Tile value={day.precipitation_probability_pct === null ? '–' : `${whole(day.precipitation_probability_pct)}%`} label="Chance of rain" />
        <Tile value={whole(day.wind_gusts_max_kmh)} label="Gusts km/h" />
      </div>
      {hazard && (
        <div className="mt-2 flex flex-wrap gap-1">
          {hazard.hazards.map((name) => (
            <span
              key={name}
              className="rounded-[2px] px-1.5 text-xs font-bold"
              style={{ background: LEVEL_COLOURS[hazard.level] }}
            >
              {LEVEL_LABELS[hazard.level]} {hazardLabel(name).toLowerCase()}
            </span>
          ))}
        </div>
      )}

      {children}

      <div className="mt-3 space-y-2">
        <details className="text-sm">
          <summary className="cursor-pointer text-ink/70 hover:text-ink">Show as a table</summary>
          <div className="overflow-x-auto">
            <table className="mt-2 w-full text-left font-mono text-xs">
              <thead>
                <tr className="text-ink/60">
                  <th className="py-1 font-sans font-semibold">Day</th>
                  <th className="py-1 font-sans font-semibold">Conditions</th>
                  <th className="py-1 text-right font-sans font-semibold">High °C</th>
                  <th className="py-1 text-right font-sans font-semibold">Low °C</th>
                  <th className="py-1 text-right font-sans font-semibold">Rain mm</th>
                  <th className="py-1 text-right font-sans font-semibold">Snow cm</th>
                  <th className="py-1 text-right font-sans font-semibold">Chance %</th>
                  <th className="py-1 text-right font-sans font-semibold">Gusts km/h</th>
                </tr>
              </thead>
              <tbody>
                {days.map((d) => (
                  <tr key={d.date} className="border-t border-line/20">
                    <td className="py-1 font-sans">{dayLabel(d.date)}</td>
                    <td className="py-1 font-sans">{condition(d.weather_code).label}</td>
                    <td className="py-1 text-right">{d.temperature_max_c ?? '–'}</td>
                    <td className="py-1 text-right">{d.temperature_min_c ?? '–'}</td>
                    <td className="py-1 text-right">{amount(d.precipitation_mm)}</td>
                    <td className="py-1 text-right">{amount(d.snowfall_cm)}</td>
                    <td className="py-1 text-right">{whole(d.precipitation_probability_pct)}</td>
                    <td className="py-1 text-right">{whole(d.wind_gusts_max_kmh)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-xs text-ink/50">Open-Meteo forecast, fetched {fetched}</p>
        </details>
        <a
          className="inline-block text-sm text-ink/75 underline hover:text-ink"
          href="https://open-meteo.com/"
          target="_blank"
          rel="noreferrer"
        >
          Open-Meteo.com
        </a>
      </div>
    </div>
  )
}
