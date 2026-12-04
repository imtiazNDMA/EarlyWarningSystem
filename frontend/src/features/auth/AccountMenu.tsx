import { useState } from 'react'

import { useReviewQueue } from '../review/queries'
import { canMonitor, canReview, useMe, useSignOut } from './queries'
import { SignInForm } from './SignInForm'

const BUTTON =
  'inline-flex min-h-11 max-w-full items-center justify-center rounded-sm border border-line/40 px-3 py-2 text-sm font-semibold text-ink hover:bg-wash'

/** Who is signed in, with sign-in, sign-out, the queue for reviewers and monitoring for admins. */
export function AccountMenu() {
  const me = useMe()
  const signOut = useSignOut()
  const [signingIn, setSigningIn] = useState(false)
  const reviewer = canReview(me.data)
  const queue = useReviewQueue(reviewer)

  if (me.isPending) return null

  if (!me.data) {
    return (
      <div className="mt-3 border-t border-line/30 pt-3">
        {signingIn ? (
          <SignInForm onSignedIn={() => setSigningIn(false)} />
        ) : (
          <button type="button" className={`${BUTTON} w-full`} onClick={() => setSigningIn(true)}>
            Sign in
          </button>
        )}
      </div>
    )
  }

  return (
    <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line/30 pt-3 text-xs">
      <span className="min-w-0 font-semibold text-ink [overflow-wrap:anywhere]">
        {me.data.username}
      </span>
      {reviewer && (
        <a href="#/review" className={`${BUTTON} bg-signal text-white hover:bg-ink`}>
          Review queue{queue.data ? ` (${queue.data.length})` : ''}
        </a>
      )}
      {canMonitor(me.data) && (
        <a href="/monitoring" className={BUTTON}>
          Monitoring
        </a>
      )}
      <button type="button" className={`${BUTTON} ml-auto`} onClick={() => signOut.mutate()}>
        Sign out
      </button>
    </div>
  )
}
