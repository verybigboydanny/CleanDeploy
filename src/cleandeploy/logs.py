"""Logging and diagnostics configuration for CleanDeploy."""

from __future__ import annotations

from datetime import datetime
import logging
import os
from pathlib import Path
import re

LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

PRIVATE_KEY_PATTERN = re.compile(
    r"-----BEGIN [A-Z ]+ PRIVATE KEY-----.*?-----END [A-Z ]+ PRIVATE KEY-----",
    re.DOTALL,
)
TOKEN_PATTERN = re.compile(
    r"(resume_token|token|password|secret)(\s*[:=]\s*)['\"]?([A-Za-z0-9_\-]+)['\"]?",
    re.IGNORECASE,
)


class SanitizingFilter(logging.Filter):
    """Prevents private keys, tokens, or credentials from being logged."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            msg = record.msg
            msg = PRIVATE_KEY_PATTERN.sub("[REDACTED PRIVATE KEY]", msg)
            msg = TOKEN_PATTERN.sub(r"\1\2[REDACTED]", msg)
            record.msg = msg
        return True


def setup_logging(verbose: bool, log_dir: Path) -> Path:
    """Configure file logging and optional debug logging.

    Returns the absolute path to the active log file.
    """
    log_dir.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        try:
            os.chmod(log_dir, 0o700)
        except OSError:
            pass

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = log_dir / f"cleandeploy_{timestamp}.log"

    root_logger = logging.getLogger("cleandeploy")
    root_logger.setLevel(logging.DEBUG if verbose else logging.INFO)

    # Avoid duplicate handlers if setup_logging is called multiple times
    for h in list(root_logger.handlers):
        root_logger.removeHandler(h)

    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG if verbose else logging.INFO)
    file_handler.setFormatter(logging.Formatter(LOG_FORMAT, datefmt=DATE_FORMAT))
    file_handler.addFilter(SanitizingFilter())

    root_logger.addHandler(file_handler)

    if os.name != "nt":
        try:
            os.chmod(log_file, 0o600)
        except OSError:
            pass

    root_logger.debug("Logging initialized at %s (verbose=%s)", log_file, verbose)
    return log_file
