"""Logging configuration."""

import datetime as dt
import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

# The monitoring run the current task is working on, if any
_run_id: ContextVar[int | None] = ContextVar("run_id", default=None)


@contextmanager
def bound_run_id(run_id: int) -> Iterator[None]:
    """Mark every log line written inside the block as belonging to the run."""
    token = _run_id.set(run_id)
    try:
        yield
    finally:
        _run_id.reset(token)


def current_run_id() -> int | None:
    """The run the current task is working on, if any."""
    return _run_id.get()


class RunIdFilter(logging.Filter):
    """Adds ``run_id`` to each record: the bound run, or ``-`` outside one."""

    def filter(self, record: logging.LogRecord) -> bool:
        run_id = _run_id.get()
        record.run_id = "-" if run_id is None else run_id
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per line: time, level, logger, run and message.

    ``run_id`` is null outside a run. An exception is added as text.
    """

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {
            "ts": dt.datetime.fromtimestamp(record.created, dt.UTC).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname,
            "logger": record.name,
            "run_id": _run_id.get(),
            "message": record.getMessage(),
        }
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        if record.stack_info:
            entry["stack"] = self.formatStack(record.stack_info)
        return json.dumps(entry, default=str, ensure_ascii=False)


def configure_logging(level: str) -> None:
    """Configure root logging once, at application start-up."""
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=level, handlers=[handler])
