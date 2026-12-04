import type { Alert } from '../../api/client'
import { pkt } from '../../lib/pkt'

type Timed = Pick<Alert, 'forecast_issued_at' | 'onset_at' | 'expires_at' | 'version'>

/** When an alert's forecast was made, when it is in force, and its version. */
export function AlertTimes({ alert, testId }: { alert: Timed; testId: string }) {
  return (
    <p data-testid={testId} className="font-mono text-xs leading-relaxed text-ink/70">
      {alert.forecast_issued_at && <>Forecast issued {pkt(alert.forecast_issued_at)} · </>}
      In force {pkt(alert.onset_at)} to {pkt(alert.expires_at)} · Version {alert.version}
    </p>
  )
}
