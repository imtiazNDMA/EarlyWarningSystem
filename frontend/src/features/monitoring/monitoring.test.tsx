import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { MonitoringOverview } from '../../api/client'
import { fakeApi, renderWithQuery } from '../../test/api'
import { MonitoringPage } from './MonitoringPage'

const ADMIN = {
  id: 1,
  username: 'root',
  role: 'admin',
  active: true,
  created_at: '2026-12-01T00:00:00Z',
}

const RUN = {
  id: 7,
  trigger: 'scheduled',
  status: 'succeeded' as const,
  started_at: '2026-12-04T09:00:00Z',
  finished_at: '2026-12-04T09:02:00Z',
  district_count: 160,
  signal_count: 3,
  error: null,
}

function overview(overrides: Partial<MonitoringOverview> = {}): MonitoringOverview {
  return {
    checked_at: '2026-12-04T09:30:00Z',
    api: { status: 'ok', summary: 'Answering.' },
    database: { status: 'ok', summary: 'reachable' },
    model: { status: 'unavailable', summary: 'lm_studio: unreachable' },
    schedule: {
      status: 'ok',
      summary: 'A cycle every 60 minutes.',
      interval_minutes: 60,
      next_run_at: '2026-12-04T10:00:00Z',
      overdue: false,
    },
    cycles: {
      status: 'ok',
      summary: 'The latest cycle succeeded.',
      last_run: RUN,
      last_success_at: RUN.finished_at,
      failures_last_24h: 0,
      recent: [RUN],
    },
    ...overrides,
  }
}

const NO_CALLS = {
  status: 'no_samples',
  checked_at: '2026-12-04T09:30:00Z',
  window_hours: 24,
  recent: [],
}

function asAdmin(
  reply: { status: number; body?: unknown },
  llm: { status: number; body?: unknown } = { status: 200, body: NO_CALLS },
) {
  fakeApi({
    'GET /api/monitoring/llm': llm,
    'GET /api/auth/me': { status: 200, body: ADMIN },
    'GET /api/monitoring/overview': reply,
  })
}

afterEach(() => vi.restoreAllMocks())

describe('MonitoringPage access', () => {
  it('asks a signed-out visitor to sign in', async () => {
    fakeApi({ 'GET /api/auth/me': { status: 401 } })
    renderWithQuery(<MonitoringPage />)

    expect(await screen.findByText('Sign in to see monitoring.')).toBeInTheDocument()
    expect(screen.getByLabelText('Username')).toBeInTheDocument()
  })

  it('tells a reviewer the page needs the admin role', async () => {
    fakeApi({ 'GET /api/auth/me': { status: 200, body: { ...ADMIN, role: 'reviewer' } } })
    renderWithQuery(<MonitoringPage />)

    expect(await screen.findByText(/needs the admin role/)).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Cycles' })).not.toBeInTheDocument()
  })

  it('asks to sign in again when the session has ended', async () => {
    asAdmin({ status: 401 })
    renderWithQuery(<MonitoringPage />)

    expect(await screen.findByText('Your session has ended. Sign in again.')).toBeInTheDocument()
  })
})

describe('MonitoringPage overview', () => {
  it('shows an unavailable model beside healthy cycle results', async () => {
    asAdmin({ status: 200, body: overview() })
    renderWithQuery(<MonitoringPage />)

    const model = await screen.findByRole('region', { name: 'Model' })
    expect(model).toHaveTextContent('Unavailable')
    expect(model).toHaveTextContent('lm_studio: unreachable')
    const cycles = screen.getByRole('region', { name: 'Cycles' })
    expect(cycles).toHaveTextContent('OK')
    expect(cycles).toHaveTextContent('The latest cycle succeeded.')
    const runs = within(cycles).getByRole('table', { name: 'Recent cycles' })
    expect(runs).toHaveTextContent('Run 7')
    expect(runs).toHaveTextContent('3 signals')
    expect(within(runs).getByRole('link', { name: 'Run 7' })).toHaveAttribute(
      'href',
      '/monitoring?run=7',
    )
    expect(screen.getByRole('region', { name: 'Database' })).toHaveTextContent('OK')
  })

  it('gives times in Pakistan time', async () => {
    asAdmin({ status: 200, body: overview() })
    renderWithQuery(<MonitoringPage />)

    const schedule = await screen.findByRole('region', { name: 'Schedule' })
    expect(schedule).toHaveTextContent('Next cycle 4 Dec, 15:00 PKT')
  })

  it('names a failing cycle and its error', async () => {
    const failed = { ...RUN, id: 8, status: 'failed' as const, error: 'Open-Meteo answered 503' }
    asAdmin({
      status: 200,
      body: overview({
        cycles: {
          status: 'failing',
          summary: 'Open-Meteo answered 503',
          last_run: failed,
          last_success_at: RUN.finished_at,
          failures_last_24h: 1,
          recent: [failed, RUN],
        },
      }),
    })
    renderWithQuery(<MonitoringPage />)

    const cycles = await screen.findByRole('region', { name: 'Cycles' })
    expect(cycles).toHaveTextContent('Failing')
    expect(cycles).toHaveTextContent('Open-Meteo answered 503')
    expect(cycles).toHaveTextContent('1 failure in the last 24 hours')
  })

  it('offers to load the overview again when it fails', async () => {
    let failing = true
    fakeApi({
      'GET /api/auth/me': { status: 200, body: ADMIN },
      'GET /api/monitoring/overview': () =>
        failing ? { status: 500 } : { status: 200, body: overview() },
    })
    renderWithQuery(<MonitoringPage />)

    expect(await screen.findByRole('alert')).toHaveTextContent('could not be loaded')
    failing = false
    await userEvent.click(screen.getByRole('button', { name: 'Load again' }))

    expect(await screen.findByRole('region', { name: 'Cycles' })).toBeInTheDocument()
  })
})

