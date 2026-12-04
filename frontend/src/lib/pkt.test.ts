import { describe, expect, it } from 'vitest'

import { pkt } from './pkt'

describe('pkt', () => {
  it('states a UTC time in Pakistan Standard Time with the zone', () => {
    expect(pkt('2026-10-08T09:00:00Z')).toBe('8 Oct, 14:00 PKT')
    expect(pkt('2026-10-08T19:00:00Z')).toBe('9 Oct, 00:00 PKT')
  })
})
