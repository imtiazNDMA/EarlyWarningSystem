"""Alert times: stored in UTC, stated in Pakistan Standard Time."""

import datetime as dt

# Pakistan keeps no daylight saving, so a fixed offset is exact
PKT = dt.timezone(dt.timedelta(hours=5), "PKT")


def window(onset: dt.date, expires: dt.date) -> tuple[dt.datetime, dt.datetime]:
    """When an alert's days begin and end: midnight PKT at the start of the
    first day and at the end of the last."""
    return (
        dt.datetime.combine(onset, dt.time(), PKT),
        dt.datetime.combine(expires + dt.timedelta(days=1), dt.time(), PKT),
    )
