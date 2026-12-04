import { useMemo, useState } from 'react'

import { CloudCeiling } from './CloudCeiling'
import { hourOf, hoursOn, startHour } from './hourly'
import { useHourlyForecast } from './queries'
import { condition, dayLabel } from './weather'

const FETCHED = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric',
  month: 'short',
  hour: '2-digit',
  minute: '2-digit',
})

const fixed = (value: number | null) => (value === null ? '–' : value.toFixed(1))
const whole = (value: number | null) => (value === null ? '–' : `${Math.round(value)}`)
const pad = (n: number) => String(n).padStart(2, '0')

type Props = {
  districtId: string
  /** The selected day, an ISO date. */
  day: string
}

/** The selected day hour by hour, under a cloud ceiling. */
export function HourlySection({ districtId, day }: Props) {
  const hourly = useHourlyForecast(districtId)
  const [now] = useState(() => new Date())
  // The hour picked on the chart; another day starts afresh at its own start hour
  const [picked, setPicked] = useState<number | null>(null)
  const [pickedOn, setPickedOn] = useState(day)
  if (pickedOn !== day) {
    setPickedOn(day)
    setPicked(null)
  }
  const hours = useMemo(
    () => (hourly.data ? hoursOn(hourly.data.hours, day) : []),
    [hourly.data, day],
  )
  const selected = picked ?? startHour(hours, day, now)

  return (
    <section className="mt-5">
      <h3 className="type-label mb-1 text-ink/60">{dayLabel(day)}, hour by hour</h3>
      {hourly.isPending ? (
        <div
          role="status"
          className="h-[268px] animate-pulse rounded-md bg-wash motion-reduce:animate-none"
        >
          <span className="sr-only">Loading hourly forecast…</span>
        </div>
      ) : hourly.isError ? (
        <p className="text-sm text-ink/70">Hourly forecast unavailable</p>
      ) : hours.length === 0 ? (
        <p className="text-sm text-ink/70">No hourly forecast for this day</p>
      ) : (
        <>
          {hourly.data.stale && (
            <p role="status" className="mb-2 border-l-2 border-ink pl-2 text-sm text-ink">
              The forecast source cannot be reached. This hourly forecast was fetched on{' '}
              {FETCHED.format(new Date(hourly.data.fetched_at))}.
            </p>
          )}
          <CloudCeiling hours={hours} selected={selected} onSelect={setPicked} />
          <details className="mt-2 text-sm">
            <summary className="cursor-pointer text-ink/70 hover:text-ink">
              Show hours as a table
            </summary>
            <div className="overflow-x-auto">
              <table className="mt-2 w-full text-left font-mono text-xs">
                <thead>
                  <tr className="text-ink/60">
                    {[
                      'Time',
                      'Conditions',
                      '°C',
                      'mm',
                      'Snow cm',
                      'Chance %',
                      'Wind km/h',
                      'Gusts km/h',
                    ].map((name, i) => (
                      <th
                        key={name}
                        className={`py-1 font-sans font-semibold ${i > 1 ? 'text-right' : ''}`}
                      >
                        {name}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {hours.map((h) => (
                    <tr key={h.time} className="border-t border-line/20">
                      <td className="py-1">{pad(hourOf(h))}:00</td>
                      <td className="py-1 font-sans">{condition(h.weather_code).label}</td>
                      <td className="py-1 text-right">{fixed(h.temperature_c)}</td>
                      <td className="py-1 text-right">{fixed(h.precipitation_mm)}</td>
                      <td className="py-1 text-right">{fixed(h.snowfall_cm)}</td>
                      <td className="py-1 text-right">{whole(h.precipitation_probability_pct)}</td>
                      <td className="py-1 text-right">{whole(h.wind_speed_kmh)}</td>
                      <td className="py-1 text-right">{whole(h.wind_gusts_kmh)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}
    </section>
  )
}
