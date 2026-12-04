import type { ConditionKind } from './weather'

const CLOUD = 'M10 24h16a5.5 5.5 0 0 0 .7-10.95A7.5 7.5 0 0 0 12.3 12.5 6 6 0 0 0 10 24z'

function Sun({ cx, cy, r }: { cx: number; cy: number; r: number }) {
  return (
    <>
      <g className="wx-rays" style={{ transformOrigin: `${cx}px ${cy}px` }}>
        {Array.from({ length: 8 }, (_, i) => {
          const angle = (i * Math.PI) / 4
          return (
            <line
              key={i}
              x1={cx + (r + 3) * Math.cos(angle)}
              y1={cy + (r + 3) * Math.sin(angle)}
              x2={cx + (r + 6) * Math.cos(angle)}
              y2={cy + (r + 6) * Math.sin(angle)}
            />
          )
        })}
      </g>
      <circle className="wx-fill" cx={cx} cy={cy} r={r} />
    </>
  )
}

const Cloud = () => <path className="wx-fill wx-drift" d={CLOUD} />

/** Moving parts that stagger through their animation by index. */
const stagger = (i: number) => ({ '--i': i }) as React.CSSProperties

const GLYPHS: Record<ConditionKind, () => React.ReactNode> = {
  clear: () => <Sun cx={18} cy={18} r={6} />,
  partly: () => (
    <>
      <Sun cx={13} cy={13} r={5} />
      <Cloud />
    </>
  ),
  cloudy: () => <Cloud />,
  fog: () =>
    [14, 19, 24].map((y, i) => (
      <line key={i} className="wx-mist" style={stagger(i)} x1={7 + i * 2} y1={y} x2={29 - i * 2} y2={y} />
    )),
  rain: () => (
    <>
      <Cloud />
      {[12, 18, 24].map((x, i) => (
        <line key={i} className="wx-drop" style={stagger(i)} x1={x} y1={26} x2={x - 2} y2={31} />
      ))}
    </>
  ),
  snow: () => (
    <>
      <Cloud />
      {[12, 18, 24].map((x, i) => (
        <circle key={i} className="wx-flake" style={stagger(i)} cx={x} cy={28} r={1.9} />
      ))}
    </>
  ),
  thunder: () => (
    <>
      <Cloud />
      <path className="wx-bolt" d="M19 22l-4 7h4l-2 5 6-8h-4l2-4z" />
    </>
  ),
}

type Props = { kind: ConditionKind; size: number; x?: number; y?: number }

/** An animated condition glyph; decorative, so the text beside it carries the meaning. */
export function WeatherIcon({ kind, size, x, y }: Props) {
  return (
    <svg
      className={`wx wx-${kind}`}
      width={size}
      height={size}
      x={x}
      y={y}
      viewBox="0 0 36 36"
      aria-hidden="true"
    >
      {GLYPHS[kind]()}
    </svg>
  )
}
