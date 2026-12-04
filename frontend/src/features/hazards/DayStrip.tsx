const SHORT = new Intl.DateTimeFormat('en-GB', { weekday: 'short', day: 'numeric', timeZone: 'UTC' })
const LONG = new Intl.DateTimeFormat('en-GB', { dateStyle: 'full', timeZone: 'UTC' })

type Props = {
  /** ISO dates, today first. */
  days: string[]
  selected: string
  onSelect: (day: string) => void
}

/** Chooses the forecast day the map's hazard icons show. */
export function DayStrip({ days, selected, onSelect }: Props) {
  return (
    <div className="flex rounded-sm border border-line/40 p-0.5" role="group" aria-label="Forecast day">
      {days.map((day, index) => {
        const date = new Date(`${day}T00:00:00Z`)
        return (
          <button
            key={day}
            type="button"
            aria-pressed={day === selected}
            title={LONG.format(date)}
            onClick={() => onSelect(day)}
            className={`flex-1 whitespace-nowrap rounded-[2px] px-0.5 py-1 text-xs font-semibold ${day === selected ? 'bg-ink text-panel' : 'text-ink hover:bg-wash'}`}
          >
            {index === 0 ? 'Today' : SHORT.format(date).replace(',', '')}
          </button>
        )
      })}
    </div>
  )
}