describe('MonitoringPage inference', () => {
  it('keeps request and token rates apart and says what usage is missing', async () => {
    const attempt = { kind: 'first', status_code: 200, duration_ms: 900, prompt_tokens: null }
    asAdmin(
      { status: 200, body: overview() },
      {
        status: 200,
        body: {
          ...NO_CALLS,
          status: 'ok',
          calls: 1,
          failed_calls: 0,
          attempts: 2,
          failed_attempts: 0,
          retries: 0,
          repairs: 1,
          attempts_with_usage: 1,
          output_tokens: 20,
          attempts_per_second: 0.5,
          output_tokens_per_second: 4.2,
          p95_latency_ms: 1800,
          p95_slot_wait_ms: null,
          recent: [
            {
              id: 1,
              at: '2026-12-04T09:00:00Z',
              run_id: 7,
              node: 'write_urdu',
              district_id: 'lahore',
              provider: 'lm_studio',
              model: 'qwen',
              outcome: 'ok',
              latency_ms: 1800,
              slot_wait_ms: 0,
              attempts: [
                { ...attempt, outcome: 'ok', completion_tokens: null },
                { ...attempt, kind: 'repair', outcome: 'ok', completion_tokens: 20 },
              ],
            },
          ],
        },
      },
    )
    renderWithQuery(<MonitoringPage />)

    const section = await screen.findByRole('region', { name: 'Inference' })
    expect(await within(section).findByText('0.50')).toBeInTheDocument()
    expect(within(section).getByText('4.2')).toBeInTheDocument()
    expect(within(section).getByText('Usage reported for 1 of 2 requests')).toBeInTheDocument()
    expect(within(section).getByText(/unknown output tokens/)).toBeInTheDocument()
  })
})

describe('MonitoringPage sources', () => {
  it('labels estimated use apart from confirmed and unknown sizes as unknown', async () => {
    fakeApi({
      'GET /api/monitoring/llm': { status: 200, body: NO_CALLS },
      'GET /api/auth/me': { status: 200, body: ADMIN },
      'GET /api/monitoring/overview': { status: 200, body: overview() },
      'GET /api/monitoring/providers': {
        status: 200,
        body: {
          status: 'ok',
          checked_at: '2026-12-04T09:30:00Z',
          window_hours: 24,
          attempts: 3,
          operations: 1,
          retries: 2,
          failed_attempts: 2,
          network_errors: 1,
          rate_limited: 1,
          server_errors: 0,
          estimated_weighted_calls: 150,
          confirmed_weighted_calls: null,
          attempts_with_bytes: 1,
          response_bytes: 1000,
          bytes_per_second: 0.012,
          quota: {
            level: 'ok',
            projected_month_end: 4500,
            windows: [{ name: 'hour', used: 150, limit: 5000, level: 'ok' }],
          },
          recent: [
            {
              id: 1,
              at: '2026-12-04T09:00:00Z',
              source: 'open-meteo-forecast',
              endpoint: 'https://weather.test',
              caller: 'worker',
              run_id: 7,
              attempt: 2,
              location_count: 50,
              outcome: 'http_error',
              status_code: 429,
              latency_ms: 80,
              response_bytes: null,
              weighted_calls_estimate: 50,
              error: null,
            },
          ],
        },
      },
    })
    renderWithQuery(<MonitoringPage />)

    const section = await screen.findByRole('region', { name: 'Sources' })
    expect(await within(section).findByText('150 estimated')).toBeInTheDocument()
    expect(within(section).getByText('Confirmed: Unavailable')).toBeInTheDocument()
    expect(within(section).getByText('Size recorded for 1 of 3 attempts')).toBeInTheDocument()
    expect(within(section).getByText(/attempt 2 · http error \(HTTP 429\)/)).toBeInTheDocument()
    expect(within(section).getByText(/hour: 150 of 5,000/)).toBeInTheDocument()
  })
})

