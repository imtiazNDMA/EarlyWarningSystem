# Early Warning System

Watches weather and air-quality forecasts for every district of Pakistan, finds hazardous conditions, and prepares bilingual alerts that a reviewer approves before they become active.

## Monitoring

**District**:
The administrative unit the system watches and alerts on; the smallest area an alert can cover.
_Avoid_: Location, region, area

**Cycle**:
One pass of monitoring over every district: ingest, screen, analyse, draft, apply.
_Avoid_: Job, pipeline run

**Run**:
The stored record of one cycle, including its ordered event log, whether it succeeded or failed.

**Snapshot**:
A raw source response saved unchanged before use, so evidence can be cited later.
_Avoid_: Cache entry

**Evidence**:
The snapshot values an alert relies on; every number and date in an alert must come from it.

## Hazards

**Hazard signal**:
A forecast value in one district crossing a hazard threshold on a given day.
_Avoid_: Trigger, detection

**Hazard event**:
One hazard affecting one or more neighbouring districts over a period, grouping the signals that describe it.
_Avoid_: Incident

**Assessment**:
The analyst's judgement of a signal: whether to uphold it and at what severity, with reasons.

## Alerts

**Alert**:
A versioned statement, in English and Urdu, that a hazard is expected in a district: its severity, timing and the actions to take.
_Avoid_: Warning, bulletin, notification

**Draft**:
An alert waiting for review; it is not shown to the public.

**Held**:
A draft that failed verification; it never reaches review or becomes active.

**Reviewer**:
A named person authorised to approve, reject or return drafts.
_Avoid_: Moderator, approver

**Active alert**:
An approved alert that is current for its district and hazard; the only kind the public sees.
_Avoid_: Published alert, issued alert

**Superseded**:
An alert or draft replaced by a newer one for the same district and hazard; kept, never deleted.
