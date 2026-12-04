import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import type { DailyForecast } from '../../api/client'
import type { HazardDay } from './weather'
import { WeekWheel } from './WeekWheel'

function day(date: string, overrides: Partial<DailyForecast> = {}): DailyForecast {
  return {
    date,
    temperature_max_c: 4,
    temperature_min_c: -2,
    precipitation_mm: 0,
    precipitation_probability_pct: 10,
    wind_speed_max_kmh: 9,
    wind_gusts_max_kmh: 22,
    weather_code: 0,
    snowfall_cm: 0,
    uv_index_max: 2,
    ...overrides,
  }
}

const WEEK = ['04', '05', '06', '07', '08', '09', '10'].map((d) => day(`2026-12-${d}`))

function wheel(overrides: Partial<React.ComponentProps<typeof WeekWheel>> = {}) {
  const props = {
    days: WEEK,
    selected: 0,
    onSelect: vi.fn(),
    onPreview: vi.fn(),
    hazards: new Map<string, HazardDay>(),
    ...overrides,
  }
  render(<WeekWheel {...props} />)
  return props
}

describe('WeekWheel', () => {
  it('has a segment per day, starting with today', () => {
    wheel()

    const segments = screen.getAllByRole('radio')
    expect(segments).toHaveLength(7)
    expect(segments[0]).toHaveAccessibleName(/^Fri 4 Dec, Clear, high 4°$/)
    expect(screen.getByText('Today')).toBeInTheDocument()
    expect(screen.queryByText('Tdy')).not.toBeInTheDocument()
  })

  it('draws as many segments as the forecast has days', () => {
    wheel({ days: WEEK.slice(0, 3) })

    expect(screen.getAllByRole('radio')).toHaveLength(3)
  })

  it('checks and focuses only the selected day', () => {
    wheel({ selected: 1 })

    const segments = screen.getAllByRole('radio')
    expect(segments[1]).toHaveAttribute('aria-checked', 'true')
    expect(segments[1]).toHaveAttribute('tabindex', '0')
    for (const other of [segments[0], ...segments.slice(2)]) {
      expect(other).toHaveAttribute('aria-checked', 'false')
      expect(other).toHaveAttribute('tabindex', '-1')
    }
  })

  it('selects on click and previews on hover', async () => {
    const props = wheel()
    const third = screen.getAllByRole('radio')[2]

    fireEvent.pointerEnter(third)
    expect(props.onPreview).toHaveBeenLastCalledWith(2)
    fireEvent.pointerLeave(screen.getByRole('radiogroup'))
    expect(props.onPreview).toHaveBeenLastCalledWith(null)
    await userEvent.click(third)
    expect(props.onSelect).toHaveBeenCalledWith(2)
  })

  it('moves the selection with the arrow, Home and End keys', async () => {
    const props = wheel({ selected: 1 })
    screen.getAllByRole('radio')[1].focus()

    await userEvent.keyboard('{ArrowRight}')
    expect(props.onSelect).toHaveBeenLastCalledWith(2)
    await userEvent.keyboard('{End}')
    expect(props.onSelect).toHaveBeenLastCalledWith(6)
    await userEvent.keyboard('{Home}')
    expect(props.onSelect).toHaveBeenLastCalledWith(0)
  })

  it('wraps from the first day back to the last', async () => {
    const props = wheel({ selected: 0 })
    screen.getAllByRole('radio')[0].focus()

    await userEvent.keyboard('{ArrowLeft}')

    expect(props.onSelect).toHaveBeenLastCalledWith(6)
  })

  it('names and marks a day over a hazard threshold', () => {
    const { container } = render(
      <WeekWheel
        days={WEEK}
        selected={0}
        onSelect={vi.fn()}
        onPreview={vi.fn()}
        hazards={new Map([['2026-12-06', { level: 'severe', hazards: ['strong_wind', 'heavy_snow'] }]])}
      />,
    )

    expect(screen.getAllByRole('radio')[2]).toHaveAccessibleName(
      /Severe strong wind, heavy snow$/,
    )
    expect(container.querySelector('circle[fill="#E8730C"]')).not.toBeNull()
  })
})
