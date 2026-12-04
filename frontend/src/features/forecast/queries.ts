import { useQuery } from '@tanstack/react-query'

import { api, type HourlyForecastResponse } from '../../api/client'

/** A district's hourly forecast, fetched by the backend when first asked for. */
export function useHourlyForecast(districtId: string) {
  return useQuery({
    queryKey: ['districts', districtId, 'forecast', 'hourly'],
    queryFn: async (): Promise<HourlyForecastResponse> => {
      const { data, error } = await api.GET('/api/districts/{district_id}/forecast/hourly', {
        params: { path: { district_id: districtId } },
      })
      if (error) throw new Error('The hourly forecast could not be loaded.')
      return data
    },
    // The backend refreshes its own copy; no need to ask again for a while
    staleTime: 5 * 60 * 1000,
    retry: false,
  })
}
