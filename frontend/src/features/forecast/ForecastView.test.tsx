import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import type { DailyForecast, Forecast, Signal } from '../../api/client'
import { ForecastView } from './ForecastView'

function day(date: string, overrides: Partial<DailyForecast> = {}): DailyForecast {
  return {
    date,
    temperature_max_c: 32,
    temperature_min_c: 23.1,
    precipitation_mm: 0,
    precipitation_probability_pct: 10,
    wind_speed_max_kmh: 9.9,
    wind_gusts_max_kmh: 22.3,
    weather_code: 0,
    snowfall_cm: 0,
    uv_index_max: 6.2,
    ...overrides,
  }
}

function forecast(days: DailyForecast[], overrides: Partial<Forecast> = {}): Forecast {
  return {
    district_id: 'lahore',
    source: 'open-meteo-forecast',
    fetched_at: '2026-10-08T09:00:00Z',
    stale: false,
    days,
    ...overrides,
  }
}

const WEEK = ['04', '05', '06', '07', '08', '09', '10'].map((d) => day(`2026-12-${d}`))

function snowSignal(daysOver: string[]): Signal {
  return {
    district_id: 'lahore',
    hazard: 'heavy_snow',
    level: 'moderate',
    onset: daysOver[0],
    expires: daysOver[0],
    metric: 'snowfall_cm',
    unit: 'cm',
    peak_value: 14.2,
    peak_date: daysOver[0],
    threshold: 10,
    days_over: daysOver,
    snapshot_id: 1,
  }
}

const segment = (name: RegExp) => screen.getByRole('radio', { name })

describe('ForecastView', () => {
  it('reads out the first day until another is pointed at', () => {
    render(
      <ForecastView
        forecast={forecast([
          day('2026-10-08'),
          day('2026-10-09', {
            temperature_max_c: 28,
            temperature_min_c: 22.3,
            precipitation_mm: 12.4,
            precipitation_probability_pct: 80,
            snowfall_cm: 1.5,
            wind_gusts_max_kmh: 64,
            weather_code: 63,
          }),
        ])}
      />,
    )

    const readout = screen.getByTestId('forecast-readout')
    expect(readout).toHaveTextContent('32° / 23°')
    expect(readout).toHaveTextContent('High / low')
    expect(readout).toHaveTextContent('10%')
    expect(readout).toHaveTextContent('Chance')
    expect(readout).toHaveTextContent('Gusts km/h')
    expect(readout).not.toHaveTextContent('cm snow')

    fireEvent.pointerEnter(segment(/^Fri 9 Oct/))

    expect(readout).toHaveTextContent('28° / 22°')
    expect(readout).toHaveTextContent('12.4')
    expect(readout).toHaveTextContent('1.5 cm snow')
    expect(readout).toHaveTextContent('80%')
    expect(readout).toHaveTextContent('64')
    // Rain and snow are never added together
    expect(readout).not.toHaveTextContent('13.9')

    fireEvent.pointerLeave(screen.getByRole('radiogroup'))

    expect(readout).toHaveTextContent('32° / 23°')
  })

  it('selects the map’s day and reports a new choice', async () => {
    const onSelectDay = vi.fn()
    render(
      <ForecastView forecast={forecast(WEEK)} selectedDay="2026-12-05" onSelectDay={onSelectDay} />,
    )

    expect(segment(/^Sat 5 Dec/)).toHaveAttribute('aria-checked', 'true')

    await userEvent.click(segment(/^Mon 7 Dec/))

    expect(onSelectDay).toHaveBeenCalledWith('2026-12-07')
  })

  it('shows the first day when the map’s day is not in the forecast', () => {
    render(<ForecastView forecast={forecast(WEEK)} selectedDay="2026-11-30" />)

    expect(segment(/^Fri 4 Dec/)).toHaveAttribute('aria-checked', 'true')
  })

  it('keeps its own selection when nothing outside manages it', async () => {
    render(<ForecastView forecast={forecast(WEEK)} />)

    await userEvent.click(segment(/^Sun 6 Dec/))

    expect(segment(/^Sun 6 Dec/)).toHaveAttribute('aria-checked', 'true')
  })

  it('names the hazards over a threshold on the day', () => {
    render(
      <ForecastView
        forecast={forecast(WEEK)}
        selectedDay="2026-12-05"
        signals={[snowSignal(['2026-12-05']), snowSignal(['2026-12-20'])]}
      />,
    )

    expect(screen.getByText('Moderate heavy snow')).toBeInTheDocument()
    expect(segment(/^Fri 4 Dec/)).not.toHaveAccessibleName(/Moderate/)
  })

  it('offers the same values as a table', async () => {
    render(
      <ForecastView
        forecast={forecast([
          day('2026-10-08'),
          day('2026-10-09', { precipitation_mm: 12.4, snowfall_cm: 2, weather_code: 3 }),
        ])}
      />,
    )

    await userEvent.click(screen.getByText('Show as a table'))

    const table = screen.getByRole('table')
    for (const header of ['Conditions', 'Snow cm', 'Chance %', 'Gusts km/h']) {
      expect(within(table).getByRole('columnheader', { name: header })).toBeInTheDocument()
    }
    const rows = within(table).getAllByRole('row')
    expect(rows).toHaveLength(3)
    expect(rows[2]).toHaveTextContent('Fri 9 Oct')
    expect(rows[2]).toHaveTextContent('Overcast')
    expect(rows[2]).toHaveTextContent('32')
    expect(rows[2]).toHaveTextContent('23')
    expect(rows[2]).toHaveTextContent('12.4')
    expect(rows[2]).toHaveTextContent('2.0')
  })

  it('shows a dash for a missing value', async () => {
    render(
      <ForecastView
        forecast={forecast([
          day('2026-10-08', {
            precipitation_mm: null,
            temperature_max_c: null,
            temperature_min_c: null,
          }),
        ])}
      />,
    )

    const readout = screen.getByTestId('forecast-readout')
    expect(readout).toHaveTextContent('– / –')
    expect(readout).toHaveTextContent('–mm')
    await userEvent.click(screen.getByText('Show as a table'))
    expect(within(screen.getByRole('table')).getAllByRole('row')[1]).toHaveTextContent('–')
  })

  it('warns when the forecast is an older one', () => {
    render(
      <ForecastView
        forecast={forecast([day('2026-10-08')], {
          stale: true,
          fetched_at: '2026-10-07T04:30:00Z',
        })}
      />,
    )

    expect(screen.getByRole('status')).toHaveTextContent(
      'The forecast source cannot be reached. This forecast was fetched on',
    )
  })

  it('credits Open-Meteo beside the figures and keeps the fetch time in the table', async () => {
    render(<ForecastView forecast={forecast([day('2026-10-08')])} />)

    expect(screen.getByRole('link', { name: 'Open-Meteo.com' })).toHaveAttribute(
      'href',
      'https://open-meteo.com/',
    )
    expect(screen.getByText(/Open-Meteo forecast, fetched/)).not.toBeVisible()
    await userEvent.click(screen.getByText('Show as a table'))
    expect(screen.getByText(/Open-Meteo forecast, fetched/)).toBeVisible()
  })

  it('shows what it is given under the day, above the footer', () => {
    render(
      <ForecastView forecast={forecast([day('2026-10-08')])}>
        <p>Hour by hour here</p>
      </ForecastView>,
    )

    expect(screen.getByText('Hour by hour here')).toBeInTheDocument()
  })
})
