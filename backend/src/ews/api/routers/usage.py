"""Estimated use of the data sources' quotas."""

import datetime as dt
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from ews.api.dependencies import SessionDep, SettingsDep
from ews.sources.quota import QuotaLimits, quota_status

router = APIRouter(tags=["usage"])

Level = Literal["ok", "warning", "exceeded"]


class QuotaWindowOut(BaseModel):
    """Estimated weighted calls in one window against its limit."""

    model_config = ConfigDict(from_attributes=True)

    name: Literal["minute", "hour", "day", "month"]
    used: float
    limit: float
    level: Level


class UsageOut(BaseModel):
    """Estimated source quota use; estimates, not the provider's own count."""

    model_config = ConfigDict(from_attributes=True)

    windows: list[QuotaWindowOut]
    level: Level
    # This month's use plus the trailing seven days' rate for the rest of it
    projected_month_end: float


@router.get("/usage")
async def usage(session: SessionDep, settings: SettingsDep) -> UsageOut:
    """Each quota window's estimated use, and a month-end projection."""
    status = await quota_status(
        session, dt.datetime.now(dt.UTC), QuotaLimits.from_settings(settings)
    )
    return UsageOut.model_validate(status)
