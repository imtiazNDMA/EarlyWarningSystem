import type { Change, DraftDetail } from '../../api/client'
import { AlertTimes } from '../alerts/AlertTimes'
import { LEVEL_COLOURS, LEVEL_LABELS, hazardLabel } from '../signals/signals'

const FIELD_LABEL: Record<Change['field'], string> = {
  severity: 'Severity',
  onset: 'Starts',
  expires: 'Ends',
}

const DATE = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short' })
const day = (iso: string) => DATE.format(new Date(`${iso}T00:00:00`))

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="mt-5">
      <h3 className="type-label mb-2 text-ink/60">{title}</h3>
      {children}
    </section>
  )
}

/** Everything a reviewer needs to decide one draft. */
export function DraftView({ draft }: { draft: DraftDetail }) {
  const urdu = draft.headline_ur && draft.body_ur && draft.instructions_ur

  return (
    <article>
      <p className="type-label text-signal">
        {draft.district_name} · {draft.province}
      </p>
      <div className="mt-2 flex flex-wrap items-center gap-2 text-sm text-ink">
        <span
          className="rounded-[2px] px-1.5 text-xs font-bold"
          style={{ background: LEVEL_COLOURS[draft.severity] }}
        >
          {LEVEL_LABELS[draft.severity]}
        </span>
        <span className="font-semibold">{hazardLabel(draft.hazard)}</span>
        <span>
          {day(draft.onset)} – {day(draft.expires)}
        </span>
        <span className="text-ink/60">
          {draft.urgency}, {draft.certainty} · written by{' '}
          {draft.generated_by === 'model' ? 'the drafting model' : 'rules'}
        </span>
      </div>

      <div className="mt-2">
        <AlertTimes alert={draft} testId="draft-times" />
      </div>

      <Section title="Replaces the live alert">
        <div data-testid="changes" className="text-sm text-ink">
          {draft.supersedes_id === null ? (
            <p>New alert: nothing is live for this hazard.</p>
          ) : draft.changes.length === 0 ? (
            <p>Same severity and dates as the live alert.</p>
          ) : (
            <ul className="space-y-0.5">
              {draft.changes.map((c) => (
                <li key={c.field}>
                  {FIELD_LABEL[c.field]}: {c.live} → <strong>{c.draft}</strong>
                </li>
              ))}
            </ul>
          )}
        </div>
      </Section>

      <div className="mt-5 grid gap-4 lg:grid-cols-2">
        <div
          data-testid="english-text"
          lang="en"
          className="rounded-md border border-line/30 bg-white p-3"
        >
          <h2 className="type-display text-xl leading-tight text-ink">{draft.headline_en}</h2>
          <p className="mt-2 text-base text-ink">{draft.body_en}</p>
          <p className="mt-2 text-base font-semibold text-ink">{draft.instructions_en}</p>
        </div>
        {urdu ? (
          <div
            data-testid="urdu-text"
            dir="rtl"
            lang="ur"
            className="type-urdu rounded-md border border-line/30 bg-white p-3 text-ink"
          >
            <p className="text-2xl/[inherit] font-semibold">{draft.headline_ur}</p>
            <p className="text-lg/[inherit]">{draft.body_ur}</p>
            <p className="text-lg/[inherit] font-semibold">{draft.instructions_ur}</p>
          </div>
        ) : (
          <p className="rounded-md border border-dashed border-line/50 p-3 text-sm text-ink/70">
            Will be published in English only.
          </p>
        )}
      </div>

      <Section title="Evidence">
        <div className="overflow-x-auto">
          <table aria-label="Evidence" className="w-full text-left font-mono text-xs">
            <thead>
              <tr className="text-ink/60">
                <th className="py-1 font-sans font-semibold">Day</th>
                <th className="py-1 font-sans font-semibold">Measure</th>
                <th className="py-1 text-right font-sans font-semibold">Forecast</th>
                <th className="py-1 text-right font-sans font-semibold">Threshold</th>
              </tr>
            </thead>
            <tbody>
              {draft.evidence.map((e) => (
                <tr key={`${e.date}${e.metric}`} className="border-t border-line/20">
                  <td className="py-1 font-sans">{day(e.date)}</td>
                  <td className="py-1 font-sans">{e.metric.replaceAll('_', ' ')}</td>
                  <td className="py-1 text-right">
                    {e.value} {e.unit}
                  </td>
                  <td className="py-1 text-right">
                    {e.threshold} {e.unit}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>

      <Section title="Checks">
        {draft.held_reasons?.length ? (
          <ul className="list-disc pl-5 text-sm text-ink">
            {draft.held_reasons.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-ink">Wording checks passed</p>
        )}
      </Section>
    </article>
  )
}
