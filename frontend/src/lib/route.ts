import { useSyncExternalStore } from 'react'

export type Page = 'map' | 'review'

const subscribe = (onChange: () => void) => {
  window.addEventListener('hashchange', onChange)
  return () => window.removeEventListener('hashchange', onChange)
}

/** Which page the address names: `#/review` is the review queue, anything else the map. */
export function usePage(): Page {
  return useSyncExternalStore(subscribe, () =>
    window.location.hash === '#/review' ? 'review' : 'map',
  )
}
