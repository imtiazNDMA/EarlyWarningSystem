import type { MonitoringOverview, Panel } from "../../api/client";
import { pkt } from "../../lib/pkt";
import { SignInForm } from "../auth/SignInForm";
import { canMonitor, useMe } from "../auth/queries";
import { signedOut } from "../review/queries";
import { LlmSection } from "./LlmSection";
import { ProvidersSection } from "./ProvidersSection";
import { useMonitoringOverview } from "./queries";
import { RunTimelineView } from "./RunTimelineView";

// Words carry the state; yellow, orange and red stay reserved for alert severity
const STATUS_LABEL: Record<Panel["status"], string> = {
  ok: "OK",
  failing: "Failing",
  stale: "Overdue",
  no_samples: "No data yet",
  unavailable: "Unavailable",
};

function PanelCard({
  title,
  panel,
  children,
}: {
  title: string;
  panel: Panel;
  children?: React.ReactNode;
}) {
  const ok = panel.status === "ok";
  return (
    <section
      aria-label={title}
      className={`plate border-l-4 ${ok ? "border-l-signal" : "border-l-ink"}`}
    >
      <h2 className="type-label text-ink/60">{title}</h2>
      <p
        className={`mt-1 text-lg ${ok ? "font-semibold" : "font-bold"} text-ink`}
      >
        {ok ? "✓ " : "! "}
        {STATUS_LABEL[panel.status]}
      </p>
      <p className="mt-1 text-sm text-ink/80">{panel.summary}</p>
      {children}
    </section>
  );
}

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

function Overview({
  data,
  runId,
}: {
  data: MonitoringOverview;
  runId: number | null;
}) {
  const { schedule, cycles } = data;
  return (
    <>
      <p className="mb-4 font-mono text-xs text-ink/60">
        Checked {pkt(data.checked_at)}
      </p>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <PanelCard title="API" panel={data.api} />
        <PanelCard title="Database" panel={data.database} />
        <PanelCard title="Model" panel={data.model} />
        <PanelCard title="Schedule" panel={schedule}>
          {"next_run_at" in schedule && schedule.next_run_at && (
            <p className="mt-1 font-mono text-xs text-ink/70">
              Next cycle {pkt(schedule.next_run_at)}
            </p>
          )}
        </PanelCard>
      </div>
      <div className="mt-3">
        <PanelCard title="Cycles" panel={cycles}>
          {"recent" in cycles && (
            <>
              <p className="mt-1 font-mono text-xs text-ink/70">
                {plural(cycles.failures_last_24h, "failure")} in the last 24
                hours
                {cycles.last_success_at &&
                  ` · last success ${pkt(cycles.last_success_at)}`}
              </p>
              {cycles.recent.length > 0 && (
                <div className="mt-3 overflow-x-auto">
                  <table
                    aria-label="Recent cycles"
                    className="w-full text-left text-sm"
                  >
                    <thead className="text-ink/60">
                      <tr>
                        <th className="py-1 pr-3 font-semibold">Cycle</th>
                        <th className="py-1 pr-3 font-semibold">Started</th>
                        <th className="py-1 pr-3 font-semibold">Outcome</th>
                        <th className="py-1 font-semibold">Result</th>
                      </tr>
                    </thead>
                    <tbody>
                      {cycles.recent.map((run) => (
                        <tr
                          key={run.id}
                          className="border-t border-line/20 align-top"
                        >
                          <td className="py-1 pr-3">
                            <a
                              href={`/monitoring?run=${run.id}`}
                              className="underline"
                            >
                              Run {run.id}
                            </a>{" "}
                            · {run.trigger}
                          </td>
                          <td className="py-1 pr-3 font-mono text-xs">
                            {pkt(run.started_at)}
                          </td>
                          <td className="py-1 pr-3">{run.status}</td>
                          <td className="py-1">
                            {run.status === "failed"
                              ? run.error
                              : `${plural(run.district_count, "district")}, ${plural(run.signal_count, "signal")}`}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}
        </PanelCard>
      </div>
      <div className="mt-3">
        <LlmSection />
      </div>
      <div className="mt-3">
        <ProvidersSection />
      </div>
      {runId !== null && (
        <div className="mt-3">
          <RunTimelineView runId={runId} />
        </div>
      )}
    </>
  );
}

/** The run named by `?run=` in the address, so a drill-down survives a reload. */
function runInAddress(): number | null {
  const run = Number(new URLSearchParams(window.location.search).get("run"));
  return Number.isInteger(run) && run > 0 ? run : null;
}

/** Staff monitoring at /monitoring: what can run, and how the last cycles went. */
export function MonitoringPage() {
  const me = useMe();
  const admin = canMonitor(me.data);
  const overview = useMonitoringOverview(admin);

  return (
    <main className="min-h-dvh bg-wash/40 p-4 text-ink md:p-6">
      <header className="mb-4 flex items-baseline gap-4">
        <a href="/" className="text-sm text-ink/70 underline hover:text-ink">
          ← Back to the map
        </a>
        <h1 className="type-display text-2xl">Monitoring</h1>
      </header>

      {me.isPending ? null : !me.data ? (
        <div className="plate max-w-sm">
          <p className="mb-3 text-sm">Sign in to see monitoring.</p>
          <SignInForm />
        </div>
      ) : !admin ? (
        <p className="plate max-w-md text-sm">
          This page needs the admin role.
        </p>
      ) : signedOut(overview.error) ? (
        <div className="plate max-w-sm">
          <p className="mb-3 text-sm">Your session has ended. Sign in again.</p>
          <SignInForm />
        </div>
      ) : overview.isPending ? (
        <p role="status" className="text-sm text-ink/70">
          Loading the overview…
        </p>
      ) : overview.isError ? (
        <div role="alert" className="plate max-w-md">
          <p className="text-sm">
            The monitoring overview could not be loaded.
          </p>
          <button
            type="button"
            onClick={() => overview.refetch()}
            className="mt-2 rounded-sm bg-signal px-3 py-1.5 text-sm font-semibold text-white hover:bg-ink"
          >
            Load again
          </button>
        </div>
      ) : (
        <Overview data={overview.data} runId={runInAddress()} />
      )}
    </main>
  );
}
