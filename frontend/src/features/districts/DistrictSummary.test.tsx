import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { Alert, AirQuality } from '../../api/client'
import { DistrictSummary } from './DistrictSummary'

const AIR: AirQuality = {
  district_id: 'lahore',
  date: '2026-10-08',
  pm2_5_mean_ug_m3: 5.71,
  fetched_at: '2026-10-08T09:00:00Z',
}

const ALERT = {
  id: 1,
  district_id: 'lahore',
  district_name: 'Lahore',
  province: 'Punjab',
  hazard: 'heavy_rain',
  severity: 'severe',
  urgency: 'expected',
  certainty: 'likely',
  onset: '2026-10-09',
  expires: '2026-10-10',
  onset_at: '2026-10-08T19:00:00Z',
  expires_at: '2026-10-10T19:00:00Z',
  forecast_issued_at: '2026-10-08T09:00:00Z',
  effective_at: null,
  version: 1,
  headline_en: 'Severe heavy rain alert for Lahore',
  body_en: 'Heavy rain peaks at 120 mm on 9 October.',
  instructions_en: 'Avoid low-lying areas.',
  headline_ur: null,
  body_ur: null,
  instructions_ur: null,
  generated_by: 'rules',
  evidence: [],
  status: 'active',
  held_reasons: null,
  issued_at: '2026-10-08T09:00:00Z',
  ended_at: null,
  supersedes_id: null,
  run_id: 7,
} as Alert

describe('DistrictSummary', () => {
  it('says None when the district has no active alerts', () => {
    render(<DistrictSummary alerts={[]} airQuality={AIR} />)

    expect(screen.getByTestId('alerts-tile')).toHaveTextContent('None')
    expect(screen.queryByText('Severe heavy rain alert for Lahore')).not.toBeInTheDocument()
  })

  it('says insufficient data, not None, when a hazard could not be assessed', () => {
    render(<DistrictSummary alerts={[]} airQuality={AIR} insufficient={['heavy_rain']} />)

    expect(screen.getByTestId('alerts-tile')).toHaveTextContent('Insufficient data')
    expect(screen.getByTestId('alerts-tile')).not.toHaveTextContent('None')
    expect(screen.getByRole('status')).toHaveTextContent('heavy rain')
  })

  it('keeps the warning beside an active alert', () => {
    render(<DistrictSummary alerts={[ALERT]} airQuality={AIR} insufficient={['strong_wind']} />)

    expect(screen.getByRole('status')).toHaveTextContent('strong wind')
  })

  it('waits for the data check before saying None', () => {
    render(<DistrictSummary alerts={[]} airQuality={AIR} insufficient={null} />)

    expect(screen.getByTestId('alerts-tile')).toHaveTextContent('…')
  })

  it('lists the alerts at full width instead of the tile', () => {
    render(<DistrictSummary alerts={[ALERT]} airQuality={AIR} />)

    expect(screen.getByText('Severe heavy rain alert for Lahore')).toBeInTheDocument()
    expect(screen.queryByTestId('alerts-tile')).not.toBeInTheDocument()
  })

  it('shows a waiting mark while alerts load', () => {
    render(<DistrictSummary alerts={undefined} airQuality={AIR} />)

    expect(screen.getByTestId('alerts-tile')).toHaveTextContent('…')
  })

  it('shows PM2.5 with its unit and credits the sources', () => {
    render(<DistrictSummary alerts={[]} airQuality={AIR} />)

    expect(screen.getByTestId('air-tile')).toHaveTextContent('5.7')
    expect(screen.getByTestId('air-tile')).toHaveTextContent('µg/m³')
    expect(screen.getByRole('link', { name: 'Open-Meteo.com' })).toHaveAttribute(
      'href',
      'https://open-meteo.com/',
    )
    expect(screen.getByRole('link', { name: 'Copernicus' })).toHaveAttribute(
      'href',
      'https://atmosphere.copernicus.eu/',
    )
  })

  it('shows a dash and no credit without a value', () => {
    render(<DistrictSummary alerts={[]} airQuality={undefined} />)

    expect(screen.getByTestId('air-tile')).toHaveTextContent('—')
    expect(screen.queryByRole('link', { name: 'Open-Meteo.com' })).not.toBeInTheDocument()
  })

  it('says the alerts are unavailable when they fail to load', () => {
    render(<DistrictSummary alerts={undefined} alertsFailed airQuality={AIR} />)

    expect(screen.getByTestId('alerts-tile')).toHaveTextContent('Unavailable')
    expect(screen.getByTestId('alerts-tile')).not.toHaveTextContent('…')
  })
})
