const WEEKDAY = new Intl.DateTimeFormat('en-GB', { weekday: 'short', timeZone: 'UTC' })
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
    <div className="mt-2 grid grid-cols-[repeat(auto-fit,minmax(2.25rem,1fr))] gap-0.5" role="group" aria-label="Forecast day">
      {days.map((day, index) => {
        const date = new Date(`${day}T00:00:00Z`)
        return (
          <button
            key={day}
            type="button"
            aria-pressed={day === selected}
            title={LONG.format(date)}
            onClick={() => onSelect(day)}
            className={`min-h-11 min-w-0 rounded-sm border-b-2 py-1 text-[0.6875rem] leading-tight [overflow-wrap:anywhere] ${day === selected ? 'border-signal bg-wash text-ink' : 'border-transparent text-ink hover:bg-wash'}`}
          >
            {index === 0 ? 'Today' : WEEKDAY.format(date)} <span className="block text-xs font-semibold">{date.getUTCDate()}</span>
          </button>
        )
      })}
    </div>
  )
}
