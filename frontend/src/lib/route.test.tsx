import { act, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import { usePage } from './route'

afterEach(() => {
  window.location.hash = ''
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
})
