import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { DraftDetail } from '../../api/client'
import { fakeApi, renderWithQuery } from '../../test/api'
import { ReviewPage } from './ReviewPage'

const REVIEWER = {
  id: 2,
  username: 'amina',
  role: 'reviewer',
  active: true,
  created_at: '2026-12-01T00:00:00Z',
}

function draft(overrides: Partial<DraftDetail> = {}): DraftDetail {
  return {
    id: 41,
    district_id: 'lahore',
    district_name: 'Lahore',
    province: 'Punjab',
    hazard: 'heavy_rain',
    severity: 'extreme',
    urgency: 'expected',
    certainty: 'likely',
    onset: '2026-10-09',
    expires: '2026-10-10',
    onset_at: '2026-10-08T19:00:00Z',
    expires_at: '2026-10-10T19:00:00Z',
    forecast_issued_at: '2026-10-08T09:00:00Z',
    effective_at: null,
    version: 1,
    threshold_version: 1,
    headline_en: 'Extreme heavy rain alert for Lahore',
    body_en: 'Rainfall is forecast to peak at 160 mm on 9 October.',
    instructions_en: 'Avoid low-lying areas.',
    headline_ur: 'لاہور کے لیے شدید بارش کا انتباہ',
    body_ur: '9 اکتوبر کو 160 ملی میٹر بارش متوقع ہے۔',
    instructions_ur: 'نشیبی علاقوں سے دور رہیں۔',
    generated_by: 'model',
    evidence: [
      {
        snapshot_id: 12,
        metric: 'precipitation_mm',
        unit: 'mm',
        date: '2026-10-09',
        value: 160,
        threshold: 150,
      },
    ],
    status: 'pending_review',
    held_reasons: null,
    issued_at: '2026-10-08T09:00:00Z',
    ended_at: null,
    supersedes_id: 7,
    run_id: 3,
    superseded_by_id: null,
    reviews: [],
    changes: [{ field: 'severity', live: 'severe', draft: 'extreme' }],
    ...overrides,
  }
}

const KASUR = draft({
  id: 42,
  district_id: 'kasur',
  district_name: 'Kasur',
  headline_en: 'Severe heavy rain alert for Kasur',
  severity: 'severe',
  supersedes_id: null,
  changes: [],
  headline_ur: null,
  body_ur: null,
  instructions_ur: null,
})

function reviewing(queue: DraftDetail[], extra: Parameters<typeof fakeApi>[0] = {}) {
  return fakeApi({
    'GET /api/auth/me': { status: 200, body: REVIEWER },
    'GET /api/review/queue': { status: 200, body: queue },
    ...Object.fromEntries(
      queue.map((d) => [`GET /api/review/alerts/${d.id}`, { status: 200, body: d }]),
    ),
    ...extra,
  })
}

afterEach(() => vi.restoreAllMocks())

