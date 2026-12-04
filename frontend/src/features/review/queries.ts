import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, type Alert, type DraftDetail, type Transition } from '../../api/client'

export const REVIEW = ['review'] as const

/** A failed request, with the status the server answered. */
export class ApiError extends Error {
  readonly status: number

  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

/** The session ended or was never there: signing in again is the way out. */
export const signedOut = (error: unknown) => error instanceof ApiError && error.status === 401

/** Drafts awaiting review, oldest first. */
export function useReviewQueue(enabled = true) {
  return useQuery({
    queryKey: [...REVIEW, 'queue'],
    queryFn: async (): Promise<Alert[]> => {
      const { data, response } = await api.GET('/api/review/queue', {
        params: { query: { limit: 500 } },
      })
      if (!data) throw new ApiError('The review queue could not be loaded.', response.status)
      return data
    },
    enabled,
    refetchInterval: 60 * 1000,
  })
}

/** One draft in full: its review history and what changed since the live alert. */
export function useDraft(alertId: number | null) {
  return useQuery({
    queryKey: [...REVIEW, 'draft', alertId],
    queryFn: async (): Promise<DraftDetail> => {
      const { data, response } = await api.GET('/api/review/alerts/{alert_id}', {
        params: { path: { alert_id: alertId! } },
      })
      if (!data) throw new ApiError('The draft could not be loaded.', response.status)
      return data
    },
    enabled: alertId !== null,
  })
}

/**
 * Record a decision. The queue, and everything public a decision can change,
 * is reloaded before the mutation settles, so the decided draft is gone by then.
 */
export function useDecide() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async ({ alertId, decision }: { alertId: number; decision: Transition }) => {
      const { error, response } = await api.POST('/api/review/alerts/{alert_id}/transitions', {
        params: { path: { alert_id: alertId } },
        body: decision,
      })
      if (!error) return
      const message =
        response.status === 409
          ? 'already decided or replaced by a newer draft'
          : response.status === 401
            ? 'Your session has ended. Sign in again.'
            : 'The decision could not be saved. Try again.'
      throw new ApiError(message, response.status)
    },
    onSettled: () =>
      Promise.all(
        [REVIEW, ['alerts'], ['signals']].map((queryKey) =>
          client.invalidateQueries({ queryKey: [...queryKey] }),
        ),
      ),
  })
}
