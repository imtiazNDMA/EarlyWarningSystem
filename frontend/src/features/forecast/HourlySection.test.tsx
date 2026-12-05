import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { api, type HourlyForecast, type HourlyForecastResponse } from '../../api/client'
import { HourlySection } from './HourlySection'

const pad = (n: number) => String(n).padStart(2, '0')

function hour(time: string): HourlyForecast {
  return {
    time,
    temperature_c: Number(time.slice(11, 13)) / 2,
    precipitation_mm: 0,
    snowfall_cm: 0,
    precipitation_probability_pct: 10,
    weather_code: 3,
    cloud_cover_pct: 80,
    wind_speed_kmh: 8,
    wind_direction_deg: 270,
    wind_gusts_kmh: 18,
    is_day: true,
  }
}

const HOURLY: HourlyForecastResponse = {
  district_id: 'skardu',
  source: 'open-meteo-hourly',
  fetched_at: '2026-12-04T05:00:00Z',
  stale: false,
  hours: [4, 5].flatMap((d) =>
    Array.from({ length: 24 }, (_, h) => hour(`2026-12-${pad(d)}T${pad(h)}:00:00`)),
  ),
}

function show(day: string, data?: HourlyForecastResponse) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  if (data) client.setQueryData(['districts', 'skardu', 'forecast', 'hourly'], data)
  const ui = (d: string) => (
    <QueryClientProvider client={client}>
      <HourlySection districtId="skardu" day={d} />
    </QueryClientProvider>
  )
  const view = render(ui(day))
  return { ...view, showDay: (d: string) => view.rerender(ui(d)) }
}

// Before the fixture days, so no day shown is today and each starts at noon
beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date('2026-12-01T06:00:00Z'))
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('HourlySection', () => {
  it('heads the chart with the day', () => {
    show('2026-12-05', HOURLY)

    expect(screen.getByRole('heading', { name: 'Sat 5 Dec, hour by hour' })).toBeInTheDocument()
    expect(screen.getByTestId('hour-readout')).toHaveTextContent('12:00')
  })

  it('says so in one line when the hourly forecast fails', async () => {
    vi.spyOn(api, 'GET').mockResolvedValue({ error: { detail: 'down' } } as never)
    show('2026-12-05')

    expect(await screen.findByText('Hourly forecast unavailable')).toBeInTheDocument()
  })

  it('says so when it has no hours for the day', () => {
    show('2026-12-09', HOURLY)

    expect(screen.getByText('No hourly forecast for this day')).toBeInTheDocument()
  })

  it('starts the new day again when the day changes', async () => {
    const { showDay } = show('2026-12-05', HOURLY)
    screen.getByRole('img', { name: /hourly forecast/i }).focus()
    await userEvent.keyboard('{End}')
    expect(screen.getByTestId('hour-readout')).toHaveTextContent('23:00')

    showDay('2026-12-04')
    showDay('2026-12-05')

    expect(screen.getByTestId('hour-readout')).toHaveTextContent('12:00')
  })

  it('warns when the hourly forecast is an older one', () => {
    show('2026-12-05', { ...HOURLY, stale: true })

    expect(screen.getByRole('status')).toHaveTextContent('The forecast source cannot be reached')
  })

  it('offers the day’s hours as a table', async () => {
    show('2026-12-05', HOURLY)

    await userEvent.click(screen.getByText('Show hours as a table'))

    const table = screen.getByRole('table')
    for (const header of [
      'Time',
      'Conditions',
      '°C',
      'mm',
      'Snow cm',
      'Chance %',
      'Wind km/h',
      'Gusts km/h',
    ]) {
      expect(within(table).getByRole('columnheader', { name: header })).toBeInTheDocument()
    }
    expect(within(table).getAllByRole('row')).toHaveLength(25)
  })
})