describe('ReviewPage access', () => {
  it('asks a signed-out visitor to sign in', async () => {
    fakeApi({ 'GET /api/auth/me': { status: 401 } })
    renderWithQuery(<ReviewPage />)

    expect(await screen.findByText('Sign in to review drafts.')).toBeInTheDocument()
    expect(screen.getByLabelText('Username')).toBeInTheDocument()
  })

  it('tells a viewer the page needs the reviewer role', async () => {
    fakeApi({ 'GET /api/auth/me': { status: 200, body: { ...REVIEWER, role: 'viewer' } } })
    renderWithQuery(<ReviewPage />)

    expect(await screen.findByText(/needs the reviewer role/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument()
  })
})

describe('ReviewPage queue', () => {
  it('says when nothing is waiting', async () => {
    reviewing([])
    renderWithQuery(<ReviewPage />)

    expect(await screen.findByText('No drafts are waiting for review.')).toBeInTheDocument()
  })

  it('offers to load the queue again when it fails', async () => {
    fakeApi({
      'GET /api/auth/me': { status: 200, body: REVIEWER },
      'GET /api/review/queue': { status: 500 },
    })
    renderWithQuery(<ReviewPage />)

    expect(await screen.findByRole('alert')).toHaveTextContent('could not be loaded')
    expect(screen.getByRole('button', { name: 'Load the queue again' })).toBeInTheDocument()
  })

  it('lists drafts oldest first and opens the first', async () => {
    reviewing([draft(), KASUR])
    renderWithQuery(<ReviewPage />)

    const list = await screen.findByRole('list', { name: 'Drafts awaiting review' })
    const items = within(list).getAllByRole('button')
    expect(items[0]).toHaveTextContent('Lahore')
    expect(items[1]).toHaveTextContent('Kasur')
    expect(
      await screen.findByRole('heading', { name: 'Extreme heavy rain alert for Lahore' }),
    ).toBeInTheDocument()
  })
})

describe('ReviewPage session', () => {
  it('asks to sign in again when the session has ended', async () => {
    fakeApi({
      'GET /api/auth/me': { status: 200, body: REVIEWER },
      'GET /api/review/queue': { status: 401 },
    })
    renderWithQuery(<ReviewPage />)

    expect(await screen.findByText('Your session has ended. Sign in again.')).toBeInTheDocument()
    expect(screen.getByLabelText('Username')).toBeInTheDocument()
  })
})

describe('ReviewPage draft', () => {
  it('gives the forecast time and the window in Pakistan time', async () => {
    reviewing([draft()])
    renderWithQuery(<ReviewPage />)

    const times = await screen.findByTestId('draft-times')
    expect(times).toHaveTextContent('Forecast issued 8 Oct, 14:00 PKT')
    expect(times).toHaveTextContent('In force 9 Oct, 00:00 PKT to 11 Oct, 00:00 PKT')
    expect(times).toHaveTextContent('Version 1')
  })

  it('says when the draft cannot be loaded', async () => {
    reviewing([draft()], { 'GET /api/review/alerts/41': { status: 500 } })
    renderWithQuery(<ReviewPage />)

    expect(await screen.findByRole('alert')).toHaveTextContent('The draft could not be loaded.')
  })

  it('names severities in words in the queue', async () => {
    reviewing([draft()])
    renderWithQuery(<ReviewPage />)

    const list = await screen.findByRole('list', { name: 'Drafts awaiting review' })
    expect(list).toHaveTextContent('Heavy rain · Extreme')
  })

  it('shows English and Urdu side by side, Urdu right to left', async () => {
    reviewing([draft()])
    renderWithQuery(<ReviewPage />)

    const urdu = await screen.findByTestId('urdu-text')
    expect(urdu).toHaveAttribute('dir', 'rtl')
    expect(urdu).toHaveAttribute('lang', 'ur')
    expect(urdu).toHaveClass('type-urdu')
    expect(urdu).toHaveTextContent('لاہور کے لیے شدید بارش کا انتباہ')
    expect(screen.getByTestId('english-text')).toHaveTextContent('Avoid low-lying areas.')
  })

  it('says a draft without Urdu will be published in English only', async () => {
    reviewing([KASUR])
    renderWithQuery(<ReviewPage />)

    expect(await screen.findByText('Will be published in English only.')).toBeInTheDocument()
  })

  it('shows the evidence, the checks and what changed since the live alert', async () => {
    reviewing([draft()])
    renderWithQuery(<ReviewPage />)

    const evidence = await screen.findByRole('table', { name: 'Evidence' })
    expect(within(evidence).getAllByRole('row')[1]).toHaveTextContent('160 mm')
    expect(within(evidence).getAllByRole('row')[1]).toHaveTextContent('150 mm')
    expect(screen.getByText('Wording checks passed')).toBeInTheDocument()
    expect(screen.getByTestId('changes')).toHaveTextContent('Severity: severe → extreme')
  })

  it('says a new alert replaces nothing', async () => {
    reviewing([KASUR])
    renderWithQuery(<ReviewPage />)

    expect(await screen.findByTestId('changes')).toHaveTextContent(
      'New alert: nothing is live for this hazard.',
    )
  })
})

describe('ReviewPage decisions', () => {
  it('approves the draft', async () => {
    const calls = reviewing([draft()], {
      'POST /api/review/alerts/41/transitions': { status: 200, body: {} },
    })
    renderWithQuery(<ReviewPage />)

    await userEvent.click(await screen.findByRole('button', { name: 'Approve' }))

    expect(calls).toContainEqual({
      route: 'POST /api/review/alerts/41/transitions',
      body: { action: 'approve' },
    })
  })

  it.each([
    ['Reject', 'reject'],
    ['Request revision', 'request_revision'],
  ])('%s needs a reason before it is sent', async (label, action) => {
    const calls = reviewing([draft()], {
      'POST /api/review/alerts/41/transitions': { status: 200, body: {} },
    })
    renderWithQuery(<ReviewPage />)

    await userEvent.click(await screen.findByRole('button', { name: label }))
    const send = screen.getByRole('button', { name: `Send: ${label.toLowerCase()}` })
    expect(send).toBeDisabled()

    await userEvent.selectOptions(screen.getByLabelText('What is wrong'), 'wording')
    await userEvent.type(screen.getByLabelText('Reason'), 'Name the low-lying areas.')
    await userEvent.click(send)

    expect(calls).toContainEqual({
      route: 'POST /api/review/alerts/41/transitions',
      body: { action, reason_category: 'wording', reason: 'Name the low-lying areas.' },
    })
  })

  it('explains a draft someone else already decided, after the queue reloads', async () => {
    let decided = false
    reviewing([draft(), KASUR], {
      // Once decided elsewhere, the draft leaves the queue
      'GET /api/review/queue': () => ({ status: 200, body: decided ? [KASUR] : [draft(), KASUR] }),
      'POST /api/review/alerts/41/transitions': () => {
        decided = true
        return { status: 409, body: { detail: 'x' } }
      },
    })
    renderWithQuery(<ReviewPage />)

    await userEvent.click(await screen.findByRole('button', { name: 'Approve' }))

    expect(
      await screen.findByRole('heading', { name: 'Severe heavy rain alert for Kasur' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent(
      'The Lahore heavy rain draft was already decided or replaced',
    )
  })

  it('moves on to the next draft once a decision is saved', async () => {
    let approved = false
    reviewing([draft(), KASUR], {
      'GET /api/review/queue': () => ({ status: 200, body: approved ? [KASUR] : [draft(), KASUR] }),
      'POST /api/review/alerts/41/transitions': () => {
        approved = true
        return { status: 200, body: {} }
      },
    })
    renderWithQuery(<ReviewPage />)

    await userEvent.click(await screen.findByRole('button', { name: 'Approve' }))

    expect(
      await screen.findByRole('heading', { name: 'Severe heavy rain alert for Kasur' }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('heading', { name: 'Extreme heavy rain alert for Lahore' }),
    ).not.toBeInTheDocument()
  })

  it('locks the other actions while a decision is being sent', async () => {
    reviewing([draft()], {
      // The server has not answered yet
      'POST /api/review/alerts/41/transitions': () => new Promise(() => {}),
    })
    renderWithQuery(<ReviewPage />)
    await userEvent.click(await screen.findByRole('button', { name: 'Reject' }))
    await userEvent.selectOptions(screen.getByLabelText('What is wrong'), 'wording')
    await userEvent.type(screen.getByLabelText('Reason'), 'Too vague.')

    await userEvent.click(screen.getByRole('button', { name: 'Send: reject' }))

    expect(screen.getByRole('button', { name: 'Approve' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Request revision' })).toBeDisabled()
  })
})
