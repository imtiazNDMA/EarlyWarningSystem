"""Migration 0012 leaves no active alert without a reviewer's approval."""

import asyncio
import uuid

import asyncpg

from tests.conftest import ADMIN_URL
from tests.test_bilingual_alert_migration import downgrade, migrate

ALERT = """
    INSERT INTO alerts (
        district_id, run_id, hazard, severity, urgency, certainty, onset, expires,
        headline_en, body_en, instructions_en, generated_by, evidence, status,
        issued_at
    ) VALUES (
        'lahore', 1, $1, 'severe', 'expected', 'likely', DATE '2026-10-08',
        DATE '2026-10-09', 'Headline', 'Body', 'Instructions', 'rules',
        '[]'::jsonb, $2, now()
    )
"""


async def statuses(raw_url: str) -> dict[str, str]:
    connection = await asyncpg.connect(raw_url)
    try:
        rows = await connection.fetch("SELECT hazard, status FROM alerts")
        return {row["hazard"]: row["status"] for row in rows}
    finally:
        await connection.close()


async def test_active_alerts_return_to_the_queue_and_come_back_on_downgrade() -> None:
    name = f"ews_migration_{uuid.uuid4().hex[:12]}"
    admin = await asyncpg.connect(ADMIN_URL)
    try:
        await admin.execute(f'CREATE DATABASE "{name}"')
    finally:
        await admin.close()

    raw_url = f"{ADMIN_URL.rsplit('/', 1)[0]}/{name}"
    database_url = raw_url.replace("postgresql://", "postgresql+asyncpg://")
    try:
        await asyncio.to_thread(migrate, database_url, "0011")
        connection = await asyncpg.connect(raw_url)
        try:
            await connection.execute(
                """
                INSERT INTO districts (id, name_en, province, lat, lon)
                VALUES ('lahore', 'Lahore', 'Punjab', 31.5, 74.3);
                INSERT INTO runs (
                    trigger, status, started_at, district_count, signal_count
                ) VALUES ('test', 'succeeded', now(), 1, 1);
                """
            )
            await connection.execute(ALERT, "heavy_rain", "active")
            await connection.execute(ALERT, "strong_wind", "expired")
        finally:
            await connection.close()

        await asyncio.to_thread(migrate, database_url, "0012")
        assert await statuses(raw_url) == {
            "heavy_rain": "pending_review",
            "strong_wind": "expired",
        }

        await asyncio.to_thread(downgrade, database_url, "0011")
        assert await statuses(raw_url) == {
            "heavy_rain": "active",
            "strong_wind": "expired",
        }
    finally:
        admin = await asyncpg.connect(ADMIN_URL)
        try:
            await admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        finally:
            await admin.close()
