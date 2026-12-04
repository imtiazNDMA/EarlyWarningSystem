import { useState } from 'react'

import { SignInForm } from '../auth/SignInForm'
import { canReview, useMe } from '../auth/queries'
import { LEVEL_LABELS, hazardLabel } from '../signals/signals'
import { DecisionForm } from './DecisionForm'
import { DraftView } from './DraftView'
import { signedOut, useDraft, useReviewQueue } from './queries'

const ISSUED = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric',
  month: 'short',
  hour: '2-digit',
  minute: '2-digit',
})

/** The reviewer's workspace: drafts awaiting review, and the one being decided. */
export function ReviewPage() {
  const me = useMe()
  const reviewer = canReview(me.data)
  const queue = useReviewQueue(reviewer)
  const [picked, setPicked] = useState<number | null>(null)
  // Why the last decision was refused, kept after the queue moves on
  const [notice, setNotice] = useState<string | null>(null)
  // The picked draft while it is still waiting, else the oldest
  const selected = queue.data?.find((d) => d.id === picked)?.id ?? queue.data?.[0]?.id ?? null
  const draft = useDraft(selected)

  return (
    <main className="min-h-dvh bg-wash/40 p-4 text-ink md:p-6">
      <header className="mb-4 flex items-baseline gap-4">
        <a href="#/" className="text-sm text-ink/70 underline hover:text-ink">
          ← Back to the map
        </a>
        <h1 className="type-display text-2xl">Review queue</h1>
      </header>

      {me.isPending ? null : !me.data ? (
        <div className="plate max-w-sm">
          <p className="mb-3 text-sm">Sign in to review drafts.</p>
          <SignInForm />
        </div>
      ) : !reviewer ? (
        <p className="plate max-w-md text-sm">
          This page needs the reviewer role. Ask an administrator if you should review alerts.
        </p>
      ) : queue.isPending ? (
        <p role="status" className="text-sm text-ink/70">
          Loading the queue…
        </p>
      ) : signedOut(queue.error) ? (
        <div className="plate max-w-sm">
          <p className="mb-3 text-sm">Your session has ended. Sign in again.</p>
          <SignInForm />
        </div>
      ) : queue.isError ? (
        <div role="alert" className="plate max-w-md">
          <p className="text-sm">The review queue could not be loaded.</p>
          <button
            type="button"
            onClick={() => queue.refetch()}
            className="mt-2 rounded-sm bg-signal px-3 py-1.5 text-sm font-semibold text-white hover:bg-ink"
          >
            Load the queue again
          </button>
        </div>
      ) : queue.data.length === 0 ? (
        <p className="plate max-w-md text-sm">No drafts are waiting for review.</p>
      ) : (
        <div className="grid gap-4 md:grid-cols-[18rem_1fr]">
          <ul aria-label="Drafts awaiting review" className="space-y-1.5">
            {queue.data.map((d) => (
              <li key={d.id}>
                <button
                  type="button"
                  aria-current={d.id === selected}
                  onClick={() => {
                    setPicked(d.id)
                    setNotice(null)
                  }}
                  className="plate w-full text-left text-sm hover:bg-wash aria-[current=true]:outline-2 aria-[current=true]:outline-signal"
                >
                  <span className="block font-semibold">{d.district_name}</span>
                  <span className="block text-ink/70">
                    {hazardLabel(d.hazard)} · {LEVEL_LABELS[d.severity]}
                  </span>
                  <span className="block font-mono text-xs text-ink/55">
                    {ISSUED.format(new Date(d.issued_at))}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          <div className="plate">
            {notice && (
              <p role="alert" className="mb-4 border-l-2 border-ink pl-2 text-sm text-ink">
                {notice}
              </p>
            )}
            {draft.isError ? (
              <p role="alert" className="text-sm">
                The draft could not be loaded.
              </p>
            ) : !draft.data ? (
              <p role="status" className="text-sm text-ink/70">
                Loading the draft…
              </p>
            ) : (
              <>
                <DraftView draft={draft.data} />
                <div className="mt-5">
                  <DecisionForm
                    key={draft.data.id}
                    alertId={draft.data.id}
                    onDecided={() => {
                      setPicked(null)
                      setNotice(null)
                    }}
                    onRefused={(why) => {
                      const d = draft.data!
                      setNotice(
                        `The ${d.district_name} ${hazardLabel(d.hazard).toLowerCase()} draft was ${why}. Nothing was changed.`,
                      )
                      setPicked(null)
                    }}
                  />
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </main>
  )
}
