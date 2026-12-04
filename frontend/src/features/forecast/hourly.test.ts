import { describe, expect, it } from 'vitest'

import type { HourlyForecast } from '../../api/client'
import { hourAmount, hoursOn, snowLine, startHour } from './hourly'

function hour(time: string, overrides: Partial<HourlyForecast> = {}): HourlyForecast {
  return {
    time,
    temperature_c: 1,
    precipitation_mm: 0,
    snowfall_cm: 0,
    precipitation_probability_pct: 10,
    weather_code: 3,
    cloud_cover_pct: 80,
    wind_speed_kmh: 8,
    wind_direction_deg: 270,
    wind_gusts_kmh: 18,
    is_day: true,
    ...overrides,
  }
}

const pad = (n: number) => String(n).padStart(2, '0')
const TWO_DAYS = [4, 5].flatMap((d) =>
  Array.from({ length: 24 }, (_, h) => hour(`2026-12-${pad(d)}T${pad(h)}:00:00`)),
)

describe('hoursOn', () => {
  it('keeps only the hours of the day, in order', () => {
    const hours = hoursOn(TWO_DAYS, '2026-12-05')

    expect(hours).toHaveLength(24)
    expect(hours[0].time).toBe('2026-12-05T00:00:00')
    expect(hours[23].time).toBe('2026-12-05T23:00:00')
  })

  it('is empty for a day it has no hours for', () => {
    expect(hoursOn(TWO_DAYS, '2026-12-09')).toEqual([])
  })
})

describe('startHour', () => {
  // 09:30 UTC is 14:30 in Pakistan
  const now = new Date('2026-12-04T09:30:00Z')

  it('starts today at the current hour in Pakistan', () => {
    expect(startHour(hoursOn(TWO_DAYS, '2026-12-04'), '2026-12-04', now)).toBe(14)
  })

  it('starts another day at noon', () => {
    expect(startHour(hoursOn(TWO_DAYS, '2026-12-05'), '2026-12-05', now)).toBe(12)
  })

  it('starts at the first hour when the day has no noon', () => {
    const morning = TWO_DAYS.slice(24, 30)

    expect(startHour(morning, '2026-12-05', now)).toBe(0)
  })

  it('starts at the first hour when there are none for the current time', () => {
    const evening = TWO_DAYS.slice(18, 24)

    expect(startHour(evening, '2026-12-04', now)).toBe(0)
  })
})

describe('hourAmount', () => {
  it('gives snow depth for a snowy hour', () => {
    expect(hourAmount(hour('t', { precipitation_mm: 0.2, snowfall_cm: 0.7 }))).toBe('0.7 cm')
  })

  it('gives precipitation for a wet hour', () => {
    expect(hourAmount(hour('t', { precipitation_mm: 0.2 }))).toBe('0.2 mm')
  })

  it('gives nothing for a dry or unknown hour', () => {
    expect(hourAmount(hour('t'))).toBeNull()
    expect(hourAmount(hour('t', { precipitation_mm: null, snowfall_cm: null }))).toBeNull()
  })
})

describe('snowLine', () => {
  it('names the snow depth only when there is some', () => {
    expect(snowLine(1.8)).toBe('1.8 cm snow')
    expect(snowLine(0)).toBeNull()
    expect(snowLine(null)).toBeNull()
  })
})
