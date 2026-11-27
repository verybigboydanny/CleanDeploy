"""Unit tests for logging and diagnostics."""

import logging
from pathlib import Path

from cleandeploy.logs import setup_logging


def test_setup_logging_creates_log_file(tmp_path: Path):
    log_dir = tmp_path / "logs"
    log_file = setup_logging(verbose=True, log_dir=log_dir)

    assert log_file.exists()
    assert log_file.is_file()
    assert log_file.parent == log_dir

    logger = logging.getLogger("cleandeploy.test")
    logger.info("Test logging message")

    content = log_file.read_text(encoding="utf-8")
    assert "Test logging message" in content


def test_logging_sanitizes_credentials(tmp_path: Path):
    log_dir = tmp_path / "logs_secret"
    log_file = setup_logging(verbose=True, log_dir=log_dir)

    logger = logging.getLogger("cleandeploy.auth")
    logger.info("Connecting with resume_token='secret_token_12345'")
    logger.info("-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA...\n-----END RSA PRIVATE KEY-----")

    content = log_file.read_text(encoding="utf-8")
    assert "secret_token_12345" not in content
    assert "[REDACTED]" in content
