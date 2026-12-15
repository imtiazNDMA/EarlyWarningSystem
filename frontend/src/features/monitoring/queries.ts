import { useQuery } from '@tanstack/react-query'

import {
  api,
  type EvalReportDetail,
  type EvalReportSummary,
  type LlmReport,
  type MonitoringOverview,
  type RequestReport,
  type ProviderReport,
  type RunTimeline,
} from '../../api/client'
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

/** One run's private timeline: stages, tool outcomes and cited evidence. */
export function useRunTimeline(runId: number) {
  return useQuery({
    queryKey: ['monitoring', 'timeline', runId],
    queryFn: async (): Promise<RunTimeline> => {
      const { data, response } = await api.GET('/api/monitoring/runs/{run_id}/timeline', {
        params: { path: { run_id: runId } },
      })
      if (!data) throw new ApiError('The run timeline could not be loaded.', response.status)
      return data
    },
  })
}

/** Model calls and their requests over the last day. */
export function useLlmReport() {
  return useQuery({
    queryKey: ['monitoring', 'llm'],
    queryFn: async (): Promise<LlmReport> => {
      const { data, response } = await api.GET('/api/monitoring/llm')
      if (!data) throw new ApiError('The inference report could not be loaded.', response.status)
      return data
    },
    refetchInterval: 60 * 1000,
  })
}

/** Source request attempts, retries and quota use over the last day. */
export function useProviderReport() {
  return useQuery({
    queryKey: ['monitoring', 'providers'],
    queryFn: async (): Promise<ProviderReport> => {
      const { data, response } = await api.GET('/api/monitoring/providers')
      if (!data) throw new ApiError('The source report could not be loaded.', response.status)
      return data
    },
    refetchInterval: 60 * 1000,
  })
}

/** Imported evaluation reports, newest first. */
export function useEvalReports() {
  return useQuery({
    queryKey: ['monitoring', 'evals'],
    queryFn: async (): Promise<EvalReportSummary[]> => {
      const { data, response } = await api.GET('/api/monitoring/evals')
      if (!data) throw new ApiError('The evaluation reports could not be loaded.', response.status)
      return data
    },
  })
}

/** One evaluation report with its case verdicts. */
export function useEvalReport(id: number) {
  return useQuery({
    queryKey: ['monitoring', 'evals', id],
    queryFn: async (): Promise<EvalReportDetail> => {
      const { data, response } = await api.GET('/api/monitoring/evals/{report_id}', {
        params: { path: { report_id: id } },
      })
      if (!data) throw new ApiError('The evaluation report could not be loaded.', response.status)
      return data
    },
  })
}

export type TrafficFilter = { minutes: number; method: string; route: string }

/** Inbound API traffic by route over a bounded window, refreshed every minute. */
export function useRequestReport(filter: TrafficFilter) {
  return useQuery({
    queryKey: ['monitoring', 'requests', filter],
    queryFn: async (): Promise<RequestReport> => {
      const { data, response } = await api.GET('/api/monitoring/requests', {
        params: {
          query: {
            window_minutes: filter.minutes,
            ...(filter.method ? { method: filter.method as 'GET' } : {}),
            ...(filter.route ? { route: filter.route } : {}),
          },
        },
      })
      if (!data) throw new ApiError('The traffic report could not be loaded.', response.status)
      return data
    },
    refetchInterval: 60 * 1000,
  })
}
