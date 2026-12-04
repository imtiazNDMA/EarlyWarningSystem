import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { Signal } from '../../api/client'
import { condition, hazardDays } from './weather'
import { WeatherIcon } from './WeatherIcon'

function signal(overrides: Partial<Signal>): Signal {
  return {
    district_id: 'skardu',
    hazard: 'heavy_snow',
    level: 'moderate',
    onset: '2026-12-05',
    expires: '2026-12-05',
    metric: 'snowfall_cm',
    unit: 'cm',
    peak_value: 14.2,
    peak_date: '2026-12-05',
    threshold: 10,
    days_over: ['2026-12-05'],
    snapshot_id: 1,
    ...overrides,
  }
}

describe('condition', () => {
  it.each([
    [0, 'clear', 'Clear'],
    [2, 'partly', 'Partly cloudy'],
    [3, 'cloudy', 'Overcast'],
    [45, 'fog', 'Fog'],
    [53, 'rain', 'Drizzle'],
    [65, 'rain', 'Heavy rain'],
    [75, 'snow', 'Heavy snow'],
    [85, 'snow', 'Snow'],
    [96, 'thunder', 'Thunderstorm'],
    [null, 'cloudy', 'Conditions not given'],
    [4, 'cloudy', 'Cloudy'],
  ] as const)('code %s is %s', (code, kind, label) => {
    expect(condition(code)).toEqual({ kind, label })
  })
})

describe('hazardDays', () => {
  it('marks each day of a district signal with its highest level', () => {
    const days = hazardDays(
      [
        signal({ hazard: 'heavy_snow', level: 'moderate', days_over: ['2026-12-05'] }),
        signal({
          hazard: 'strong_wind',
          level: 'severe',
          days_over: ['2026-12-05', '2026-12-09'],
        }),
        signal({ hazard: 'poor_air_quality', level: 'extreme', days_over: ['2026-12-06'] }),
        signal({
          district_id: 'gilgit',
          hazard: 'heavy_rain',
          level: 'extreme',
          days_over: ['2026-12-05'],
        }),
      ],
      'skardu',
    )

    expect(days.get('2026-12-05')).toEqual({
      level: 'severe',
      hazards: ['strong_wind', 'heavy_snow'],
    })
    expect(days.get('2026-12-09')).toEqual({ level: 'severe', hazards: ['strong_wind'] })
    expect(days.has('2026-12-06')).toBe(false)
  })
})

describe('WeatherIcon', () => {
  const kinds = ['clear', 'partly', 'cloudy', 'fog', 'rain', 'snow', 'thunder'] as const

  it.each(kinds)('draws %s as a decorative, animated glyph', (kind) => {
    const { container } = render(
      <svg>
        <WeatherIcon kind={kind} size={30} />
      </svg>,
    )
    const icon = container.querySelector(`svg.wx.wx-${kind}`)
    expect(icon).not.toBeNull()
    expect(icon?.getAttribute('aria-hidden')).toBe('true')
  })

  // The icon's own kind class must not be a moving part's class, or the whole icon
  // moves and the reduced-motion rule, which stops only the parts, misses it
  it.each(kinds)('animates only the parts of %s, never the whole icon', (kind) => {
    const { container } = render(
      <svg>
        <WeatherIcon kind={kind} size={30} />
      </svg>,
    )
    const icon = container.querySelector('svg.wx')!
    const parts = new Set(
      Array.from(icon.querySelectorAll('[class]')).flatMap((e) => Array.from(e.classList)),
    )
    for (const name of Array.from(icon.classList)) expect(parts).not.toContain(name)
  })

  it.each([
    ['rain', '.wx-drop', 3],
    ['snow', '.wx-flake', 3],
    ['thunder', '.wx-bolt', 1],
    ['clear', '.wx-rays', 1],
  ] as const)('%s has its moving parts', (kind, part, count) => {
    const { container } = render(
      <svg>
        <WeatherIcon kind={kind} size={30} />
      </svg>,
    )
    expect(container.querySelectorAll(part)).toHaveLength(count)
  })
})
