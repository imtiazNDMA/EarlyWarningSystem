import { useSyncExternalStore } from 'react'

export type Page = 'map' | 'review' | 'monitoring'

const subscribe = (onChange: () => void) => {
  window.addEventListener('hashchange', onChange)
  window.addEventListener('popstate', onChange)
  return () => {
    window.removeEventListener('hashchange', onChange)
    window.removeEventListener('popstate', onChange)
  }
}

function current(): Page {
  if (window.location.pathname === '/monitoring') return 'monitoring'
  return window.location.hash === '#/review' ? 'review' : 'map'
}

/** Which page the address names: `/monitoring`, the review queue at `#/review`, else the map. */
export function usePage(): Page {
  return useSyncExternalStore(subscribe, current)
}
