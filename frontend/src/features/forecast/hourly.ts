import type { HourlyForecast } from '../../api/client'
import { forecastDays } from '../hazards/hazards'

const PAKISTAN_HOUR = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Asia/Karachi',
  hour: '2-digit',
  hourCycle: 'h23',
})

/** The hour of a local ISO time, "2026-12-04T14:00:00" -> 14. */
export const hourOf = (hour: HourlyForecast) => Number(hour.time.slice(11, 13))

/** The hours of one day (an ISO date), in order. */
export function hoursOn(hours: HourlyForecast[], day: string): HourlyForecast[] {
  return hours.filter((hour) => hour.time.startsWith(day))
}

/**
 * Where to start reading a day: the current hour in Pakistan on today, noon on
 * other days, else the first hour there is. An index into `hours`.
 */
export function startHour(hours: HourlyForecast[], day: string, now: Date): number {
  const [today] = forecastDays(now, 1)
  const wanted = day === today ? Number(PAKISTAN_HOUR.format(now)) : 12
  return Math.max(
    hours.findIndex((hour) => hourOf(hour) === wanted),
    0,
  )
}

/** Snow depth for a snowy hour, else precipitation for a wet one, else null. */
export function hourAmount(hour: HourlyForecast): string | null {
  if (hour.snowfall_cm) return `${hour.snowfall_cm.toFixed(1)} cm`
  if (hour.precipitation_mm) return `${hour.precipitation_mm.toFixed(1)} mm`
  return null
}

/** "1.8 cm snow" on a day with snowfall, else null. */
export function snowLine(snowfallCm: number | null): string | null {
  return snowfallCm ? `${snowfallCm.toFixed(1)} cm snow` : null
}
