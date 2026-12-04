import { useQuery } from '@tanstack/react-query'

import { api, type MonitoringOverview } from '../../api/client'
import { ApiError } from '../review/queries'

/** The staff overview, refreshed every 30 seconds while the page is open. */
export function useMonitoringOverview(enabled: boolean) {
  return useQuery({
    queryKey: ['monitoring', 'overview'],
    queryFn: async (): Promise<MonitoringOverview> => {
      const { data, response } = await api.GET('/api/monitoring/overview')
      if (!data) throw new ApiError('The monitoring overview could not be loaded.', response.status)
      return data
    },
    enabled,
    refetchInterval: 30 * 1000,
  })
}
