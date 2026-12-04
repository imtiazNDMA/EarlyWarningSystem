import { useId, useState } from 'react'

import type { ReasonCategory } from '../../api/client'
import { useDecide } from './queries'

const REASONS: Record<ReasonCategory, string> = {
  wrong_hazard: 'Wrong hazard',
  wrong_severity: 'Wrong severity',
  wrong_timing: 'Wrong timing',
  wrong_area: 'Wrong area',
  evidence: 'Evidence does not support it',
  wording: 'Wording',
  translation: 'Urdu translation',
  other: 'Something else',
}

type Sending = 'reject' | 'request_revision'
const LABEL: Record<Sending, string> = { reject: 'Reject', request_revision: 'Request revision' }

const BUTTON = 'rounded-sm px-3 py-1.5 text-sm font-semibold disabled:opacity-50'

/** Approve a draft, or reject it or send it back with a reason. */
type Props = {
  alertId: number
  onDecided: () => void
  /** Someone else decided or replaced the draft first; the message says so. */
  onRefused: (message: string) => void
}

export function DecisionForm({ alertId, onDecided, onRefused }: Props) {
  const id = useId()
  const decide = useDecide()
  const [sending, setSending] = useState<Sending | null>(null)
  const [category, setCategory] = useState<ReasonCategory | ''>('')
  const [reason, setReason] = useState('')

  const done = {
    onSuccess: onDecided,
    onError: (error: Error) => {
      if ('status' in error && error.status === 409) onRefused(error.message)
    },
  }
  const ready = category !== '' && reason.trim() !== ''

  return (
    <section aria-label="Decision" className="border-t border-line/30 pt-4">
      {decide.isError && !('status' in decide.error && decide.error.status === 409) && (
        <p role="alert" className="mb-3 border-l-2 border-ink pl-2 text-sm text-ink">
          {decide.error.message}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          disabled={decide.isPending}
          onClick={() => decide.mutate({ alertId, decision: { action: 'approve' } }, done)}
          className={`${BUTTON} bg-signal text-white hover:bg-ink`}
        >
          Approve
        </button>
        {(Object.keys(LABEL) as Sending[]).map((action) => (
          <button
            key={action}
            type="button"
            aria-pressed={sending === action}
            disabled={decide.isPending}
            onClick={() => setSending(action)}
            className={`${BUTTON} border border-line/50 text-ink hover:bg-wash aria-pressed:bg-wash`}
          >
            {LABEL[action]}
          </button>
        ))}
      </div>

      {sending && (
        <form
          className="mt-3 space-y-3"
          onSubmit={(event) => {
            event.preventDefault()
            if (!ready) return
            decide.mutate(
              {
                alertId,
                decision: { action: sending, reason_category: category, reason: reason.trim() },
              },
              done,
            )
          }}
        >
          <label className="block text-sm text-ink" htmlFor={`${id}cat`}>
            What is wrong
            <select
              id={`${id}cat`}
              value={category}
              onChange={(e) => setCategory(e.target.value as ReasonCategory)}
              className="mt-1 block w-full rounded-sm border border-line/50 bg-white px-2 py-1.5 text-sm"
            >
              <option value="" disabled>
                Choose one
              </option>
              {Object.entries(REASONS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label className="block text-sm text-ink" htmlFor={`${id}why`}>
            Reason
            <textarea
              id={`${id}why`}
              value={reason}
              maxLength={2000}
              rows={3}
              onChange={(e) => setReason(e.target.value)}
              className="mt-1 block w-full rounded-sm border border-line/50 bg-white px-2 py-1.5 text-sm"
            />
          </label>
          <button
            type="submit"
            disabled={!ready || decide.isPending}
            className={`${BUTTON} bg-ink text-white`}
          >
            Send: {LABEL[sending].toLowerCase()}
          </button>
        </form>
      )}
    </section>
  )
}
