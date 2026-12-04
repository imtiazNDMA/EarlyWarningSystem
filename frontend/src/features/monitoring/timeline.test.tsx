import { screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { RunTimeline } from '../../api/client'
import { fakeApi, renderWithQuery } from '../../test/api'
import { RunTimelineView } from './RunTimelineView'

const RUN = {
  id: 7,
  trigger: 'scheduled',
  status: 'failed' as const,
  started_at: '2026-12-04T09:00:00Z',
  finished_at: '2026-12-04T09:02:00Z',
  district_count: 155,
  signal_count: 3,
  error: 'RuntimeError',
}
const AT = '2026-12-04T09:01:00Z'
const SUBJECT = { district_id: 'lahore', hazard: 'heavy_rain' }

function timeline(overrides: Partial<RunTimeline> = {}): RunTimeline {
  return {
    run: RUN,
    stages: [
      {
        name: 'fetch_forecasts',
        status: 'succeeded',
        started_at: AT,
        duration_ms: 812,
        events: [
          {
            seq: 2,
            at: AT,
            type: 'step_started',
            payload: { step: 'fetch_forecasts' },
            evidence: null,
          },
        ],
      },
      {
        name: 'analyse',
        status: 'failed',
        started_at: AT,
        duration_ms: 61200,
        events: [
          {
            seq: 3,
            at: AT,
            type: 'tool_called',
            payload: {
              ...SUBJECT,
              tool: 'get_forecast',
              arguments: { days: 'many', api_key: '[redacted]' },
            },
            evidence: null,
          },
          {
            seq: 4,
            at: AT,
            type: 'tool_result',
            payload: {
              ...SUBJECT,
              tool: 'get_forecast',
              ok: false,
              error: 'Invalid arguments: days',
              duration_ms: 3,
            },
            evidence: null,
          },
          {
            seq: 5,
            at: AT,
            type: 'tool_result',
            payload: { ...SUBJECT, tool: 'get_forecast', ok: true, items: 1, duration_ms: 2 },
            evidence: {
              empty: false,
              snapshots: [
                { snapshot_id: 41, fetched_at: '2026-12-03T00:00:00Z', stale: true },
                { snapshot_id: 99, fetched_at: null, stale: null },
              ],
            },
          },
          {
            seq: 6,
            at: AT,
            type: 'tool_result',
            payload: { ...SUBJECT, tool: 'get_forecast', ok: true, items: 0, duration_ms: 1 },
            evidence: { empty: true, snapshots: [] },
          },
          {
            seq: 7,
            at: AT,
            type: 'analysis_failed',
            payload: { ...SUBJECT, reason: 'time_budget', duration_ms: 60000 },
            evidence: null,
          },
        ],
      },
    ],
    events: [
      { seq: 1, at: AT, type: 'run_started', payload: { trigger: 'scheduled' }, evidence: null },
    ],
    missing_seqs: [],
    complete: true,
    ...overrides,
  }
}

afterEach(() => vi.restoreAllMocks())

describe('RunTimelineView', () => {
  it('lists the stages with their outcome and duration', async () => {
    fakeApi({ 'GET /api/monitoring/runs/7/timeline': { status: 200, body: timeline() } })
    renderWithQuery(<RunTimelineView runId={7} />)

    const fetch = await screen.findByRole('region', { name: 'Stage fetch forecasts' })
    expect(fetch).toHaveTextContent('Succeeded')
    expect(fetch).toHaveTextContent('0.8 s')
    const analyse = screen.getByRole('region', { name: 'Stage analyse' })
    expect(analyse).toHaveTextContent('Failed')
    expect(analyse).toHaveTextContent('61.2 s')
  })

  it('shows a failed tool call with its arguments and error', async () => {
    fakeApi({ 'GET /api/monitoring/runs/7/timeline': { status: 200, body: timeline() } })
    renderWithQuery(<RunTimelineView runId={7} />)

    const analyse = await screen.findByRole('region', { name: 'Stage analyse' })
    expect(analyse).toHaveTextContent('"days":"many"')
    expect(analyse).toHaveTextContent('"api_key":"[redacted]"')
    expect(analyse).toHaveTextContent('Invalid arguments: days')
    expect(analyse).toHaveTextContent('Ran out of time')
  })

  it('marks stale, unknown and empty evidence', async () => {
    fakeApi({ 'GET /api/monitoring/runs/7/timeline': { status: 200, body: timeline() } })
    renderWithQuery(<RunTimelineView runId={7} />)

    const analyse = await screen.findByRole('region', { name: 'Stage analyse' })
    const evidence = within(analyse).getAllByTestId('evidence')
    expect(evidence[0]).toHaveTextContent('Snapshot 41 · stale')
    expect(evidence[0]).toHaveTextContent('Snapshot 99 · not stored')
    expect(evidence[1]).toHaveTextContent('No evidence returned')
  })

  it('warns when the log is incomplete', async () => {
    fakeApi({
      'GET /api/monitoring/runs/7/timeline': {
        status: 200,
        body: timeline({ complete: false, missing_seqs: [8, 9] }),
      },
    })
    renderWithQuery(<RunTimelineView runId={7} />)

    expect(
      await screen.findByText('The log is incomplete: events 8, 9 are missing.'),
    ).toBeInTheDocument()
  })

  it('says when the timeline cannot be loaded', async () => {
    fakeApi({ 'GET /api/monitoring/runs/7/timeline': { status: 404 } })
    renderWithQuery(<RunTimelineView runId={7} />)

    expect(await screen.findByRole('alert')).toHaveTextContent('could not be loaded')
  })
})
