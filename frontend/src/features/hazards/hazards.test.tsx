import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { District, Signal } from '../../api/client'
import { DayStrip } from './DayStrip'
import { forecastDays, hazardMarks } from './hazards'

function signal(overrides: Partial<Signal> = {}): Signal {
  return {
    district_id: 'lahore',
    hazard: 'heavy_rain',
    level: 'severe',
    onset: '2026-12-04',
    expires: '2026-12-05',
    metric: 'precipitation_mm',
    unit: 'mm',
    peak_value: 120,
    peak_date: '2026-12-04',
    threshold: 100,
    days_over: ['2026-12-04', '2026-12-05'],
    snapshot_id: 1,
    ...overrides,
  }
}

const lahore: District = {
  id: 'lahore',
  feature_id: 'PK-LHR',
  lat: 31.5,
  lon: 74.3,
  name_en: 'Lahore',
  name_ur: null,
  province: 'Punjab',
} as District

const kasur: District = { ...lahore, id: 'kasur', feature_id: 'PK-KSR', lat: 31.1, lon: 74.4 }

describe('hazardMarks', () => {
  it('marks a district on a day its signal is over the threshold', () => {
    const marks = hazardMarks([signal()], [lahore], '2026-12-05')

    expect(marks).toEqual([
      { districtId: 'lahore', lon: 74.3, lat: 31.5, hazard: 'heavy_rain', level: 'severe' },
    ])
  })

  it('leaves out days the signal is not over the threshold', () => {
    expect(hazardMarks([signal()], [lahore], '2026-12-06')).toEqual([])
  })

  it('keeps one mark per district: the most severe, then rain before snow, wind and heat', () => {
    const marks = hazardMarks(
      [
        signal({ hazard: 'heatwave', level: 'extreme' }),
        signal({ hazard: 'strong_wind', level: 'extreme' }),
        signal({ hazard: 'heavy_rain', level: 'moderate' }),
        signal({ district_id: 'kasur', hazard: 'heatwave', level: 'moderate' }),
      ],
      [lahore, kasur],
      '2026-12-04',
    )

    expect(marks.map((mark) => [mark.districtId, mark.hazard, mark.level])).toEqual([
      ['lahore', 'strong_wind', 'extreme'],
      ['kasur', 'heatwave', 'moderate'],
    ])
  })

  it('has no icon for hazards outside the four, such as poor air quality', () => {
    const marks = hazardMarks([signal({ hazard: 'poor_air_quality' })], [lahore], '2026-12-04')

    expect(marks).toEqual([])
  })

  it('skips signals for districts it does not know', () => {
    expect(hazardMarks([signal({ district_id: 'nowhere' })], [lahore], '2026-12-04')).toEqual([])
  })
})

describe('forecastDays', () => {
  it('starts from today in Pakistan, not in UTC', () => {
    // 20:00 UTC is already 01:00 the next day in Pakistan (UTC+5)
    const days = forecastDays(new Date('2026-12-03T20:00:00Z'), 3)

    expect(days).toEqual(['2026-12-04', '2026-12-05', '2026-12-06'])
  })
})

describe('DayStrip', () => {
  const days = ['2026-12-03', '2026-12-04', '2026-12-05']

  it('names each day and marks the chosen one', () => {
    render(<DayStrip days={days} selected="2026-12-04" onSelect={() => {}} />)

    expect(screen.getByRole('button', { name: /today/i })).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByRole('button', { name: /fri 4/i })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('group', { name: /forecast day/i })).toBeInTheDocument()
  })

  it('chooses a day when one is pressed', () => {
    const onSelect = vi.fn()
    render(<DayStrip days={days} selected="2026-12-03" onSelect={onSelect} />)

    fireEvent.click(screen.getByRole('button', { name: /sat 5/i }))

    expect(onSelect).toHaveBeenCalledWith('2026-12-05')
  })
})
