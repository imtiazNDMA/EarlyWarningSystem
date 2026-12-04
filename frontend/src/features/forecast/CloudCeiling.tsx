import { useId } from 'react'

import type { HourlyForecast } from '../../api/client'
import { hourAmount, hourOf } from './hourly'
import { condition, degrees } from './weather'
import { WeatherIcon } from './WeatherIcon'

const W = 344
const GROUND = 186
const HEIGHT = 250
const SLOT = W / 24
// The temperature line never spans fewer degrees than this, so a steady day stays flat
const MIN_SPAN = 10

const x = (hour: number) => (hour + 0.5) * SLOT
/** How far the cloud base hangs down: deeper with more cloud. */
const depth = (cloud: number | null) => 10 + ((cloud ?? 0) / 100) * 46
const pad = (n: number) => String(n).padStart(2, '0')

type Props = {
  /** One day's hours, in order; may be fewer than 24. */
  hours: HourlyForecast[]
  selected: number
  onSelect: (index: number) => void
}

/**
 * The day's hours under a cloud ceiling: the base deepens with cloud cover, rain
 * and snow hang from it, and the temperature runs below.
 */
export function CloudCeiling({ hours, selected, onSelect }: Props) {
  const id = useId()
  const temps = hours.map((h) => h.temperature_c).filter((t): t is number => t !== null)
  // Fit the line to the day's own range, widened about its middle when narrow
  const middle = temps.length ? (Math.min(...temps) + Math.max(...temps)) / 2 : 0
  const half = Math.max(MIN_SPAN, temps.length ? Math.max(...temps) - Math.min(...temps) : 0) / 2
  const low = middle - half
  const high = middle + half
  const y = (t: number) => 160 - ((t - low) / (high - low)) * 70

  const byHour = new Map(hours.map((h) => [hourOf(h), h]))
  const ceiling =
    `M0,0 L0,${depth(byHour.get(0)?.cloud_cover_pct ?? null)}` +
    Array.from({ length: 24 }, (_, h) => {
      const here = depth(byHour.get(h)?.cloud_cover_pct ?? null)
      const next = depth(byHour.get(Math.min(23, h + 1))?.cloud_cover_pct ?? null)
      return ` Q${x(h)},${(here + next) / 2 + 7} ${(h + 1) * SLOT},${(here + next) / 2}`
    }).join('') +
    ` L${W},0Z`

  // The temperature line breaks where a value is missing
  const line = hours
    .map((h, i) =>
      h.temperature_c === null
        ? ''
        : `${i === 0 || hours[i - 1].temperature_c === null ? 'M' : 'L'}${x(hourOf(h))},${y(h.temperature_c)}`,
    )
    .join('')

  const nights = runs(hours.filter((h) => h.is_day === false).map(hourOf))
  const shown = hours[selected] ?? hours[0]

  function nearest(slot: number) {
    let best = 0
    hours.forEach((h, i) => {
      if (Math.abs(hourOf(h) - slot) < Math.abs(hourOf(hours[best]) - slot)) best = i
    })
    return best
  }

  function onKeyDown(event: React.KeyboardEvent) {
    const next = {
      ArrowRight: Math.min(hours.length - 1, selected + 1),
      ArrowLeft: Math.max(0, selected - 1),
      Home: 0,
      End: hours.length - 1,
    }[event.key]
    if (next === undefined) return
    event.preventDefault()
    onSelect(next)
  }

  function onPointerMove(event: React.PointerEvent<SVGSVGElement>) {
    const box = event.currentTarget.getBoundingClientRect()
    const slot = Math.floor(((event.clientX - box.left) / box.width) * 24)
    onSelect(nearest(Math.max(0, Math.min(23, slot))))
  }

  if (!shown) return null
  const shownCondition = condition(shown.weather_code)
  const amount = hourAmount(shown)

  return (
    <div>
      <p
        data-testid="hour-readout"
        className="flex min-h-9 items-center gap-2 text-base font-bold text-ink"
      >
        <svg width="30" height="30" aria-hidden="true">
          <WeatherIcon kind={shownCondition.kind} size={30} />
        </svg>
        <span className="font-mono text-sm font-semibold text-ink/70">{pad(hourOf(shown))}:00</span>
        <span>{degrees(shown.temperature_c)}</span>
        <span className="font-semibold">{shownCondition.label}</span>
        <span className="ml-auto font-mono text-sm font-semibold text-ink/70">
          {shown.precipitation_probability_pct === null
            ? '–'
            : `${Math.round(shown.precipitation_probability_pct)}%`}
          {amount && ` · ${amount}`}
        </span>
      </p>
      <svg
        viewBox={`0 0 ${W} ${HEIGHT}`}
        className="block w-full touch-pan-y outline-none focus-visible:ring-2 focus-visible:ring-signal"
        role="img"
        aria-label="Hourly forecast chart: cloud, rain, snow, temperature and wind"
        tabIndex={0}
        onKeyDown={onKeyDown}
        onPointerMove={onPointerMove}
        onPointerDown={onPointerMove}
      >
        <defs>
          <linearGradient id={`${id}sky`} x1="0" x2="0" y1="0" y2="1">
            <stop offset="0" stopColor="#e3edf2" />
            <stop offset="1" stopColor="#f5f8f7" />
          </linearGradient>
          <linearGradient id={`${id}ceil`} x1="0" x2="0" y1="0" y2="1">
            <stop offset="0" stopColor="#5e7385" />
            <stop offset="1" stopColor="#9fb0bb" />
          </linearGradient>
          <linearGradient id={`${id}rain`} x1="0" x2="0" y1="0" y2="1">
            <stop offset="0" stopColor="#2F6DA8" stopOpacity="0.85" />
            <stop offset="1" stopColor="#2F6DA8" stopOpacity="0" />
          </linearGradient>
          <linearGradient id={`${id}snow`} x1="0" x2="0" y1="0" y2="1">
            <stop offset="0" stopColor="#8FB3C4" stopOpacity="0.95" />
            <stop offset="1" stopColor="#8FB3C4" stopOpacity="0" />
          </linearGradient>
          <clipPath id={`${id}clip`}>
            <rect width={W} height={GROUND} rx="8" />
          </clipPath>
        </defs>

        <g clipPath={`url(#${id}clip)`}>
          <rect width={W} height={GROUND} fill={`url(#${id}sky)`} />
          {nights.map(([from, to]) => (
            <rect
              key={from}
              x={from * SLOT}
              width={(to - from + 1) * SLOT}
              height={GROUND}
              fill="#14303f14"
            />
          ))}
          {hours.map((h) => {
            const amountMm = h.precipitation_mm ?? 0
            if (amountMm <= 0) return null
            const snow = (h.snowfall_cm ?? 0) > 0
            const top = depth(h.cloud_cover_pct) - 2
            const cx = x(hourOf(h))
            return (
              <g key={h.time} data-curtain={snow ? 'snow' : 'rain'}>
                <rect
                  x={cx - SLOT / 2 + 0.5}
                  y={top}
                  width={SLOT - 1}
                  height={Math.min(34 + amountMm * 120, GROUND - top)}
                  fill={`url(#${id}${snow ? 'snow' : 'rain'})`}
                />
                {snow
                  ? [0, 1, 2, 3, 4].map((i) => (
                      <circle
                        key={i}
                        className="cc-flake"
                        style={{ '--i': i } as React.CSSProperties}
                        cx={cx - 5 + (i % 3) * 5}
                        cy={top + 8}
                        r={2.3}
                      />
                    ))
                  : [0, 1, 2, 3].map((i) => (
                      <line
                        key={i}
                        className="cc-drop"
                        style={{ '--i': i } as React.CSSProperties}
                        x1={cx - 5 + i * 3.4}
                        y1={top + 6}
                        x2={cx - 6.5 + i * 3.4}
                        y2={top + 13}
                      />
                    ))}
              </g>
            )
          })}
          <path d={ceiling} fill={`url(#${id}ceil)`} stroke="#4a5f6e" strokeWidth="1" />
          {nights.map(([from, to]) => (
            <path
              key={from}
              transform={`translate(${x((from + to) / 2)},${depth(byHour.get(Math.round((from + to) / 2))?.cloud_cover_pct ?? null) + 14})`}
              d="M1.5,-6 a6,6 0 1 0 4.5,9.5 a5,5 0 0 1 -4.5,-9.5z"
              fill="#f5f8f7"
              stroke="#3c5866"
              strokeWidth="1"
            />
          ))}
        </g>

        <path
          d={line}
          fill="none"
          stroke="var(--color-ink)"
          strokeWidth="3"
          strokeLinejoin="round"
          strokeLinecap="round"
        />
        {hours.map((h) =>
          hourOf(h) % 3 === 2 && h.temperature_c !== null ? (
            <text
              key={h.time}
              x={x(hourOf(h))}
              y={y(h.temperature_c) - 9}
              textAnchor="middle"
              className="fill-ink font-sans text-[13px] font-extrabold"
              stroke="#f5f8f7"
              strokeWidth="3.5"
              paintOrder="stroke"
            >
              {Math.round(h.temperature_c)}°
            </text>
          ) : null,
        )}

        <line x1="0" x2={W} y1={GROUND} y2={GROUND} stroke="var(--color-line)" />
        {[0, 6, 12, 18].map((h) => (
          <text
            key={h}
            x={h * SLOT + 2}
            y={GROUND + 15}
            className="fill-ink/70 font-mono text-[11.5px] font-semibold"
          >
            {pad(h)}:00
          </text>
        ))}
        {hours.map((h) =>
          hourOf(h) % 3 === 1 && h.wind_direction_deg !== null ? (
            <g key={h.time}>
              <path
                transform={`translate(${x(hourOf(h))},${GROUND + 33}) rotate(${h.wind_direction_deg + 180})`}
                d="M0,-7 L0,6 M-3.5,-2.5 L0,-7 L3.5,-2.5"
                stroke="var(--color-ink)"
                strokeWidth="1.8"
                fill="none"
                strokeLinecap="round"
              />
              <text
                x={x(hourOf(h))}
                y={GROUND + 56}
                textAnchor="middle"
                className="fill-ink/70 font-mono text-[11.5px] font-semibold"
              >
                {h.wind_speed_kmh === null ? '–' : Math.round(h.wind_speed_kmh)}
              </text>
            </g>
          ) : null,
        )}

        {hours.map((h) => (
          <rect
            key={h.time}
            data-hour={hourOf(h)}
            x={hourOf(h) * SLOT}
            width={SLOT}
            height={HEIGHT}
            fill="transparent"
          />
        ))}
        <line
          x1={x(hourOf(shown))}
          x2={x(hourOf(shown))}
          y1="0"
          y2={GROUND}
          stroke="var(--color-ink)"
          strokeWidth="1.5"
          opacity="0.55"
          pointerEvents="none"
        />
        {shown.temperature_c !== null && (
          <circle
            cx={x(hourOf(shown))}
            cy={y(shown.temperature_c)}
            r="5.5"
            fill="white"
            stroke="var(--color-ink)"
            strokeWidth="2.5"
            pointerEvents="none"
          />
        )}
      </svg>
    </div>
  )
}

/** Consecutive hours grouped as [first, last] pairs. */
function runs(hours: number[]): [number, number][] {
  const out: [number, number][] = []
  for (const h of hours) {
    const last = out.at(-1)
    if (last && last[1] === h - 1) last[1] = h
    else out.push([h, h])
  }
  return out
}
