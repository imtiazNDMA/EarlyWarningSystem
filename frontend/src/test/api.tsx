import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import type { ReactElement } from 'react'
import { vi } from 'vitest'

import { api } from '../api/client'

type Reply = { status: number; body?: unknown }
type Routes = Record<string, Reply | ((body: unknown) => Reply | Promise<Reply>)>

/**
 * Answer the typed API client from a table of "METHOD /path" routes, the way
 * openapi-fetch would: data on success, error otherwise. Returns the calls made.
 */
export function fakeApi(routes: Routes) {
  const calls: { route: string; body: unknown }[] = []
  const handle =
    (method: string) =>
    async (
      path: string,
      init?: { params?: { path?: Record<string, unknown> }; body?: unknown },
    ) => {
      const concrete = Object.entries(init?.params?.path ?? {}).reduce(
        (p, [key, value]) => p.replace(`{${key}}`, String(value)),
        path,
      )
      const route = `${method} ${concrete}`
      calls.push({ route, body: init?.body })
      const found = routes[route]
      const reply = await (typeof found === 'function'
        ? found(init?.body)
        : (found ?? { status: 404, body: { detail: 'Not found' } }))
      const response = new Response(null, { status: reply.status })
      return reply.status < 400
        ? { data: reply.body, response }
        : { error: reply.body ?? { detail: 'error' }, response }
    }
  vi.spyOn(api, 'GET').mockImplementation(handle('GET') as never)
  vi.spyOn(api, 'POST').mockImplementation(handle('POST') as never)
  return calls
}

/** Render inside a fresh query client that never retries. */
export function renderWithQuery(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return { client, ...render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>) }
}
