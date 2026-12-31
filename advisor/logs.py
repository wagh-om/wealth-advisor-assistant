"""Logging: readable lines on the console, one JSON object per line on disk.

Client names, balances and transaction amounts are deliberately never logged.
"""

import json
import logging
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path

current_run: ContextVar[str] = ContextVar("current_run", default="-")


def log_event(logger: logging.Logger, level: int, event: str, **fields) -> None:
    logger.log(level, event, extra={"fields": fields, "run_id": current_run.get()})


class ConsoleFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        fields = " ".join(f"{k}={v}" for k, v in getattr(record, "fields", {}).items())
        source = record.name.removeprefix("advisor.")
        return f"{record.levelname:<7} {source:<12} {record.getMessage()} {fields}".rstrip()


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "run_id": getattr(record, "run_id", "-"),
            "source": record.name,
            "event": record.getMessage(),
            **getattr(record, "fields", {}),
        }
        if record.exc_info:
            entry["traceback"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def configure_logging(log_file: Path, verbose: bool = False) -> None:
    log_file.parent.mkdir(parents=True, exist_ok=True)

    console = logging.StreamHandler()
    console.setLevel(logging.INFO if verbose else logging.WARNING)
    console.setFormatter(ConsoleFormatter())

    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setFormatter(JsonFormatter())

    root = logging.getLogger("advisor")
    root.setLevel(logging.DEBUG)
    root.handlers = [console, file_handler]
    root.propagate = False
