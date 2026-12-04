import { act, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import { usePage } from './route'

afterEach(() => {
  window.history.pushState(null, '', '/')
})

describe('usePage', () => {
  it('is the map by default and the review page at #/review', () => {
    const { result } = renderHook(() => usePage())
    expect(result.current).toBe('map')

    act(() => {
      window.location.hash = '#/review'
      window.dispatchEvent(new HashChangeEvent('hashchange'))
    })

    expect(result.current).toBe('review')
  })

  it('is the monitoring page at /monitoring', () => {
    const { result } = renderHook(() => usePage())

    act(() => {
      window.history.pushState(null, '', '/monitoring')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })

    expect(result.current).toBe('monitoring')
  })
})
