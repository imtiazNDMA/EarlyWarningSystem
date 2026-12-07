import type { LlmReport } from '../../api/client'
import { pkt } from '../../lib/pkt'
import { useLlmReport } from './queries'

const rate = (value: number | null) => (value === null ? 'Unknown' : value.toPrecision(2))
const words = (value: string) => value.replaceAll('_', ' ')
const ms = (value: number | null) => (value === null ? 'unknown' : `${Math.round(value)} ms`)

function Report({ data }: { data: LlmReport }) {
  if (data.status === 'no_samples')
    return <p className="mt-1 text-sm">No model calls in the last {data.window_hours} hours.</p>
  return (
    <>
      <p className="mt-1 text-sm text-ink/70">
        Last {data.window_hours} hours, averaged over the whole window, idle time included.
      </p>
      <dl className="mt-2 grid gap-3 sm:grid-cols-2">
        <div>
          <dt className="type-label text-ink/60">Requests per second</dt>
          <dd className="text-lg font-semibold">{rate(data.attempts_per_second)}</dd>
          <dd className="font-mono text-xs text-ink/70">
            {data.attempts} requests for {data.calls} calls · {data.failed_attempts} failed ·{' '}
            {data.retries} retries · {data.repairs} repairs
          </dd>
        </div>
        <div>
          <dt className="type-label text-ink/60">Known output tokens per second</dt>
          <dd className="text-lg font-semibold">{rate(data.output_tokens_per_second)}</dd>
          <dd className="font-mono text-xs text-ink/70">
            Usage reported for {data.attempts_with_usage} of {data.attempts} requests
          </dd>
        </div>
      </dl>
      <p className="mt-2 font-mono text-xs text-ink/70">
        {data.failed_calls} failed calls · 95th percentile latency {ms(data.p95_latency_ms)} · slot
        wait {ms(data.p95_slot_wait_ms)}
      </p>
      <h3 className="mt-3 text-sm font-semibold">Latest calls</h3>
      <ul className="text-sm">
        {data.recent.map((call) => (
          <li key={call.id} className="border-t border-line/20 py-1">
            <details>
              <summary>
                {words(call.node)} · {call.district_id} · {words(call.outcome)} ·{' '}
                {ms(call.latency_ms)}
              </summary>
              <p className="mt-1 font-mono text-xs text-ink/70">
                {pkt(call.at)} · {call.provider} {call.model} · slot wait {ms(call.slot_wait_ms)} ·{' '}
                <a href={`/monitoring?run=${call.run_id}`} className="underline">
                  Run {call.run_id}
                </a>
              </p>
              <ol className="mt-1 list-decimal pl-5 font-mono text-xs">
                {call.attempts.map((attempt, i) => (
                  <li key={i}>
                    {words(attempt.kind)}: {words(attempt.outcome)}
                    {attempt.status_code !== null && ` (HTTP ${attempt.status_code})`},{' '}
                    {ms(attempt.duration_ms)}, {attempt.completion_tokens ?? 'unknown'} output tokens
                  </li>
                ))}
              </ol>
            </details>
          </li>
        ))}
      </ul>
    </>
  )
}

/** Model traffic: request and token rates kept apart, with each call's requests. */
export function LlmSection() {
  const report = useLlmReport()
  return (
    <section aria-label="Inference" className="plate">
      <h2 className="type-label text-ink/60">Inference</h2>
      {report.data ? (
        <Report data={report.data} />
      ) : (
        <p className="mt-1 text-sm">
          {report.isError ? 'The inference report could not be loaded.' : 'Loading…'}
        </p>
      )}
    </section>
  )
}
