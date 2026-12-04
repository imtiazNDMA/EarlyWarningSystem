import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, type Alert, type DraftDetail } from '../../api/client'

import type { components } from '../../api/schema'

export type ReasonCategory = NonNullable<components['schemas']['Transition']['reason_category']>

/** Drafts awaiting review, oldest first. */
export function useReviewQueue(enabled = true) {
  return useQuery({
    queryKey: ['review', 'queue'],
    queryFn: async (): Promise<Alert[]> => {
      const { data, error } = await api.GET('/api/review/queue', {
        params: { query: { limit: 500 } },
      })
      if (error) throw new Error('The review queue could not be loaded.')
      return data
    },
    enabled,
    refetchInterval: 60 * 1000,
  })
}

/** One draft in full: its review history and what changed since the live alert. */
export function useDraft(alertId: number | null) {
  return useQuery({
    queryKey: ['review', 'draft', alertId],
    queryFn: async (): Promise<DraftDetail> => {
      const { data, error } = await api.GET('/api/review/alerts/{alert_id}', {
        params: { path: { alert_id: alertId! } },
      })
      if (error) throw new Error('The draft could not be loaded.')
      return data
    },
    enabled: alertId !== null,
  })
}

export type Decision =
  | { action: 'approve' }
  | {
      action: 'reject' | 'request_revision'
      reason_category: ReasonCategory
      reason: string
    }

/** A decision that came too late: the draft was decided or replaced meanwhile. */
export class AlreadyDecidedError extends Error {}

/** Record a decision, then refresh the queue and everything public it can change. */
export function useDecide() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async ({ alertId, decision }: { alertId: number; decision: Decision }) => {
      const { error, response } = await api.POST('/api/review/alerts/{alert_id}/transitions', {
        params: { path: { alert_id: alertId } },
        body: decision,
      })
      if (response.status === 409)
        throw new AlreadyDecidedError(
          'This draft was already decided or replaced by a newer one. The queue has been reloaded.',
        )
      if (error) throw new Error('The decision could not be saved. Try again.')
    },
    onSettled: () => {
      for (const queryKey of [['review'], ['alerts'], ['signals']])
        void client.invalidateQueries({ queryKey })
    },
  })
}
