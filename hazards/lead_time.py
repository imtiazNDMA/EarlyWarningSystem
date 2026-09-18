"""Lead-time-aware uncertainty policy.

Days 1-3: full confidence.
Days 4-7: one certainty level demoted.
Days 8-15: two levels demoted, capped at MODERATE.
"""

from dataclasses import dataclass

from domain.hazard import Certainty, Urgency


@dataclass(frozen=True)
class LeadTimePolicy:
    """Maps lead time in hours to urgency and certainty demotion."""

    immediate_max_hours: float = 6.0
    early_max_hours: float = 24.0
    later_max_hours: float = 72.0
    outlook_max_hours: float = 360.0

    def urgency_for(self, lead_time_hours: float) -> Urgency:
        if lead_time_hours <= self.immediate_max_hours:
            return Urgency.IMMEDIATE
        if lead_time_hours <= self.early_max_hours:
            return Urgency.EARLY
        if lead_time_hours <= self.later_max_hours:
            return Urgency.LATER
        return Urgency.OUTLOOK

    def certainty_demotion(self, lead_time_hours: float) -> int:
        if lead_time_hours <= self.later_max_hours:
            return 0
        if lead_time_hours <= 168.0:
            return 1
        return 2

    def cap_certainty(self, lead_time_hours: float, base: Certainty) -> Certainty:
        demoted = base.demote(self.certainty_demotion(lead_time_hours))
        if lead_time_hours > 168.0:
            if demoted.rank > Certainty.MODERATE.rank:
                return Certainty.MODERATE
        return demoted
