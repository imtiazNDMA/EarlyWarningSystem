import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { fakeApi, renderWithQuery } from '../../test/api'
import { AccountMenu } from './AccountMenu'
import { SignInForm } from './SignInForm'

const REVIEWER = {
  id: 2,
  username: 'amina',
  role: 'reviewer',
  active: true,
  created_at: '2026-12-01T00:00:00Z',
}
const VIEWER = { ...REVIEWER, username: 'bilal', role: 'viewer' }

afterEach(() => vi.restoreAllMocks())

async function signIn(username = 'amina', password = 'a long password') {
  await userEvent.type(screen.getByLabelText('Username'), username)
  await userEvent.type(screen.getByLabelText('Password'), password)
  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
}

describe('AccountMenu for an admin', () => {
  it('links to monitoring, which a reviewer does not see', async () => {
    fakeApi({
      'GET /api/auth/me': { status: 200, body: { ...REVIEWER, role: 'admin' } },
      'GET /api/review/queue': { status: 200, body: [] },
    })
    renderWithQuery(<AccountMenu />)

    expect(await screen.findByRole('link', { name: 'Monitoring' })).toHaveAttribute(
      'href',
      '/monitoring',
    )
  })
})

describe('SignInForm', () => {
  it('signs in and reports it', async () => {
    const calls = fakeApi({ 'POST /api/auth/login': { status: 200, body: REVIEWER } })
    const onSignedIn = vi.fn()
    renderWithQuery(<SignInForm onSignedIn={onSignedIn} />)

    await signIn()

    expect(calls).toContainEqual({
      route: 'POST /api/auth/login',
      body: { username: 'amina', password: 'a long password' },
    })
    expect(onSignedIn).toHaveBeenCalledOnce()
  })

  it('says when the username or password is wrong', async () => {
    fakeApi({ 'POST /api/auth/login': { status: 401 } })
    renderWithQuery(<SignInForm />)

    await signIn()

    expect(await screen.findByRole('alert')).toHaveTextContent('The username or password is wrong.')
  })

  it('says to wait after too many attempts', async () => {
    fakeApi({ 'POST /api/auth/login': { status: 429 } })
    renderWithQuery(<SignInForm />)

    await signIn()

    expect(await screen.findByRole('alert')).toHaveTextContent('Too many attempts')
  })
})

describe('AccountMenu', () => {
  it('offers sign-in when nobody is signed in', async () => {
    fakeApi({ 'GET /api/auth/me': { status: 401 } })
    renderWithQuery(<AccountMenu />)

    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Review queue/ })).not.toBeInTheDocument()
  })

  it('links a reviewer to the queue with its count', async () => {
    fakeApi({
      'GET /api/auth/me': { status: 200, body: REVIEWER },
      'GET /api/review/queue': { status: 200, body: [{ id: 1 }, { id: 2 }] },
    })
    renderWithQuery(<AccountMenu />)

    const link = await screen.findByRole('link', { name: 'Review queue (2)' })
    expect(link).toHaveAttribute('href', '#/review')
    expect(screen.getByText('amina')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Monitoring' })).not.toBeInTheDocument()
  })

  it('shows no review link to a viewer', async () => {
    fakeApi({ 'GET /api/auth/me': { status: 200, body: VIEWER } })
    renderWithQuery(<AccountMenu />)

    expect(await screen.findByText('bilal')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Review queue/ })).not.toBeInTheDocument()
  })

  it('signs out', async () => {
    const calls = fakeApi({
      'GET /api/auth/me': { status: 200, body: VIEWER },
      'POST /api/auth/logout': { status: 204 },
    })
    renderWithQuery(<AccountMenu />)

    await userEvent.click(await screen.findByRole('button', { name: 'Sign out' }))

    expect(calls.map((c) => c.route)).toContain('POST /api/auth/logout')
  })
})
