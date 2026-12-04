import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, type User } from '../../api/client'
import { REVIEW } from '../review/queries'

const ME = ['auth', 'me'] as const

/** Whether the role may review drafts: reviewers and admins. */
export const canReview = (user: User | null | undefined) =>
  user?.role === 'reviewer' || user?.role === 'admin'

/** Monitoring is for admins only. */
export const canMonitor = (user: User | null | undefined) => user?.role === 'admin'

/** The signed-in user, or null when nobody is signed in. */
export function useMe() {
  return useQuery({
    queryKey: ME,
    queryFn: async (): Promise<User | null> => {
      const { data, response } = await api.GET('/api/auth/me')
      if (response.status === 401) return null
      if (!data) throw new Error('Could not check who is signed in.')
      return data
    },
    staleTime: 60 * 1000,
  })
}

/** Why a sign-in failed, in words for the person signing in. */
export class SignInError extends Error {}

/** Sign in, then refresh everything that depends on who is signed in. */
export function useSignIn() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async (body: { username: string; password: string }) => {
      const { data, response } = await api.POST('/api/auth/login', { body })
      if (response.status === 401) throw new SignInError('The username or password is wrong.')
      if (response.status === 429)
        throw new SignInError('Too many attempts. Wait a few minutes, then try again.')
      if (!data) throw new SignInError('Signing in failed. Try again.')
      return data
    },
    onSuccess: (user) => {
      client.setQueryData(ME, user)
      void client.invalidateQueries({ queryKey: REVIEW })
    },
  })
}

/** Sign out and forget everything only a signed-in user could see. */
export function useSignOut() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async () => {
      await api.POST('/api/auth/logout')
    },
    onSuccess: () => {
      client.setQueryData(ME, null)
      client.removeQueries({ queryKey: REVIEW })
    },
  })
}
