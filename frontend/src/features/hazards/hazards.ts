import type { District, Signal } from '../../api/client'
import { LEVELS, type Level } from '../signals/signals'

/** Hazards drawn as map icons, in the order a tie between them is settled. */
export const ICON_HAZARDS = ['heavy_rain', 'heavy_snow', 'strong_wind', 'heatwave'] as const
export type IconHazard = (typeof ICON_HAZARDS)[number]

export type HazardMark = {
  districtId: string
  lon: number
  lat: number
  hazard: IconHazard
  level: Level
}

function isIconHazard(hazard: string): hazard is IconHazard {
  return (ICON_HAZARDS as readonly string[]).includes(hazard)
}

/**
 * One icon per district whose signal is over its threshold on the day (an ISO date):
 * the most severe level, then the earlier hazard in ICON_HAZARDS.
 */
export function hazardMarks(signals: Signal[], districts: District[], day: string): HazardMark[] {
  const places = new Map(districts.map((district) => [district.id, district]))
  const marks = new Map<string, HazardMark>()
  for (const signal of signals) {
    const place = places.get(signal.district_id)
    if (!place || !isIconHazard(signal.hazard) || !signal.days_over.includes(day)) continue
    const current = marks.get(signal.district_id)
    const rank = (mark: Pick<HazardMark, 'hazard' | 'level'>) =>
      LEVELS.indexOf(mark.level) * ICON_HAZARDS.length - ICON_HAZARDS.indexOf(mark.hazard)
    const candidate: HazardMark = {
      districtId: signal.district_id,
      lon: place.lon,
      lat: place.lat,
      hazard: signal.hazard,
      level: signal.level,
    }
    if (!current || rank(candidate) > rank(current)) marks.set(signal.district_id, candidate)
  }
  return [...marks.values()]
}

const PAKISTAN_DATE = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Karachi' })

/** ISO dates from today in Pakistan, where forecast days are counted. */
export function forecastDays(now: Date, count: number): string[] {
  const today = PAKISTAN_DATE.format(now)
  const start = Date.parse(`${today}T00:00:00Z`)
  return Array.from({ length: count }, (_, index) =>
    new Date(start + index * 86_400_000).toISOString().slice(0, 10),
  )
}
