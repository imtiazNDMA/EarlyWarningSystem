import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import type { HourlyForecast } from '../../api/client'
import { CloudCeiling } from './CloudCeiling'

const pad = (n: number) => String(n).padStart(2, '0')

function hour(h: number, overrides: Partial<HourlyForecast> = {}): HourlyForecast {
  return {
    time: `2026-12-04T${pad(h)}:00:00`,
    temperature_c: -2 + h / 4,
    precipitation_mm: 0,
    snowfall_cm: 0,
    precipitation_probability_pct: 10,
    weather_code: 3,
    cloud_cover_pct: 80,
    wind_speed_kmh: 8,
    wind_direction_deg: 270,
    wind_gusts_kmh: 18,
    is_day: h >= 7 && h < 17,
    ...overrides,
  }
}

// Drizzle 13–17, snow 19–21, dry otherwise
const DAY = Array.from({ length: 24 }, (_, h) =>
  h >= 13 && h <= 17
    ? hour(h, { weather_code: 53, precipitation_mm: 0.2, precipitation_probability_pct: 85 })
    : h >= 19 && h <= 21
      ? hour(h, { weather_code: 71, precipitation_mm: 0.3, snowfall_cm: 0.7 })
      : hour(h),
)
DAY[14] = { ...DAY[14], temperature_c: 4 }

function chart(overrides: Partial<React.ComponentProps<typeof CloudCeiling>> = {}) {
  const props = { hours: DAY, selected: 14, onSelect: vi.fn(), ...overrides }
  const view = render(<CloudCeiling {...props} />)
  return { ...view, props }
}

describe('CloudCeiling', () => {
  it('hangs a curtain from the ceiling for each wet hour', () => {
    const { container } = chart()

    expect(container.querySelectorAll('[data-curtain="rain"]')).toHaveLength(5)
    expect(container.querySelectorAll('[data-curtain="snow"]')).toHaveLength(3)
  })

  it('reads out the selected hour on one line', () => {
    chart()

    const readout = screen.getByTestId('hour-readout')
    expect(readout).toHaveTextContent('14:00')
    expect(readout).toHaveTextContent('4°')
    expect(readout).toHaveTextContent('Drizzle')
    expect(readout).toHaveTextContent('85%')
    expect(readout).toHaveTextContent('0.2 mm')
  })

  it('gives snow depth for a snowy hour and no amount for a dry one', () => {
    const { rerender, props } = chart({ selected: 20 })
    expect(screen.getByTestId('hour-readout')).toHaveTextContent('0.7 cm')

    rerender(<CloudCeiling {...props} selected={3} />)
    expect(screen.getByTestId('hour-readout')).not.toHaveTextContent('mm')
    expect(screen.getByTestId('hour-readout')).not.toHaveTextContent('cm')
  })

  it('moves through the hours with the keyboard', async () => {
    const { props } = chart()
    screen.getByRole('img', { name: /hourly forecast/i }).focus()

    await userEvent.keyboard('{ArrowRight}')
    expect(props.onSelect).toHaveBeenLastCalledWith(15)
    await userEvent.keyboard('{End}')
    expect(props.onSelect).toHaveBeenLastCalledWith(23)
    await userEvent.keyboard('{Home}')
    expect(props.onSelect).toHaveBeenLastCalledWith(0)
  })

  it('follows the pointer across the hours', () => {
    const { props } = chart()
    const svg = screen.getByRole('img', { name: /hourly forecast/i })
    svg.getBoundingClientRect = () =>
      ({ left: 0, top: 0, width: 344, height: 250, right: 344, bottom: 250 }) as DOMRect

    fireEvent.pointerMove(svg, { clientX: 343, clientY: 100 })

    expect(props.onSelect).toHaveBeenLastCalledWith(23)
  })

  it('draws missing values without NaN', () => {
    const gaps = DAY.map((h, i) => ({
      ...h,
      cloud_cover_pct: null,
      temperature_c: i === 3 ? null : h.temperature_c,
    }))
    const { container } = chart({ hours: gaps, selected: 3 })

    for (const path of Array.from(container.querySelectorAll('path'))) {
      expect(path.getAttribute('d') ?? '').not.toContain('NaN')
    }
    expect(screen.getByTestId('hour-readout')).toHaveTextContent('–')
  })

  it('draws a short day without running past its hours', () => {
    const { container } = chart({ hours: DAY.slice(0, 6), selected: 5 })

    expect(container.querySelectorAll('[data-hour]')).toHaveLength(6)
    expect(screen.getByTestId('hour-readout')).toHaveTextContent('05:00')
  })

  it('fits the temperature line to a warm day instead of flattening it', () => {
    const hot = DAY.map((h, i) => ({ ...h, temperature_c: 30 + (15 * i) / 23 }))
    const { container } = chart({ hours: hot })

    const line = container.querySelector('path[stroke-width="3"]')!.getAttribute('d')!
    const ys = Array.from(line.matchAll(/[ML][\d.]+,([\d.]+)/g), (m) => Number(m[1]))
    expect(Math.max(...ys) - Math.min(...ys)).toBeGreaterThan(60)
  })

  it('lets a vertical swipe on the chart scroll the panel', () => {
    chart()

    const svg = screen.getByRole('img', { name: /hourly forecast/i })
    expect(svg).toHaveClass('touch-pan-y')
    expect(svg).not.toHaveClass('touch-none')
  })
})
