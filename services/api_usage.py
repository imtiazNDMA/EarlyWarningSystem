"""Track and query external API call usage for quota monitoring."""

import logging
from datetime import UTC, datetime

import psycopg

from config import Config

logger = logging.getLogger(__name__)

# Providers we track.  Keys must match the `provider` column in api_call_attempts.
TRACKED_PROVIDERS = ("open-meteo", "open-meteo-ensemble")

# Default daily quota per provider (Open-Meteo free tier: 10,000 calls/day).
DEFAULT_DAILY_LIMIT = 10_000


def _connect():
    return psycopg.connect(Config.DATABASE_URL)


def record_call(
    provider: str,
    district: str,
    status_code: int | None,
    elapsed_ms: int,
    success: bool,
    error_message: str | None = None,
) -> None:
    """Insert a single API call attempt record."""
    try:
        with _connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO api_call_attempts
                    (provider, district, status_code, elapsed_ms, success, error_message)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (provider, district, status_code, elapsed_ms, success, error_message),
            )
    except Exception:
        logger.exception("Failed to record API call for provider=%s", provider)


def get_daily_usage(provider: str, date: datetime | None = None) -> dict:
    """Return usage stats for a provider on a given date (UTC)."""
    if date is None:
        date = datetime.now(UTC)
    day = date.date()
    try:
        with _connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    count(*)                          AS total_calls,
                    count(*) FILTER (WHERE success)   AS successful_calls,
                    count(*) FILTER (WHERE NOT success) AS failed_calls,
                    COALESCE(avg(elapsed_ms), 0)      AS avg_elapsed_ms
                FROM api_call_attempts
                WHERE provider = %s AND called_date = %s
                """,
                (provider, day),
            )
            row = cur.fetchone()
            total = row[0] or 0
            successful = row[1] or 0
            failed = row[2] or 0
            avg_ms = round(float(row[3]))
    except Exception:
        logger.exception("Failed to query daily usage for provider=%s", provider)
        return {
            "provider": provider,
            "date": str(day),
            "total_calls": 0,
            "successful_calls": 0,
            "failed_calls": 0,
            "avg_elapsed_ms": 0,
            "daily_limit": get_daily_limit(provider),
            "remaining": get_daily_limit(provider),
            "consumed_pct": 0.0,
        }

    limit = get_daily_limit(provider)
    return {
        "provider": provider,
        "date": str(day),
        "total_calls": total,
        "successful_calls": successful,
        "failed_calls": failed,
        "avg_elapsed_ms": avg_ms,
        "daily_limit": limit,
        "remaining": max(0, limit - total),
        "consumed_pct": round(total / limit * 100, 2) if limit else 0.0,
    }


def get_daily_limit(provider: str) -> int:
    """Return the configured daily call limit for a provider."""
    env_key = f"{provider.upper().replace('-', '_')}_DAILY_LIMIT"
    return int(getattr(Config, env_key, DEFAULT_DAILY_LIMIT))


def get_all_usage() -> list[dict]:
    """Return today's usage for every tracked provider."""
    return [get_daily_usage(p) for p in TRACKED_PROVIDERS]
