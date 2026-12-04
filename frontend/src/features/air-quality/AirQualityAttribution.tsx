const LINK = 'underline hover:text-ink'

/** Licence credit for the air-quality figure: Open-Meteo serves CAMS data. */
export function AirQualityAttribution() {
  return (
    <p className="mt-2 text-xs text-ink/55">
      <a className={LINK} href="https://open-meteo.com/" target="_blank" rel="noreferrer">
        Open-Meteo.com
      </a>{' '}
      ·{' '}
      <a
        className={LINK}
        href="https://atmosphere.copernicus.eu/"
        target="_blank"
        rel="noreferrer"
      >
        Copernicus
      </a>
    </p>
  )
}
