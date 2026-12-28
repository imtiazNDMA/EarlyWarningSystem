import { useState } from 'react'

import type { RequestReport } from '../../api/client'
import { useRequestReport, type TrafficFilter } from './queries'

const WINDOWS = [
  { minutes: 15, label: '15 minutes' },
  { minutes: 60, label: '1 hour' },
  { minutes: 360, label: '6 hours' },
  { minutes: 1440, label: '24 hours' },
]
const METHODS = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE']

// An unknown duration is "unknown", never 0 ms
const p95 = (seconds: number | null | undefined) =>
  seconds === null || seconds === undefined ? 'unknown' : `${Math.round(seconds * 1000)} ms`

function Routes({ data }: { data: RequestReport }) {
  return (
    <>
      <p className="mt-1 text-sm text-ink/70">
        {data.summary} {data.in_flight !== null && data.in_flight !== undefined && `${data.in_flight} in flight now.`}
      </p>
      {data.routes.length > 0 && (
        <div className="mt-2 overflow-x-auto">
          <table aria-label="Requests by route" className="w-full text-left text-sm">
            <thead className="text-ink/60">
              <tr>
                <th className="py-1 pr-3 font-semibold">Route</th>
                <th className="py-1 pr-3 font-semibold">Requests</th>
                <th className="py-1 pr-3 font-semibold">Per second</th>
                <th className="py-1 pr-3 font-semibold">p95</th>
                <th className="py-1 font-semibold">Errors</th>
              </tr>
            </thead>
            <tbody>
              {data.routes.map((row) => (
                <tr key={`${row.method} ${row.route}`} className="border-t border-line/20 align-top">
                  <td className="py-1 pr-3 font-mono text-xs">
                    {row.method} {row.route}
                  </td>
                  <td className="py-1 pr-3">{row.requests}</td>
                  <td className="py-1 pr-3">{row.per_second.toPrecision(2)}</td>
                  <td className="py-1 pr-3">{p95(row.p95_seconds)}</td>
                  <td className="py-1 font-mono text-xs">
                    {row.server_errors} server · {row.timeouts} timeout · {row.cancelled} cancelled ·{' '}
                    {row.client_errors} client
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data.streams.length > 0 && (
        <>
          <h3 className="mt-3 text-sm font-semibold">Streams (timed apart from requests)</h3>
          <ul className="text-sm">
            {data.streams.map((stream) => (
              <li key={stream.route} className="border-t border-line/20 py-1">
                <span className="font-mono text-xs">{stream.route}</span> · {stream.streams} streams ·
                p95 open {p95(stream.p95_seconds)}
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  )
}

/** Inbound API traffic by route, from the private metrics, with bounded filters. */
export function TrafficSection() {
  const [filter, setFilter] = useState<TrafficFilter>({ minutes: 60, method: '', route: '' })
  const [route, setRoute] = useState('')
  const report = useRequestReport(filter)
  return (
    <section aria-label="Traffic" className="plate">
      <h2 className="type-label text-ink/60">Traffic</h2>
      <form
        className="mt-1 flex flex-wrap items-end gap-3 text-sm"
        onSubmit={(event) => {
          event.preventDefault()
          setFilter({ ...filter, route: route.trim() })
        }}
      >
        <label>
          Window{' '}
          <select
            value={filter.minutes}
            onChange={(e) => setFilter({ ...filter, minutes: Number(e.target.value) })}
            className="border border-line/40 bg-paper px-1"
          >
            {WINDOWS.map((w) => (
              <option key={w.minutes} value={w.minutes}>
                {w.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Method{' '}
          <select
            value={filter.method}
            onChange={(e) => setFilter({ ...filter, method: e.target.value })}
            className="border border-line/40 bg-paper px-1"
          >
            <option value="">All</option>
            {METHODS.map((m) => (
              <option key={m}>{m}</option>
            ))}
          </select>
        </label>
        <label>
          Route contains{' '}
          <input
            value={route}
            onChange={(e) => setRoute(e.target.value)}
            maxLength={100}
            pattern="[A-Za-z0-9_\/\{\}.\-]+"
            className="border border-line/40 bg-paper px-1 font-mono"
          />
        </label>
        <button type="submit" className="underline">
          Apply
        </button>
      </form>
      {report.data ? (
        <Routes data={report.data} />
      ) : (
        <p className="mt-1 text-sm">
          {report.isError ? 'The traffic report could not be loaded.' : 'Loading…'}
        </p>
      )}
    </section>
  )
}
