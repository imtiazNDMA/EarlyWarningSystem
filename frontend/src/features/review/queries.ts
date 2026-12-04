import { useQuery } from '@tanstack/react-query'

import { api, type Alert } from '../../api/client'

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
