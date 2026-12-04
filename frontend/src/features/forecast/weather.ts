import type { Signal } from '../../api/client'
import { ICON_HAZARDS } from '../hazards/hazards'
import { LEVELS, type Level } from '../signals/signals'

export type ConditionKind = 'clear' | 'partly' | 'cloudy' | 'fog' | 'rain' | 'snow' | 'thunder'

export type Condition = { kind: ConditionKind; label: string }

// Blue-greys from clear to stormy, each light enough for 4.5:1 ink text;
// severity hues stay reserved for hazard marks
export const SHADE: Record<ConditionKind, string> = {
  clear: '#e6f0f5',
  partly: '#d2e2ea',
  cloudy: '#b6c3ca',
  fog: '#b3c0c6',
  rain: '#82a6c0',
  snow: '#9fbccb',
  thunder: '#879dac',
}

/** What a WMO weather code, as Open-Meteo sends it, says about the day. */
export function condition(code: number | null): Condition {
  if (code === null) return { kind: 'cloudy', label: 'Conditions not given' }
  if (code === 0) return { kind: 'clear', label: 'Clear' }
  if (code === 1) return { kind: 'partly', label: 'Mainly clear' }
  if (code === 2) return { kind: 'partly', label: 'Partly cloudy' }
  if (code === 3) return { kind: 'cloudy', label: 'Overcast' }
  if (code === 45 || code === 48) return { kind: 'fog', label: 'Fog' }
  if (code >= 51 && code <= 57) return { kind: 'rain', label: 'Drizzle' }
  if ((code >= 61 && code <= 67) || (code >= 80 && code <= 82)) {
    return { kind: 'rain', label: code === 65 || code === 82 ? 'Heavy rain' : 'Rain' }
  }
  if ((code >= 71 && code <= 77) || code === 85 || code === 86) {
    return { kind: 'snow', label: code === 75 || code === 86 ? 'Heavy snow' : 'Snow' }
  }
  if (code >= 95 && code <= 99) return { kind: 'thunder', label: 'Thunderstorm' }
  return { kind: 'cloudy', label: 'Cloudy' }
}

/** The hazards over their threshold on one day: most severe first. */
export type HazardDay = { level: Level; hazards: string[] }

/**
 * Days on which a district has a hazard signal, by ISO date. Poor air quality is
 * left out: it has its own layer, as on the map.
 */
export function hazardDays(signals: Signal[], districtId: string): Map<string, HazardDay> {
  const byDay = new Map<string, Signal[]>()
  for (const signal of signals) {
    if (signal.district_id !== districtId || signal.hazard === 'poor_air_quality') continue
    for (const day of signal.days_over) byDay.set(day, [...(byDay.get(day) ?? []), signal])
  }
  const order = (hazard: string) => {
    const index = (ICON_HAZARDS as readonly string[]).indexOf(hazard)
    return index === -1 ? ICON_HAZARDS.length : index
  }
  const days = new Map<string, HazardDay>()
  for (const [day, found] of byDay) {
    found.sort(
      (a, b) =>
        LEVELS.indexOf(b.level) - LEVELS.indexOf(a.level) ||
        order(a.hazard) - order(b.hazard) ||
        a.hazard.localeCompare(b.hazard),
    )
    days.set(day, { level: found[0].level, hazards: found.map((s) => s.hazard) })
  }
  return days
}

const WEEKDAY = new Intl.DateTimeFormat('en-GB', { weekday: 'short' })
const DAY_MONTH = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short' })

/** Parse a YYYY-MM-DD date as a local calendar day, not a UTC instant. */
export function calendarDay(isoDate: string): Date {
  const [year, month, day] = isoDate.split('-').map(Number)
  return new Date(year, month - 1, day)
}

/** "Sat" */
export function weekday(isoDate: string): string {
  return WEEKDAY.format(calendarDay(isoDate))
}

/** "Sat 5 Dec" */
export function dayLabel(isoDate: string): string {
  return `${weekday(isoDate)} ${DAY_MONTH.format(calendarDay(isoDate))}`
}

/** "4°", or a dash when the value is missing. */
export function degrees(value: number | null): string {
  return value === null ? '–' : `${Math.round(value)}°`
}