describe('MonitoringPage evaluations', () => {
  const report = {
    id: 3,
    system: 'rules-only',
    scope: 'Scores the screening rules. It says nothing about a language model.',
    scenario_set: 'rules-baseline-v1',
    scenarios_sha256: 'a'.repeat(64),
    rules_sha256: 'b'.repeat(64),
    prompts_sha256: null,
    imported_at: '2026-12-15T09:00:00Z',
    scenario_count: 14,
    district_count: 14,
    expected_hazards: 14,
    predicted_hazards: 13,
    true_positives: 13,
    texts_checked: 0,
    urdu_texts_checked: 0,
    hazard_precision: 1,
    hazard_recall: 0.93,
    severity_accuracy: 1,
    groundedness: null,
    hold_rate: null,
    urdu_glossary_compliance: null,
    urdu_equivalence: null,
    cases_total: 14,
    cases_failed: 1,
  }
  const failedCase = {
    id: 9,
    scenario_id: 'heat-1',
    district_id: 'lahore',
    hazard: 'heat',
    verdict: 'fail' as const,
    reason: 'missed' as const,
    expected_severity: 'orange',
    predicted_severity: null,
    wording_ok: null,
    stage: null,
    evidence_ids: [],
  }
  const passedCase = {
    ...failedCase,
    id: 10,
    district_id: 'quetta',
    verdict: 'pass' as const,
    reason: null,
  }

  it('shows scope, denominators, missing scores and a failed case', async () => {
    fakeApi({
      'GET /api/monitoring/llm': { status: 200, body: NO_CALLS },
      'GET /api/auth/me': { status: 200, body: ADMIN },
      'GET /api/monitoring/overview': { status: 200, body: overview() },
      'GET /api/monitoring/evals': { status: 200, body: [report] },
      'GET /api/monitoring/evals/3': {
        status: 200,
        body: { report, cases: [failedCase, passedCase] },
      },
    })
    renderWithQuery(<MonitoringPage />)

    const section = await screen.findByRole('region', { name: 'Evaluations' })
    expect(
      await within(section).findByText(/says nothing about a language model/),
    ).toBeInTheDocument()
    expect(within(section).getByText('13 of 14 expected')).toBeInTheDocument()
    expect(within(section).getByText('Not scored')).toBeInTheDocument()
    expect(await within(section).findByText('Failed cases: 1 of 14')).toBeInTheDocument()
    expect(within(section).queryByText(/quetta/)).not.toBeInTheDocument()
    await userEvent.click(within(section).getByText(/lahore · heat · missed/))
    expect(within(section).getByText(/expected orange · predicted none/)).toBeInTheDocument()
  })

  it('says so when no report has been imported', async () => {
    fakeApi({
      'GET /api/monitoring/llm': { status: 200, body: NO_CALLS },
      'GET /api/auth/me': { status: 200, body: ADMIN },
      'GET /api/monitoring/overview': { status: 200, body: overview() },
      'GET /api/monitoring/evals': { status: 200, body: [] },
    })
    renderWithQuery(<MonitoringPage />)

    const section = await screen.findByRole('region', { name: 'Evaluations' })
    expect(
      await within(section).findByText(/No evaluation report has been imported/),
    ).toBeInTheDocument()
  })
})

