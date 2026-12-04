const PKT = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Asia/Karachi',
  day: 'numeric',
  month: 'short',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
})

/** A stored UTC time as Pakistan Standard Time, with the zone named. */
export const pkt = (iso: string) => `${PKT.format(new Date(iso))} PKT`
