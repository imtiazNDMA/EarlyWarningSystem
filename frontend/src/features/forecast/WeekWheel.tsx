import { useRef, useState } from 'react'

import type { DailyForecast } from '../../api/client'
import { forecastDays } from '../hazards/hazards'
import { hazardLabel, LEVEL_COLOURS, LEVEL_LABELS } from '../signals/signals'
import { condition, dayLabel, degrees, type HazardDay, SHADE, weekday } from './weather'
import { WeatherIcon } from './WeatherIcon'

// Ring geometry, in a viewBox wide enough that labels outside the ring never clip
const C = 140
const INNER = 65
const OUTER = 120
const LIFT = 6
const VIEWBOX = '-35 -25 350 330'

type Props = {
  days: DailyForecast[]
  selected: number
  onSelect: (index: number) => void
  /** The day under the pointer, or null when it leaves the wheel. */
  onPreview: (index: number | null) => void
  hazards: Map<string, HazardDay>
}

/** A ring of the forecast's days, clockwise from the top; the centre shows one of them. */
export function WeekWheel({ days, selected, onSelect, onPreview, hazards }: Props) {
  const [hovered, setHovered] = useState<number | null>(null)
  const segments = useRef<(SVGPathElement | null)[]>([])
  const count = days.length
  // An older forecast may start before today, so only today's date is called Today
  const [today] = useState(() => forecastDays(new Date(), 1)[0])
  const step = (2 * Math.PI) / count
  const angle = (i: number) => -Math.PI / 2 + (i + 0.5) * step
  const at = (i: number, r: number): [number, number] => [
    C + r * Math.cos(angle(i)),
    C + r * Math.sin(angle(i)),
  ]

  function arc(i: number): string {
    const a0 = -Math.PI / 2 + i * step + 0.03
    const a1 = a0 + step - 0.06
    const p = (r: number, a: number) => `${C + r * Math.cos(a)},${C + r * Math.sin(a)}`
    return `M${p(OUTER, a0)} A${OUTER},${OUTER} 0 0 1 ${p(OUTER, a1)} L${p(INNER, a1)} A${INNER},${INNER} 0 0 0 ${p(INNER, a0)}Z`
  }

  function choose(index: number) {
    onSelect(index)
    segments.current[index]?.focus()
  }

  function onKeyDown(event: React.KeyboardEvent) {
    const next = {
      ArrowRight: (selected + 1) % count,
      ArrowDown: (selected + 1) % count,
      ArrowLeft: (selected + count - 1) % count,
      ArrowUp: (selected + count - 1) % count,
      Home: 0,
      End: count - 1,
    }[event.key]
    if (next === undefined) return
    event.preventDefault()
    choose(next)
  }

  function preview(index: number | null) {
    setHovered(index)
    onPreview(index)
  }

  const shown = days[hovered ?? selected] ?? days[0]
  const shownCondition = condition(shown.weather_code)

  return (
    <svg
      viewBox={VIEWBOX}
      className="mx-auto block w-full max-w-84"
      role="radiogroup"
      aria-label="Forecast day"
      onKeyDown={onKeyDown}
      onPointerLeave={() => preview(null)}
    >
      {days.map((day, i) => {
        const { kind, label } = condition(day.weather_code)
        const hazard = hazards.get(day.date)
        const isSelected = i === selected
        const [lx, ly] = isSelected ? at(i, LIFT).map((v) => v - C) : [0, 0]
        const [ix, iy] = at(i, (INNER + OUTER) / 2)
        const [tx, ty] = at(i, OUTER + 17)
        const [hx, hy] = at(i, OUTER)
        const name = [
          `${dayLabel(day.date)}, ${label}, high ${degrees(day.temperature_max_c)}`,
          hazard &&
            `${LEVEL_LABELS[hazard.level]} ${hazard.hazards.map((h) => hazardLabel(h).toLowerCase()).join(', ')}`,
        ]
          .filter(Boolean)
          .join(', ')
        return (
          <g key={day.date}>
            <g transform={`translate(${lx},${ly})`}>
              <path
                ref={(element) => {
                  segments.current[i] = element
                }}
                d={arc(i)}
                role="radio"
                aria-checked={isSelected}
                aria-label={name}
                tabIndex={isSelected ? 0 : -1}
                fill={SHADE[kind]}
                stroke={isSelected ? 'var(--color-ink)' : 'white'}
                strokeWidth={isSelected ? 2.5 : 1}
                className="cursor-pointer outline-none focus-visible:stroke-signal focus-visible:stroke-[5]"
                onPointerEnter={() => preview(i)}
                onClick={() => choose(i)}
              />
              <g pointerEvents="none">
                <WeatherIcon kind={kind} size={22} x={ix - 11} y={iy - 19} />
                <text x={ix} y={iy + 16} textAnchor="middle" className="fill-ink font-mono text-[14px] font-semibold">
                  {degrees(day.temperature_max_c)}
                </text>
              </g>
            </g>
            <text
              x={tx}
              y={ty + 4}
              textAnchor="middle"
              pointerEvents="none"
              className={`fill-ink text-[15px] ${isSelected ? 'font-bold' : 'font-medium'}`}
            >
              {day.date === today ? 'Today' : weekday(day.date)}
            </text>
            {hazard && (
              <circle
                cx={hx}
                cy={hy}
                r={4}
                fill={LEVEL_COLOURS[hazard.level]}
                stroke="white"
                strokeWidth={1.5}
                pointerEvents="none"
              />
            )}
          </g>
        )
      })}
      <g pointerEvents="none">
        <WeatherIcon kind={shownCondition.kind} size={40} x={C - 20} y={C - 46} />
        <text x={C} y={C + 14} textAnchor="middle" className="fill-ink text-[27px] font-bold">
          {degrees(shown.temperature_max_c)}
        </text>
        <text x={C} y={C + 31} textAnchor="middle" className="fill-ink/75 font-mono text-[13px]">
          {degrees(shown.temperature_min_c)} · {weekday(shown.date)}
        </text>
      </g>
    </svg>
  )
}
