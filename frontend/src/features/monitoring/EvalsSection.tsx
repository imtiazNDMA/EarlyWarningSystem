import { useState } from 'react'

import type { EvalReportSummary } from '../../api/client'
import { pkt } from '../../lib/pkt'
import { useEvalReport, useEvalReports } from './queries'

const words = (value: string) => value.replaceAll('_', ' ')
// A rate with nothing behind it is "Not scored", never 0 %
const percent = (value: number | null) =>
  value === null ? 'Not scored' : `${Math.round(value * 100)} %`

const REASON: Record<string, string> = {
  missed: 'Expected, but screening did not find it',
  unexpected: 'Screening found it, but it was not expected',
  wrong_severity: 'Found at a different severity than expected',
  wording_held: 'The alert wording failed the verifier',
  tool_missing: 'A tool the case needs was never read successfully',
  tool_invalid: 'A tool call was invalid',
  arguments_short: 'The tool was read for too few days to cover the signal',
  out_of_scope_evidence: 'Evidence from another district was read',
  evidence_not_read: 'The snapshot the signal came from was not read',
  no_assessment: 'The analysis ended without an assessment',
  wrongly_dismissed: 'Dismissed a signal the evidence supports',
  unqualified: 'Confirmed with full certainty on evidence that is stale, missing or conflicting',
}

const STAGE_LABEL: Record<string, string> = {
  tool_choice: 'tool choice',
  arguments: 'arguments',
  district_scope: 'district scope',
  evidence_ids: 'evidence ids',
  qualification: 'qualification',
}

function ScreeningScores({ report }: { report: EvalReportSummary }) {
  return (
    <dl className="mt-2 grid gap-3 sm:grid-cols-3">
      <div>
        <dt className="type-label text-ink/60">Hazards found</dt>
        <dd className="text-lg font-semibold">{percent(report.hazard_recall)}</dd>
        <dd className="font-mono text-xs text-ink/70">
          {report.true_positives} of {report.expected_hazards} expected
        </dd>
      </div>
      <div>
        <dt className="type-label text-ink/60">Hazards correct</dt>
        <dd className="text-lg font-semibold">{percent(report.hazard_precision)}</dd>
        <dd className="font-mono text-xs text-ink/70">
          {report.true_positives} of {report.predicted_hazards} predicted
        </dd>
      </div>
      <div>
        <dt className="type-label text-ink/60">Wording grounded</dt>
        <dd className="text-lg font-semibold">{percent(report.groundedness)}</dd>
        <dd className="font-mono text-xs text-ink/70">{report.texts_checked} texts checked</dd>
      </div>
    </dl>
  )
}

function Scores({ report }: { report: EvalReportSummary }) {
  return (
    <>
      <p className="mt-1 text-sm text-ink/80">{report.scope}</p>
      {report.system === 'analyst-behaviour' ? (
        <dl className="mt-2">
          <dt className="type-label text-ink/60">Cases passed</dt>
          <dd className="text-lg font-semibold">
            {report.cases_total - report.cases_failed} of {report.cases_total}
          </dd>
        </dl>
      ) : (
        <ScreeningScores report={report} />
      )}
      <p className="mt-2 font-mono text-xs text-ink/70">
        {report.scenario_set} · {report.scenario_count} scenarios · scenarios{' '}
        {report.scenarios_sha256.slice(0, 8)} · rules {report.rules_sha256.slice(0, 8)} ·{' '}
        {report.prompts_sha256 ? `prompts ${report.prompts_sha256.slice(0, 8)}` : 'no prompts'}
      </p>
    </>
  )
}

function Cases({ id }: { id: number }) {
  const detail = useEvalReport(id)
  if (!detail.data)
    return (
      <p className="mt-2 text-sm">
        {detail.isError ? 'The cases could not be loaded.' : 'Loading…'}
      </p>
    )
  const failed = detail.data.cases.filter((c) => c.verdict === 'fail')
  return (
    <>
      <h3 className="mt-3 text-sm font-semibold">
        Failed cases: {failed.length} of {detail.data.report.cases_total}
      </h3>
      {failed.length === 0 && <p className="text-sm">No case failed.</p>}
      <ul className="text-sm">
        {failed.map((c) => (
          <li key={c.id} className="border-t border-line/20 py-1">
            <details>
              <summary>
                {c.stage
                  ? `${c.scenario_id} · ${STAGE_LABEL[c.stage] ?? c.stage}`
                  : `${c.district_id} · ${c.hazard}`}{' '}
                · {c.reason ? words(c.reason) : 'failed'}
              </summary>
              <p className="mt-1 text-sm">{c.reason ? REASON[c.reason] : ''}</p>
              <p className="mt-1 font-mono text-xs text-ink/70">
                scenario {c.scenario_id} · expected {c.expected_severity ?? 'none'} · predicted{' '}
                {c.predicted_severity ?? 'none'} · wording{' '}
                {c.wording_ok === null ? 'not checked' : c.wording_ok ? 'passed' : 'failed'}
              </p>
              {c.evidence_ids.length > 0 && (
                <p className="mt-1 font-mono text-xs text-ink/70">
                  evidence ids {c.evidence_ids.join(', ')}
                </p>
              )}
            </details>
          </li>
        ))}
      </ul>
    </>
  )
}

/** Imported evaluation reports: what they score, on how much, and which cases failed. */
export function EvalsSection() {
  const reports = useEvalReports()
  const [chosen, setChosen] = useState<number | null>(null)
  const list = reports.data ?? []
  const report = list.find((r) => r.id === chosen) ?? list[0]
  return (
    <section aria-label="Evaluations" className="plate">
      <h2 className="type-label text-ink/60">Evaluations</h2>
      {!reports.data ? (
        <p className="mt-1 text-sm">
          {reports.isError ? 'The evaluation reports could not be loaded.' : 'Loading…'}
        </p>
      ) : !report ? (
        <p className="mt-1 text-sm">
          No evaluation report has been imported. Run <code>python -m ews.evals.store</code> on a
          report file.
        </p>
      ) : (
        <>
          <label className="mt-1 block text-sm">
            Report{' '}
            <select
              value={report.id}
              onChange={(e) => setChosen(Number(e.target.value))}
              className="border border-line/40 bg-paper px-1"
            >
              {list.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.system} · {r.scenario_set} · imported {pkt(r.imported_at)}
                </option>
              ))}
            </select>
          </label>
          <Scores report={report} />
          <Cases id={report.id} />
        </>
      )}
    </section>
  )
}
