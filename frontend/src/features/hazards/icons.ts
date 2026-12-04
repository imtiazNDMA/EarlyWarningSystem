import { LEVEL_COLOURS, LEVEL_LABELS } from '../signals/signals'
import { hazardLabel } from '../signals/signals'
import type { HazardMark, IconHazard } from './hazards'

const CLOUD =
  '<path class="hz-cloud" d="M11 21h15a5 5 0 0 0 .6-9.96A7 7 0 0 0 13.3 9.6 5.5 5.5 0 0 0 11 21z"/>'

// Each glyph is drawn in a 36 by 36 box; moving parts carry an hz-* class for CSS
const GLYPHS: Record<IconHazard, string> = {
  heavy_rain:
    CLOUD +
    [12, 18, 24]
      .map((x, i) => `<line class="hz-drop" style="--i:${i}" x1="${x}" y1="24" x2="${x - 2}" y2="29"/>`)
      .join(''),
  heavy_snow:
    CLOUD +
    [12, 18, 24]
      .map((x, i) => `<circle class="hz-flake" style="--i:${i}" cx="${x}" cy="26" r="1.6"/>`)
      .join(''),
  strong_wind: [
    'M6 12h16a3.5 3.5 0 1 0-3.5-3.5',
    'M6 18h22a3.5 3.5 0 1 1-3.5 3.5',
    'M6 24h12',
  ]
    .map((d, i) => `<path class="hz-gust" style="--i:${i}" d="${d}"/>`)
    .join(''),
  heatwave:
    '<g class="hz-rays">' +
    Array.from({ length: 8 }, (_, i) => {
      const angle = (i * Math.PI) / 4
      const [x1, y1, x2, y2] = [11, 15].flatMap((r) => [18 + r * Math.cos(angle), 18 + r * Math.sin(angle)])
      return `<line x1="${x1.toFixed(1)}" y1="${y1.toFixed(1)}" x2="${x2.toFixed(1)}" y2="${y2.toFixed(1)}"/>`
    }).join('') +
    '</g><circle class="hz-sun" cx="18" cy="18" r="7"/>',
}

/** The marker element for one district's hazard icon. */
export function hazardIcon(mark: HazardMark): HTMLElement {
  const element = document.createElement('div')
  element.className = `hz-icon hz-${mark.hazard}`
  element.style.setProperty('--hz-level', LEVEL_COLOURS[mark.level])
  // Read out by assistive technology; the district list stays the keyboard route
  element.setAttribute('role', 'img')
  element.setAttribute('aria-label', `${LEVEL_LABELS[mark.level]} ${hazardLabel(mark.hazard).toLowerCase()}`)
  element.innerHTML = `<svg viewBox="0 0 36 36" aria-hidden="true">${GLYPHS[mark.hazard]}</svg>`
  return element
}
