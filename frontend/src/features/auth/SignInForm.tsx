import { useId, useState } from 'react'

import { useSignIn } from './queries'

const FIELD =
  'mt-1 block min-h-11 w-full min-w-0 rounded-sm border border-line/50 bg-white px-3 py-2 text-base text-ink'

export function SignInForm({ onSignedIn }: { onSignedIn?: () => void }) {
  const id = useId()
  const signIn = useSignIn()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')

  return (
    <form
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault()
        signIn.mutate({ username, password }, { onSuccess: () => onSignedIn?.() })
      }}
    >
      <label className="block text-sm text-ink" htmlFor={`${id}user`}>
        Username
        <input
          id={`${id}user`}
          className={FIELD}
          autoComplete="username"
          required
          value={username}
          onChange={(e) => setUsername(e.target.value)}
        />
      </label>
      <label className="block text-sm text-ink" htmlFor={`${id}pass`}>
        Password
        <input
          id={`${id}pass`}
          type="password"
          className={FIELD}
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
      </label>
      {signIn.isError && (
        <p role="alert" className="border-l-2 border-ink pl-2 text-sm text-ink">
          {signIn.error.message}
        </p>
      )}
      <button
        type="submit"
        disabled={signIn.isPending}
        className="min-h-11 rounded-sm bg-signal px-3 py-2 text-sm font-semibold text-white hover:bg-ink disabled:opacity-60"
      >
        Sign in
      </button>
    </form>
  )
}
