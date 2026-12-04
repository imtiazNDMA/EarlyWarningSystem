import { useId, useState } from 'react'

import type { Alert, District } from '../../api/client'
import { AlertCard } from './AlertList'

type Props = {
  alerts: Alert[]
  districts: District[]
  onSelect: (district: District) => void
  /** Names the kind of alert listed, when the feed is narrowed to one. */
  title?: string
}

/** Chronological nationwide lifecycle feed; selecting one opens its district. */
export function AlertFeed({ alerts, districts, onSelect, title = 'Alert history' }: Props) {
  const [open, setOpen] = useState(true)
  const listId = useId()
  const districtById = new Map(districts.map((district) => [district.id, district]))

  return (
    <section className={`plate rounded-l-none border-l-0 p-0 ${open ? 'w-80' : 'w-11'}`} aria-label={title}>
      <h2>
        <button
          type="button"
          aria-expanded={open}
          aria-controls={listId}
          aria-describedby={`${listId}-count`}
          onClick={() => setOpen((wasOpen) => !wasOpen)}
          className={`flex min-h-11 w-full items-center gap-2 rounded-r-sm text-ink hover:bg-wash focus-visible:outline-offset-[-3px] ${open ? 'px-3 text-left' : 'flex-col py-3'}`}
        >
          <svg aria-hidden="true" viewBox="0 0 16 16" className={`size-4 shrink-0 ${open ? '' : 'rotate-180'}`}>
            <path d="m10 4-4 4 4 4" fill="none" stroke="currentColor" strokeWidth="1.75" />
          </svg>
          <span className={`type-label ${open ? '' : '[writing-mode:vertical-rl]'}`}>{title}</span>
          <span aria-hidden="true" className={`font-mono text-xs text-ink/70 ${open ? 'ml-auto' : ''}`}>
            {alerts.length}
          </span>
        </button>
      </h2>
      <span id={`${listId}-count`} hidden>{alerts.length} {alerts.length === 1 ? 'alert' : 'alerts'}</span>
      <div id={listId} hidden={!open} className="max-h-[min(16rem,34dvh)] overflow-y-auto border-t border-line/30 px-3 py-2">
        {alerts.length === 0 ? (
          <p className="text-sm text-ink/70">No alerts have been issued.</p>
        ) : (
          <ul className="space-y-3">
            {alerts.map((alert) => {
              const district = districtById.get(alert.district_id)
              return (
                <li key={alert.id}>
                  <button
                    type="button"
                    disabled={!district}
                    onClick={() => district && onSelect(district)}
                    className="w-full rounded-sm py-1 text-left hover:bg-wash/70 disabled:cursor-default"
                  >
                    <AlertCard alert={alert} compact />
                  </button>
                </li>
              )
            })}
          </ul>
        )}
      </div>
    </section>
  )
}
