import type { Stage, TimelineEvent } from '../../api/client'
import { pkt } from '../../lib/pkt'
import { useRunTimeline } from './queries'

const STAGE_STATUS = { succeeded: 'Succeeded', failed: 'Failed', incomplete: 'Incomplete' }
const ANALYSIS_FAILURE: Record<string, string> = {
  time_budget: 'Ran out of time',
  step_limit: 'Ran out of model turns',
  model_error: 'Model error',
}

// Steps that ask the model; a call is expected from each of these
const MODEL_STAGES = new Set(['analyse_signals', 'draft_alerts', 'write_urdu'])

const seconds = (ms: number) => `${(ms / 1000).toFixed(1)} s`
const words = (value: unknown) => String(value).replaceAll('_', ' ')

/** One event as a line of text, from the fields staff may see. */
function describe(event: TimelineEvent): string {
  const p = event.payload
  const about = p.district_id ? `${words(p.hazard)} in ${String(p.district_id)}: ` : ''
  const took = typeof p.duration_ms === 'number' ? ` (${p.duration_ms} ms)` : ''
  switch (event.type) {
    case 'step_started':
      return 'Started'
    case 'step_finished':
      return 'Finished'
    case 'step_failed':
      return `Failed: ${String(p.error)}`
    case 'tool_called':
      return `${about}called ${String(p.tool)} ${JSON.stringify(p.arguments ?? {})}`
    case 'tool_result':
      return p.ok
        ? `${about}${String(p.tool)} returned ${String(p.items ?? '?')} item(s)${took}`
        : `${about}${String(p.tool)} failed${took}: ${String(p.error)}`
    case 'analysis_failed':
      return `${about}${ANALYSIS_FAILURE[String(p.reason)] ?? String(p.reason)}${took}`
    case 'analysis_skipped':
      return `Skipped ${String(p.signals)} signal(s): ${String(p.reason)}`
    case 'assessment':
      return `${about}${String(p.decision)} as ${String(p.severity)} by ${String(p.model ?? 'the model')}${took}`
    default:
      return `${about}${words(event.type)} ${JSON.stringify(p)}`
  }
}

function Evidence({ event }: { event: TimelineEvent }) {
  const evidence = event.evidence
  if (!evidence) return null
  return (
    <p data-testid="evidence" className="mt-0.5 pl-4 font-mono text-xs text-ink/70">
      {evidence.empty && <span className="mr-2 font-semibold text-ink">No evidence returned</span>}
      {evidence.snapshots.map((ref) => (
        <span key={ref.snapshot_id} className="mr-3">
          Snapshot {ref.snapshot_id} ·{' '}
          {ref.fetched_at === null || ref.fetched_at === undefined
            ? 'not stored'
            : `${ref.stale ? 'stale' : 'fresh'}, fetched ${pkt(ref.fetched_at)}`}
        </span>
      ))}
    </p>
  )
}

function EventLine({ event }: { event: TimelineEvent }) {
  return (
    <li className="border-t border-line/15 py-1 text-sm">
      <span className="mr-2 font-mono text-xs text-ink/50">#{event.seq}</span>
      {describe(event)}
      <Evidence event={event} />
    </li>
  )
}

/** A stage's model calls by district, with each attempt; never prompts or replies. */
function ModelCalls({ stage }: { stage: Stage }) {
  const { calls, unrecorded_districts: unrecorded } = stage
  if (!MODEL_STAGES.has(stage.name) && calls.length === 0) return null
  const districts = [...new Set(calls.map((call) => call.district_id))]
  return (
    <div className="mt-2">
      <h4 className="text-xs font-semibold text-ink/70">Model calls</h4>
      {calls.length === 0 && unrecorded.length === 0 && (
        <p className="text-sm">No model call was made in this step.</p>
      )}
      {unrecorded.length > 0 && (
        <p role="status" className="border-l-2 border-ink pl-2 text-sm font-semibold">
          Telemetry missing: the log shows a model reply for {unrecorded.join(', ')}, but no call
          was stored.
        </p>
      )}
      {districts.map((district) => (
        <div key={district} className="mt-1">
          <p className="text-sm font-semibold">{district}</p>
          <ul>
            {calls
              .filter((call) => call.district_id === district)
              .map((call) => (
                <li key={call.id} className="border-t border-line/15 py-1 text-sm">
                  Call {call.id} · {words(call.outcome)} · {call.latency_ms} ms · {call.model}
                  <ul className="pl-4 font-mono text-xs text-ink/70">
                    {call.attempts.map((attempt) => (
                      <li key={attempt.id}>
                        attempt {attempt.id} · {words(attempt.kind)} · {words(attempt.outcome)} ·{' '}
                        {attempt.duration_ms} ms
                        {attempt.completion_tokens !== null &&
                          ` · ${attempt.completion_tokens} output tokens`}
                      </li>
                    ))}
                  </ul>
                </li>
              ))}
          </ul>
        </div>
      ))}
    </div>
  )
}

/** Staff view of one run: each stage of the cycle down to its tool calls. */
export function RunTimelineView({ runId }: { runId: number }) {
  const timeline = useRunTimeline(runId)

  if (timeline.isPending)
    return (
      <p role="status" className="text-sm text-ink/70">
        Loading run {runId}…
      </p>
    )
  if (timeline.isError)
    return (
      <p role="alert" className="plate text-sm">
        The timeline for run {runId} could not be loaded.
      </p>
    )

  const { run, stages, events, missing_seqs, complete } = timeline.data
  return (
    <section aria-label={`Run ${run.id} timeline`} className="plate">
      <h2 className="text-lg font-semibold">
        Run {run.id} · {run.status} · started {pkt(run.started_at)}
      </h2>
      {!complete && (
        <p role="status" className="mt-2 border-l-2 border-ink pl-2 text-sm font-semibold">
          The log is incomplete
          {missing_seqs.length > 0
            ? `: events ${missing_seqs.join(', ')} are missing.`
            : ': a step or the run never logged its end.'}
        </p>
      )}
      <ol className="mt-3 space-y-3">
        {stages.map((stage) => (
          <li key={`${stage.name}${stage.started_at}`}>
            <section
              aria-label={`Stage ${words(stage.name)}`}
              className={`border-l-4 pl-3 ${stage.status === 'succeeded' ? 'border-l-signal' : 'border-l-ink'}`}
            >
              <h3 className="text-sm font-semibold">
                {words(stage.name)} · {STAGE_STATUS[stage.status]}
                {stage.duration_ms !== null &&
                  stage.duration_ms !== undefined &&
                  ` · ${seconds(stage.duration_ms)}`}
              </h3>
              <ul>
                {stage.events.map((event) => (
                  <EventLine key={event.seq} event={event} />
                ))}
              </ul>
              <ModelCalls stage={stage} />
            </section>
          </li>
        ))}
      </ol>
      {events.length > 0 && (
        <>
          <h3 className="mt-3 text-sm font-semibold">Run events</h3>
          <ul>
            {events.map((event) => (
              <EventLine key={event.seq} event={event} />
            ))}
          </ul>
        </>
      )}
    </section>
  )
}
