import type { ProviderReport } from "../../api/client";
import { pkt } from "../../lib/pkt";
import { useProviderReport } from "./queries";

const words = (value: string) => value.replaceAll("_", " ");
const number = (value: number | null) =>
  value === null ? "Unavailable" : value.toLocaleString();

function Report({ data }: { data: ProviderReport }) {
  if (data.status === "no_samples")
    return (
      <p className="mt-1 text-sm">
        No source requests in the last {data.window_hours} hours.
      </p>
    );
  return (
    <>
      <p className="mt-1 text-sm text-ink/70">
        Last {data.window_hours} hours. Weighted calls are our estimate; the
        provider reports no count of its own.
      </p>
      <dl className="mt-2 grid gap-3 sm:grid-cols-2">
        <div>
          <dt className="type-label text-ink/60">Attempts</dt>
          <dd className="text-lg font-semibold">{data.attempts}</dd>
          <dd className="font-mono text-xs text-ink/70">
            {data.operations} requests · {data.retries} retries ·{" "}
            {data.failed_attempts} failed ({data.network_errors} network,{" "}
            {data.rate_limited} rate limited, {data.server_errors} server)
          </dd>
        </div>
        <div>
          <dt className="type-label text-ink/60">Weighted calls</dt>
          <dd className="text-lg font-semibold">
            {number(data.estimated_weighted_calls)} estimated
          </dd>
          <dd className="font-mono text-xs text-ink/70">
            Confirmed: {number(data.confirmed_weighted_calls)}
          </dd>
        </div>
        <div>
          <dt className="type-label text-ink/60">Response bytes per second</dt>
          <dd className="text-lg font-semibold">
            {data.bytes_per_second === null
              ? "Unknown"
              : data.bytes_per_second.toPrecision(2)}
          </dd>
          <dd className="font-mono text-xs text-ink/70">
            Size recorded for {data.attempts_with_bytes} of {data.attempts}{" "}
            attempts
          </dd>
        </div>
      </dl>
      <h3 className="mt-3 text-sm font-semibold">Quota (estimated)</h3>
      <ul className="font-mono text-xs text-ink/70">
        {data.quota.windows.map((window) => (
          <li key={window.name}>
            {window.name}: {window.used.toLocaleString()} of{" "}
            {window.limit.toLocaleString()} · {window.level}
          </li>
        ))}
        <li>
          projected month end:{" "}
          {Math.round(data.quota.projected_month_end).toLocaleString()}
        </li>
      </ul>
      <h3 className="mt-3 text-sm font-semibold">Latest attempts</h3>
      <ul className="text-sm">
        {data.recent.map((attempt) => (
          <li key={attempt.id} className="border-t border-line/20 py-1">
            <details>
              <summary>
                {attempt.source} · attempt {attempt.attempt} ·{" "}
                {words(attempt.outcome)}
                {attempt.status_code !== null &&
                  ` (HTTP ${attempt.status_code})`}{" "}
                · {attempt.latency_ms} ms
              </summary>
              <p className="mt-1 font-mono text-xs text-ink/70">
                {pkt(attempt.at)} · {attempt.caller} · {attempt.location_count}{" "}
                locations · {attempt.weighted_calls_estimate} estimated calls ·{" "}
                {attempt.response_bytes === null
                  ? "size unknown"
                  : `${attempt.response_bytes} bytes`}
                {attempt.error && ` · ${attempt.error}`}
                {attempt.run_id !== null && (
                  <>
                    {" · "}
                    <a
                      href={`/monitoring?run=${attempt.run_id}`}
                      className="underline"
                    >
                      Run {attempt.run_id}
                    </a>
                  </>
                )}
              </p>
            </details>
          </li>
        ))}
      </ul>
    </>
  );
}

/** Source traffic: attempts apart from requests, estimated apart from confirmed use. */
export function ProvidersSection() {
  const report = useProviderReport();
  return (
    <section aria-label="Sources" className="plate">
      <h2 className="type-label text-ink/60">Sources</h2>
      {report.data ? (
        <Report data={report.data} />
      ) : (
        <p className="mt-1 text-sm">
          {report.isError
            ? "The source report could not be loaded."
            : "Loading…"}
        </p>
      )}
    </section>
  );
}
