"""Logging setup: everything goes to the console (concise) and logs/bot.log (full)."""

from __future__ import annotations

import logging
import os


def setup_logging(log_dir: str = "logs", filename: str = "bot.log") -> None:
    os.makedirs(log_dir, exist_ok=True)

    root = logging.getLogger()
    root.setLevel(logging.INFO)

    fmt = logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s")

    file_handler = logging.FileHandler(os.path.join(log_dir, filename), encoding="utf-8")
    file_handler.setFormatter(fmt)
    file_handler.setLevel(logging.INFO)
    root.addHandler(file_handler)

    console = logging.StreamHandler()
    console.setFormatter(_NoTracebackFormatter("%(levelname)-7s %(message)s"))
    console.setLevel(logging.WARNING)  # keep stdout clean; details live in the file
    root.addHandler(console)


class _NoTracebackFormatter(logging.Formatter):
    """Console stays readable: tracebacks go to the log file only."""

    def format(self, record: logging.LogRecord) -> str:
        record_copy = logging.makeLogRecord(record.__dict__)
        record_copy.exc_info = None
        record_copy.exc_text = None
        return super().format(record_copy)
