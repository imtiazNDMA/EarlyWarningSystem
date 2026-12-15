import createClient from 'openapi-fetch'

import type { components, paths } from './schema'

/** Typed client for the backend; paths and payloads come from its OpenAPI schema. */
export const api = createClient<paths>({ baseUrl: '' })

export type District = components['schemas']['DistrictOut']
export type BoundaryProperties = components['schemas']['BoundaryProperties']
export type BoundaryCollection = components['schemas']['BoundaryCollection']
export type Forecast = components['schemas']['ForecastOut']
export type DailyForecast = components['schemas']['DailyForecast']
export type HourlyForecastResponse = components['schemas']['HourlyForecastOut']
export type HourlyForecast = components['schemas']['HourlyForecast']
export type Signal = components['schemas']['SignalOut']
export type Run = components['schemas']['RunOut']
export type Schedule = components['schemas']['ScheduleOut']
export type RunEvent = components['schemas']['RunEventOut']
export type CurrentSignals = components['schemas']['CurrentSignals']
export type Alert = components['schemas']['AlertOut']
export type AlertDetail = components['schemas']['AlertDetail']
export type Evidence = components['schemas']['EvidenceOut']
export type AirQuality = components['schemas']['AirQualityOut']
export type User = components['schemas']['UserOut']
export type DraftDetail = components['schemas']['DraftDetail']
export type MonitoringOverview = components['schemas']['MonitoringOverview']
export type LlmReport = components['schemas']['LLMReport']
export type ProviderReport = components['schemas']['ProviderReport']
export type EvalReportSummary = components['schemas']['EvalReportSummary']
export type EvalReportDetail = components['schemas']['EvalReportDetail']
export type Panel = components['schemas']['Panel']
export type RunTimeline = components['schemas']['RunTimeline']
export type RequestReport = components['schemas']['RequestReport']
export type Stage = components['schemas']['Stage']
export type TimelineEvent = components['schemas']['TimelineEvent']
export type Change = components['schemas']['Change']
export type Transition = components['schemas']['Transition']
export type ReasonCategory = NonNullable<Transition['reason_category']>