describe('MonitoringPage analyst behaviour evaluations', () => {
  it('shows the failing stage, reason and evidence ids of a case', async () => {
    const report = {
      id: 4,
      system: 'analyst-behaviour',
      scope: 'Replays scripted analyst turns. It is not a live model.',
      scenario_set: 'analyst-behaviour-v1',
      scenarios_sha256: 'a'.repeat(64),
      rules_sha256: 'b'.repeat(64),
      prompts_sha256: null,
      imported_at: '2026-12-15T09:00:00Z',
      scenario_count: 15,
      district_count: 1,
      expected_hazards: 0,
      predicted_hazards: 0,
      true_positives: 0,
      texts_checked: 0,
      urdu_texts_checked: 0,
      hazard_precision: null,
      hazard_recall: null,
      severity_accuracy: null,
      groundedness: null,
      hold_rate: null,
      urdu_glossary_compliance: null,
      urdu_equivalence: null,
      cases_total: 15,
      cases_failed: 1,
    }
    const leak = {
      id: 30,
      scenario_id: 'regress-reads-another-districts-forecast',
      district_id: 'lahore',
      hazard: 'heavy_rain',
      verdict: 'fail' as const,
      reason: 'out_of_scope_evidence' as const,
      expected_severity: 'severe',
      predicted_severity: 'severe',
      wording_ok: null,
      stage: 'district_scope',
      evidence_ids: [6],
    }
    fakeApi({
      'GET /api/monitoring/llm': { status: 200, body: NO_CALLS },
      'GET /api/auth/me': { status: 200, body: ADMIN },
      'GET /api/monitoring/overview': { status: 200, body: overview() },
      'GET /api/monitoring/evals': { status: 200, body: [report] },
      'GET /api/monitoring/evals/4': { status: 200, body: { report, cases: [leak] } },
    })
    renderWithQuery(<MonitoringPage />)

    const section = await screen.findByRole('region', { name: 'Evaluations' })
    expect(await within(section).findByText('14 of 15')).toBeInTheDocument()
    expect(within(section).queryByText('Hazards found')).not.toBeInTheDocument()
    await userEvent.click(
      await within(section).findByText(/regress-reads-another-districts-forecast · district scope/),
    )
    expect(within(section).getByText('Evidence from another district was read')).toBeInTheDocument()
    expect(within(section).getByText('evidence ids 6')).toBeInTheDocument()
  })
})

describe('MonitoringPage traffic', () => {
  const base = {
    checked_at: '2026-12-15T09:00:00Z',
    window_minutes: 60,
    in_flight: 2,
  }
  const show = async (body: unknown) => {
    fakeApi({
      'GET /api/monitoring/llm': { status: 200, body: NO_CALLS },
      'GET /api/auth/me': { status: 200, body: ADMIN },
      'GET /api/monitoring/overview': { status: 200, body: overview() },
      'GET /api/monitoring/requests': { status: 200, body },
    })
    renderWithQuery(<MonitoringPage />)
    return within(await screen.findByRole('region', { name: 'Traffic' }))
  }

  it('shows requests, rate, p95 and error kinds by route, with streams apart', async () => {
    const view = await show({
      ...base,
      status: 'ok',
      summary: 'Last 60 minutes, from Prometheus.',
      routes: [
        {
          route: '/api/alerts',
          method: 'GET',
          requests: 100,
          per_second: 0.0278,
          success: 90,
          client_errors: 0,
          server_errors: 6,
          timeouts: 3,
          cancelled: 1,
          p95_seconds: 0.42,
        },
        {
          route: '/api/districts',
          method: 'GET',
          requests: 20,
          per_second: 0.0056,
          success: 20,
          client_errors: 0,
          server_errors: 0,
          timeouts: 0,
          cancelled: 0,
          p95_seconds: null,
        },
      ],
      streams: [{ route: '/api/runs/{run_id}/events', streams: 4, p95_seconds: 120 }],
    })

    const table = await view.findByRole('table', { name: 'Requests by route' })
    expect(within(table).getByText('GET /api/alerts')).toBeInTheDocument()
    expect(within(table).getByText('420 ms')).toBeInTheDocument()
    expect(within(table).getByText('6 server · 3 timeout · 1 cancelled · 0 client')).toBeInTheDocument()
    // No measured duration is unknown, not 0 ms
    expect(within(table).getByText('unknown')).toBeInTheDocument()
    expect(view.getByText(/2 in flight now/)).toBeInTheDocument()
    expect(view.getByText(/4 streams/)).toBeInTheDocument()
    expect(view.getByText(/p95 open 120000 ms/)).toBeInTheDocument()
  })

  it('has a route pattern the browser can compile', async () => {
    const view = await show({ ...base, status: 'no_samples', summary: 'None.' })
    const pattern = view.getByRole('textbox', { name: 'Route contains' }).getAttribute('pattern')
    // Browsers compile `pattern` with the v flag and silently ignore an invalid one
    const regex = new RegExp(`^(?:${pattern})$`, 'v')
    expect(regex.test('/api/runs/{run_id}/events')).toBe(true)
    expect(regex.test('a b')).toBe(false)
  })

  it('says why when the report is unavailable', async () => {
    const view = await show({
      ...base,
      in_flight: null,
      status: 'unavailable',
      summary: 'Prometheus is not configured.',
      routes: [],
      streams: [],
    })

    expect(await view.findByText(/Prometheus is not configured/)).toBeInTheDocument()
    expect(view.queryByRole('table')).not.toBeInTheDocument()
  })
})
