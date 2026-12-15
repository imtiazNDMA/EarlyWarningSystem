"""Import an evaluation report into the database; the way reports reach monitoring.

    python -m ews.evals.store <report.json> [...]

Importing the same report again changes nothing. A report written in another
shape is refused, never half-read.
"""

import argparse
import asyncio
import datetime as dt
import hashlib
import json
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ews.core.db import create_engine, create_session_factory
from ews.core.settings import get_settings
from ews.evals.models import EvalCaseRecord, EvalReportRecord
from ews.evals.runner import REPORT_VERSION, EvalReport


class IncompatibleReportError(ValueError):
    """The artifact is not a report this version of the system can read."""


def parse_report(raw: bytes) -> EvalReport:
    try:
        data = json.loads(raw)
    except ValueError as error:
        raise IncompatibleReportError("not valid JSON") from error
    version = data.get("report_version") if isinstance(data, dict) else None
    if version != REPORT_VERSION:
        raise IncompatibleReportError(
            f"report_version {version!r}; this system reads {REPORT_VERSION}"
        )
    try:
        return EvalReport.model_validate(data)
    except ValidationError as error:
        raise IncompatibleReportError(
            f"does not match the report shape: {error}"
        ) from error


async def import_report(session: AsyncSession, raw: bytes) -> tuple[int, bool]:
    """Store a report; return its id and whether this call created it."""
    report = parse_report(raw)
    digest = hashlib.sha256(
        json.dumps(report.model_dump(mode="json"), sort_keys=True).encode()
    ).hexdigest()
    existing = await session.scalar(
        select(EvalReportRecord.id).where(EvalReportRecord.content_sha256 == digest)
    )
    if existing is not None:
        return existing, False
    record = EvalReportRecord(
        content_sha256=digest,
        report_version=report.report_version,
        system=report.system,
        scenario_set=report.scenario_set,
        scenarios_sha256=report.scenarios_sha256,
        rules_sha256=report.rules_sha256,
        prompts_sha256=report.prompts_sha256,
        imported_at=dt.datetime.now(dt.UTC),
        metrics=report.model_dump(mode="json", exclude={"cases"}),
    )
    session.add(record)
    await session.flush()
    session.add_all(
        EvalCaseRecord(report_id=record.id, **case.model_dump(mode="json"))
        for case in report.cases
    )
    await session.flush()
    return record.id, True


async def _import_files(paths: list[Path]) -> None:
    engine = create_engine(get_settings().database_url)
    try:
        async with create_session_factory(engine)() as session:
            for path in paths:
                report_id, created = await import_report(session, path.read_bytes())
                state = "imported as" if created else "already stored as"
                print(f"{path}: {state} {report_id}")
            await session.commit()
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", nargs="+", type=Path)
    args = parser.parse_args()
    try:
        asyncio.run(_import_files(args.reports))
    except IncompatibleReportError as error:
        raise SystemExit(f"Refused: {error}") from error


if __name__ == "__main__":
    main()
