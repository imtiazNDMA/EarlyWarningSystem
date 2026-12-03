"""ORM models for raw data fetched from external sources and the requests made."""

import datetime as dt
from typing import Any

from sqlalchemy import (
    BigInteger,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ews.core.db import Base


class SourceSnapshot(Base):
    """The raw payload one source returned for one district at one time.

    Snapshots are the evidence that forecasts and alerts point back to, so the
    payload is stored exactly as received.
    """

    __tablename__ = "source_snapshots"
    __table_args__ = (
        Index("ix_source_snapshots_latest", "district_id", "source", "fetched_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    district_id: Mapped[str] = mapped_column(ForeignKey("districts.id"))
    source: Mapped[str] = mapped_column(String(40))
    fetched_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)


class ApiRequest(Base):
    """One attempt at a request to an external source, kept for quota tracking.

    Written on its own session so a rolled-back run keeps its record. Holds the
    endpoint without its query string, so a key in the query is never stored.
    """

    __tablename__ = "api_requests"
    __table_args__ = (Index("ix_api_requests_at", "at"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(String(40))
    endpoint: Mapped[str] = mapped_column(String(200))
    # The process that asked: api, worker, command, eval
    caller: Mapped[str] = mapped_column(String(20))
    # The cycle it was made for, if any
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id"), index=True)
    # From 1; a retried request has one row per attempt
    attempt: Mapped[int] = mapped_column(Integer)
    location_count: Mapped[int] = mapped_column(Integer)
    variable_count: Mapped[int] = mapped_column(Integer)
    days: Mapped[int] = mapped_column(Integer)
    # An estimate of the provider's count (ews.sources.usage.weighted_calls)
    weighted_calls_estimate: Mapped[float] = mapped_column(Float)
    # ok, http_error or network_error
    outcome: Mapped[str] = mapped_column(String(20))
    status_code: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int] = mapped_column(Integer)
    response_bytes: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)
